import json
import os
import sys

import pytest

import bank_pin

PIN = "7391"


def read_json(path):
    with open(path) as f:
        return json.load(f)


# ---- hashing helpers ---------------------------------------------------------------

def test_hash_is_not_the_plain_pin_and_is_salted():
    first, second = bank_pin.hash_pin(PIN), bank_pin.hash_pin(PIN)
    assert first != PIN and not first.isdigit()
    assert first.startswith("scrypt$")
    assert first != second  # random salt


def test_verify_accepts_right_pin_and_rejects_wrong_ones():
    stored = bank_pin.hash_pin(PIN)
    assert bank_pin.verify_pin(PIN, stored)
    assert not bank_pin.verify_pin("0000", stored)
    assert not bank_pin.verify_pin("", stored)


@pytest.mark.parametrize("bad", ["scrypt$x$y$z$!!$!!", "scrypt$65536$8$1$onlythree", "scrypt$99999999999$8$1$AAAA$AAAA", ""])
def test_malformed_or_hostile_stored_values_fail_safely(bad):
    assert not bank_pin.verify_pin(PIN, bad)


def test_legacy_plaintext_still_verifies_and_is_flagged_for_upgrade():
    assert bank_pin.verify_pin("1234", "1234")
    assert not bank_pin.verify_pin("1235", "1234")
    assert bank_pin.needs_rehash("1234")
    assert not bank_pin.needs_rehash(bank_pin.hash_pin(PIN))


@pytest.mark.parametrize("pin,ok", [("1234", True), ("0000", True), ("123", False), ("12345", False), ("12a4", False), ("", False), ("١٢٣٤", False)])
def test_pin_format_validation(pin, ok):
    assert bank_pin.is_valid_pin_format(pin) is ok


# ---- account behaviour -------------------------------------------------------------

def test_new_pin_is_stored_hashed_never_in_plain_text(bank_module, account_file, type_pins, capsys):
    type_pins([PIN, PIN])
    account = bank_module.BankAccount(account_file)
    assert account.authenticate() is True

    stored = read_json(account_file)["pin"]
    assert stored != PIN and stored.startswith("scrypt$")
    assert PIN not in open(account_file).read().replace(stored, "")  # no other copy of the PIN
    out = capsys.readouterr()
    assert PIN not in out.out + out.err


def test_mismatched_or_invalid_new_pin_is_rejected_then_accepted(bank_module, account_file, type_pins):
    type_pins(["1234", "9999", "12", "12", PIN, PIN])
    account = bank_module.BankAccount(account_file)
    assert account.authenticate() is True
    assert bank_pin.verify_pin(PIN, account.pin)


def test_correct_pin_logs_in_and_pin_prompts_are_hidden(bank_module, account_file, type_pins):
    type_pins([PIN, PIN])
    bank_module.BankAccount(account_file).authenticate()

    prompts = type_pins([PIN])
    assert bank_module.BankAccount(account_file).authenticate() is True
    assert prompts == ["Enter your PIN: "]  # went through getpass, not echoed input()


def test_legacy_plaintext_account_is_upgraded_on_successful_login(bank_module, account_file, type_pins):
    with open(account_file, "w") as f:
        json.dump({"balance": "50.00", "transactions": [], "pin": "4821"}, f)

    type_pins(["4821"])
    account = bank_module.BankAccount(account_file)
    assert account.authenticate() is True

    data = read_json(account_file)
    assert data["pin"] != "4821" and data["pin"].startswith("scrypt$")
    assert data["balance"] == "50.00"  # nothing else lost
    type_pins(["4821"])
    assert bank_module.BankAccount(account_file).authenticate() is True


def test_wrong_pin_on_legacy_account_does_not_upgrade_or_log_in(bank_module, account_file, type_pins):
    with open(account_file, "w") as f:
        json.dump({"balance": "0.00", "transactions": [], "pin": "4821"}, f)
    type_pins(["1111", "2222", "3333"])
    with pytest.raises(SystemExit):
        bank_module.BankAccount(account_file).authenticate()
    assert read_json(account_file)["pin"] == "4821"


def test_wrong_pin_messages_do_not_reveal_pin_information(bank_module, account_file, type_pins, capsys):
    type_pins([PIN, PIN])
    bank_module.BankAccount(account_file).authenticate()
    capsys.readouterr()

    type_pins(["0000", "1111", "2222"])
    with pytest.raises(SystemExit):
        bank_module.BankAccount(account_file).authenticate()
    out = capsys.readouterr().out
    assert PIN not in out and "0000" not in out and "1111" not in out and "2222" not in out
    assert "Incorrect PIN" in out


def test_lockout_persists_across_restarts_and_expires(bank_module, account_file, type_pins, monkeypatch):
    type_pins([PIN, PIN])
    bank_module.BankAccount(account_file).authenticate()

    clock = {"t": 1_000_000.0}
    monkeypatch.setattr(bank_module, "_now", lambda: clock["t"])

    type_pins(["0000", "1111", "2222"])
    with pytest.raises(SystemExit):
        bank_module.BankAccount(account_file).authenticate()
    assert read_json(account_file)["locked_until"] == clock["t"] + bank_module.LOCK_SECONDS

    # A fresh process cannot get in, even with the right PIN, and is not even asked for it.
    prompts = type_pins([PIN])
    with pytest.raises(SystemExit):
        bank_module.BankAccount(account_file).authenticate()
    assert prompts == []

    clock["t"] += bank_module.LOCK_SECONDS + 1
    type_pins([PIN])
    assert bank_module.BankAccount(account_file).authenticate() is True
    assert read_json(account_file)["locked_until"] == 0.0


def test_failed_attempts_are_remembered_between_runs(bank_module, account_file, type_pins):
    type_pins([PIN, PIN])
    bank_module.BankAccount(account_file).authenticate()

    type_pins(["0000", PIN])  # one wrong, then right
    account = bank_module.BankAccount(account_file)
    assert account.authenticate() is True
    assert account.failed_attempts == 0  # reset by a successful login


def test_corrupt_file_is_kept_as_backup_not_destroyed(bank_module, account_file):
    with open(account_file, "w") as f:
        f.write("{ not valid json")
    account = bank_module.BankAccount(account_file)
    assert account.pin is None
    assert os.path.exists(account_file + ".corrupt")
    assert open(account_file + ".corrupt").read() == "{ not valid json"


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX file modes")
def test_account_file_is_owner_only(bank_module, account_file, type_pins):
    type_pins([PIN, PIN])
    bank_module.BankAccount(account_file).authenticate()
    assert (os.stat(account_file).st_mode & 0o777) == 0o600


def test_deposit_and_withdraw_still_work(bank_module, account_file, monkeypatch):
    account = bank_module.BankAccount(account_file)
    monkeypatch.setattr("builtins.input", lambda prompt="": "100.50")
    account.deposit()
    monkeypatch.setattr("builtins.input", lambda prompt="": "40")
    account.withdraw()
    reloaded = bank_module.BankAccount(account_file)
    assert str(reloaded.balance) == "60.50"
    assert [t["type"] for t in reloaded.transactions] == ["DEPOSIT", "WITHDRAWAL"]
