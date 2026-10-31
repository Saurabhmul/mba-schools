"""Envelope encryption for case files.

**This module is the only place in the repository that can decrypt anything.**
That is deliberate, and copied from acharya-ai's ``student_auth/credentials.py``:
one file to audit, one key to hold.

Why an envelope rather than a single key
----------------------------------------
A master key (``CASE_ENCRYPTION_KEY``) wraps a per-tenant **data key**; the data
key encrypts the case bytes. Two things follow, and both matter to a university
in a governance review:

* Rotating the master key re-wraps a handful of small data keys and **never
  re-encrypts a case file**.
* One tenant's key cannot read another tenant's case. The isolation is
  cryptographic, not only a ``WHERE tenant_id =`` clause.

Why two different primitives
----------------------------
acharya-ai uses Fernet for everything it encrypts, but everything it encrypts is
a ten-character password. A case file is up to 40 MB, and Fernet base64-encodes
its payload -- roughly a third larger on the wire and in memory, with the whole
file held twice. So:

* **Data keys are wrapped with Fernet.** They are tiny, and Fernet's versioned,
  timestamped, authenticated token format is exactly right for a long-lived
  secret.
* **Case bytes use AES-256-GCM directly**, with a random 96-bit nonce prepended
  to the ciphertext. No base64 inflation, authenticated the same way, and it can
  be moved to chunked streaming later without changing the stored format's
  meaning.

Failure behaviour
-----------------
**Fails closed, and fails at boot.** ``CASE_ENCRYPTION_KEY`` is read with
``os.environ[...]`` in ``server/config.py``, so a deployment that forgot it
refuses to start. This is the one place this product deliberately diverges from
acharya-ai, whose equivalent key is *optional* because a second required secret
would have broken existing deployments on deploy. There are none here, and the
upload screen promises the teacher that the file is "stored encrypted". A missing
key must never mean a case is written in plaintext.

Losing the master key is **not** recoverable, unlike acharya-ai's case where a
password reset reissues. It means unrecoverable case files. The runbook says so.
"""
from __future__ import annotations

import hashlib
import os
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from server import config

_NONCE_BYTES = 12  # 96 bits, the AES-GCM standard nonce size
_DEK_BYTES = 32    # AES-256


class CryptoUnavailable(RuntimeError):
    """The master key is missing or unusable.

    An operator problem, not a user one. The message is written for whoever
    reads the logs.
    """


@lru_cache(maxsize=1)
def _master() -> Fernet:
    """The master cipher.

    Cached because Fernet derives key material on construction and this sits
    behind per-request paths. A malformed key is treated exactly like a missing
    one -- it fails, and the message says how to generate a valid one.
    """
    try:
        raw = config.case_encryption_key()
    except KeyError as exc:
        raise CryptoUnavailable(
            "CASE_ENCRYPTION_KEY is not set. Case files cannot be stored or read. "
            "Generate one with: python -c \"from cryptography.fernet import Fernet; "
            "print(Fernet.generate_key().decode())\""
        ) from exc
    try:
        return Fernet(raw.strip().encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise CryptoUnavailable(
            "CASE_ENCRYPTION_KEY is set but is not a valid Fernet key. Generate one with: "
            "python -c \"from cryptography.fernet import Fernet; "
            "print(Fernet.generate_key().decode())\""
        ) from exc


def validate_master_key() -> str:
    """Construct the cipher and return its fingerprint. Called at boot.

    Constructing it is the **only** real check that the key is usable --
    ``master_key_fingerprint`` merely hashes the string, so a malformed key
    would pass it happily. Keep these two separate and call this one at boot.
    """
    _master()
    return master_key_fingerprint()


def master_key_fingerprint() -> str:
    """A short, non-reversible fingerprint of the master key.

    For the runbook and for logs: it lets an operator confirm which key a
    deployment is holding without ever printing the key. A case that cannot be
    decrypted is nearly always a key mismatch, and this is how you tell.
    """
    raw = config.case_encryption_key().strip().encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


# --- data keys -----------------------------------------------------------

def new_wrapped_dek() -> str:
    """A fresh data key for a tenant, already wrapped with the master key.

    Returns the token to store in ``tenants.dek_wrapped``. The unwrapped key is
    never returned and never stored.
    """
    return _master().encrypt(os.urandom(_DEK_BYTES)).decode("utf-8")


def unwrap_dek(wrapped: str) -> bytes:
    """The tenant's data key, for use in this process only."""
    if not wrapped:
        raise CryptoUnavailable("This tenant has no data key. A case cannot be stored or read for it.")
    try:
        return _master().decrypt(wrapped.encode("utf-8"))
    except InvalidToken as exc:
        raise CryptoUnavailable(
            f"A tenant data key cannot be decrypted with the current master key "
            f"(fingerprint {master_key_fingerprint()}). It was wrapped under a different key."
        ) from exc


# --- case bytes ----------------------------------------------------------

def encrypt_case_bytes(wrapped_dek: str, plaintext: bytes, *, aad: bytes | None = None) -> bytes:
    """Encrypt case bytes for one tenant. Returns ``nonce || ciphertext``.

    ``aad`` is authenticated but not encrypted. Callers pass the storage key, so
    a ciphertext moved to a different object path fails to decrypt rather than
    silently succeeding -- it binds the bytes to where they were meant to live.
    """
    nonce = os.urandom(_NONCE_BYTES)
    return nonce + AESGCM(unwrap_dek(wrapped_dek)).encrypt(nonce, plaintext, aad)


def decrypt_case_bytes(wrapped_dek: str, stored: bytes, *, aad: bytes | None = None) -> bytes:
    """The inverse. Raises :class:`CryptoUnavailable` if anything has been altered."""
    if len(stored) <= _NONCE_BYTES:
        raise CryptoUnavailable("Stored case bytes are too short to be valid ciphertext.")
    nonce, ciphertext = stored[:_NONCE_BYTES], stored[_NONCE_BYTES:]
    try:
        return AESGCM(unwrap_dek(wrapped_dek)).decrypt(nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise CryptoUnavailable(
            "Stored case bytes failed authentication: the data key is wrong, the object was "
            "altered, or it is not the object this key and path expect."
        ) from exc
