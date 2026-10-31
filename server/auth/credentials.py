"""Issuing a student's password, and reading it back for the faculty member.

Ported from acharya-ai's ``server/student_auth/credentials.py``, whose shape is
right and whose reasoning transfers almost word for word.

**Why a password can be read back at all.** There is no mailer anywhere in this
product, so a credential is handed to a person rather than sent. The faculty
member who added the student has to be able to see what to give them. That means
the password cannot be only a one-way hash the way every other password here is.

**Two values, and the hash is still the authority.** ``password_hash`` is what
authentication checks. ``password_encrypted`` exists only so the faculty member
can show the student what to type. Nothing on the sign-in path decrypts, so a
missing or broken key can never let anybody in -- it can only stop a faculty
member reading a password back.

**A NULL ``password_encrypted`` beside a set ``password_hash`` means the student
changed it themselves.** We do not keep a copy of a password a student chose.
That asymmetry is the point: the institution can see what it issued, not what
the person picked.

**This module and ``server/crypto`` are the only things here that decrypt.**
"""
from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from server import config
from server.auth.passwords import generate_temporary_password, hash_password
from server.logger import get_logger

logger = get_logger("credentials")

# Twelve characters from an alphabet with no l/1/I/O/0. Read off one screen and
# typed on another, often by someone other than whoever generated it.
STUDENT_PASSWORD_LENGTH = 12


class CredentialsUnavailable(RuntimeError):
    """No usable credential key, so a password can be neither issued nor read."""


@lru_cache(maxsize=1)
def _cipher() -> Fernet | None:
    raw = (config.credential_encryption_key() or "").strip()
    if not raw:
        return None
    try:
        return Fernet(raw.encode("utf-8"))
    except (ValueError, TypeError):
        logger.error(
            "CREDENTIAL_ENCRYPTION_KEY is set but is not a valid Fernet key -- issuing and "
            "reading student passwords is unavailable. Generate one with: "
            'python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
        )
        return None


def credentials_available() -> bool:
    """Whether passwords can be issued and read on this deployment."""
    return _cipher() is not None


def _require_cipher() -> Fernet:
    cipher = _cipher()
    if cipher is None:
        raise CredentialsUnavailable(
            "Student credentials are not configured on this server: "
            "CREDENTIAL_ENCRYPTION_KEY is unset or invalid."
        )
    return cipher


def issue_password(user) -> str:
    """Give this user a new password. Returns the plaintext, once.

    Writes both halves. **Does not commit** -- the caller owns the transaction,
    so a student and their credential are always written together or not at all.
    """
    cipher = _require_cipher()
    password = generate_temporary_password(STUDENT_PASSWORD_LENGTH)
    user.password_hash = hash_password(password)
    user.password_encrypted = cipher.encrypt(password.encode("utf-8")).decode("utf-8")
    # The student is expected to change it; until they do, this is an issued
    # credential rather than one they chose.
    user.force_password_change = False
    return password


def reveal_password(user) -> str | None:
    """The issued password, or None when there is nothing to show.

    None covers three situations that all mean "nothing to display", and the
    caller tells them apart by looking at ``password_hash``: never issued,
    changed by the student, or written under a key we no longer hold. Only the
    last is an operator problem, so only that one is logged.
    """
    stored = getattr(user, "password_encrypted", None)
    if not stored:
        return None
    cipher = _cipher()
    if cipher is None:
        return None
    try:
        return cipher.decrypt(stored.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        logger.error(
            "a stored password cannot be decrypted with the current credential key -- "
            "it was written under a different one. Reset it to issue a readable password.",
            user_id=user.id,
        )
        return None


def forget_issued_password(user) -> None:
    """Drop the stored copy, because the student chose their own.

    Encrypting what they chose would be a worse promise than not storing it:
    the institution issued a credential, and once the student replaces it, it
    stops being the institution's to read.
    """
    user.password_encrypted = None


def credential_state(user) -> dict:
    """One shape for both callers -- the student drawer and the CSV export -- so
    a single student and a spreadsheet row can never disagree."""
    password = reveal_password(user)
    return {
        "email": user.email,
        "password": password,
        # True only for the case worth explaining on screen: they have a working
        # password and it is not one we can show.
        "password_changed_by_student": bool(user.password_hash) and password is None
        and not user.password_encrypted,
    }
