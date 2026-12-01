"""PIN hashing helpers for the bank program.

PINs are never stored in plain text. They are hashed with scrypt (a memory-hard key
derivation function from the Python standard library, so no extra dependency) using a
random per-PIN salt.

Stored format (self-describing, so the cost can be raised or the algorithm swapped later):

    scrypt$<N>$<r>$<p>$<base64 salt>$<base64 hash>

Notes:
* A 4-digit PIN has only 10,000 possible values. Hashing makes each guess expensive and stops
  the PIN being read straight out of the file, but it cannot make a leaked file safe against
  a determined offline attack. Keep account.json private (it is git-ignored and written with
  owner-only permissions) and rely on the attempt lockout for online guessing.
* Accounts created before hashing was added hold the PIN in plain text. verify_pin() still
  accepts those, and needs_rehash() tells the caller to replace them with a hash on the next
  successful login.
"""

import base64
import hashlib
import hmac
import os
import re

SCHEME = "scrypt"
_N = 2 ** 16  # CPU/memory cost (64 MiB with r=8)
_R = 8
_P = 1
_MAXMEM = 2 ** 27  # 128 MiB ceiling; also stops a tampered file demanding huge memory
_SALT_BYTES = 16
_KEY_BYTES = 32

_PIN_PATTERN = re.compile(r"[0-9]{4}")


def is_valid_pin_format(pin):
    """True only for exactly four ASCII digits."""
    return isinstance(pin, str) and _PIN_PATTERN.fullmatch(pin) is not None


def _derive(pin, salt, n, r, p):
    return hashlib.scrypt(
        pin.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=_KEY_BYTES
    )


def hash_pin(pin):
    """Return a salted scrypt hash string for the given PIN."""
    salt = os.urandom(_SALT_BYTES)
    digest = _derive(pin, salt, _N, _R, _P)
    return "$".join(
        [
            SCHEME,
            str(_N),
            str(_R),
            str(_P),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        ]
    )


def is_hashed(stored):
    """True if the stored value is in the hashed format (not legacy plain text)."""
    return isinstance(stored, str) and stored.startswith(SCHEME + "$")


def verify_pin(pin, stored):
    """Check a PIN against a stored value in constant time.

    Accepts the hashed format and, for accounts made before hashing existed, a plain-text
    PIN. Any malformed stored value simply fails to verify.
    """
    if not isinstance(pin, str) or not isinstance(stored, str):
        return False

    if is_hashed(stored):
        try:
            _, n, r, p, salt_b64, digest_b64 = stored.split("$")
            salt = base64.b64decode(salt_b64, validate=True)
            expected = base64.b64decode(digest_b64, validate=True)
            actual = _derive(pin, salt, int(n), int(r), int(p))
        except ValueError:  # bad base64, bad numbers, wrong field count, cost too high
            return False
        return hmac.compare_digest(actual, expected)

    # Legacy plain-text PIN: still compare in constant time.
    return hmac.compare_digest(pin.encode("utf-8"), stored.encode("utf-8"))


def needs_rehash(stored):
    """True for legacy plain-text PINs and for hashes made with outdated cost settings."""
    if not is_hashed(stored):
        return True
    try:
        _, n, r, p, _, _ = stored.split("$")
        return (int(n), int(r), int(p)) != (_N, _R, _P)
    except ValueError:
        return True
