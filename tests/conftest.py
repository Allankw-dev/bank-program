import importlib.util
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def bank_module():
    """Load 'Bank program.py' (its file name contains a space, so it can't be imported normally)."""
    spec = importlib.util.spec_from_file_location("bank_program", ROOT / "Bank program.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def account_file(tmp_path):
    return str(tmp_path / "account.json")


@pytest.fixture
def type_pins(monkeypatch, bank_module):
    """Feed scripted PIN entries to getpass and return the list of prompts that were shown."""

    def _install(entries):
        queue = list(entries)
        prompts = []

        def fake_getpass(prompt=""):
            prompts.append(prompt)
            return queue.pop(0)

        monkeypatch.setattr(bank_module.getpass, "getpass", fake_getpass)
        return prompts

    return _install
