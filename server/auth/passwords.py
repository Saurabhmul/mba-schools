"""Password hashing, strength and generation. Ported from acharya-ai.

``werkzeug.security``'s scrypt, as there -- not a hand-rolled KDF and not a
third-party dependency for something the framework already does correctly.
"""
from __future__ import annotations

import secrets

from werkzeug.security import check_password_hash, generate_password_hash

MIN_PASSWORD_LENGTH = 10

# Excludes l, 1, I, O and 0 deliberately. A faculty-issued password is read off
# a screen and typed by someone else, and 'l' against '1' is the difference
# between signing in and an email to the module leader.
_ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def hash_password(plaintext: str) -> str:
    return generate_password_hash(plaintext)


def verify_password(password_hash: str | None, plaintext: str) -> bool:
    """Check a password.

    Returns False for a user with no hash rather than raising, so an account
    that has never been issued a credential behaves like a wrong password --
    the sign-in path must not distinguish them.
    """
    if not password_hash:
        return False
    return check_password_hash(password_hash, plaintext)


def generate_temporary_password(length: int = 12) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))


def validate_password_strength(plaintext: str) -> str | None:
    """Returns a message naming the problem, or None if the password is fine.

    Length and variety only. Deliberately not a dictionary check or a
    composition rule per character class: this is a university lab, the
    population is adults, and rules that force a symbol produce
    ``Password1!`` everywhere.
    """
    if not plaintext or len(plaintext) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters."
    if plaintext.strip() != plaintext:
        return "Remove the space at the start or end."
    lowered = plaintext.lower()
    if lowered in ("password", "passw0rd") or lowered.isdigit():
        return "Choose something less guessable."
    if len({c for c in plaintext}) < 5:
        return "Use a wider mix of characters."
    return None
