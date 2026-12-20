"""PIN hashing helpers (PBKDF2, standard library only)."""
import hashlib
import secrets

ITERATIONS = 120_000


def new_salt() -> str:
    return secrets.token_hex(16)


def hash_pin(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", pin.encode("utf-8"), bytes.fromhex(salt), ITERATIONS
    ).hex()


def verify_pin(pin: str, salt: str, expected: str) -> bool:
    return secrets.compare_digest(hash_pin(pin, salt), expected)
