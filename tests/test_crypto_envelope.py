"""The envelope. No database: these are pure crypto properties.

What these tests are really defending is the sentence the upload screen shows a
teacher -- "Stored encrypted and scoped to {{institution}}" -- and the brief's
requirement that no path exists by which one university's case reaches another.
"""
from __future__ import annotations

import pytest

from server.crypto import (
    CryptoUnavailable,
    decrypt_case_bytes,
    encrypt_case_bytes,
    master_key_fingerprint,
    new_wrapped_dek,
    unwrap_dek,
    validate_master_key,
)

CASE = b"%PDF-1.7\nUber's Electric Bet. Exhibit 2: charging access halves the payback period.\n"


def test_round_trip():
    dek = new_wrapped_dek()
    blob = encrypt_case_bytes(dek, CASE, aad=b"cases/t1/abc.pdf")
    assert blob != CASE
    assert CASE not in blob, "the plaintext must not appear anywhere in the stored bytes"
    assert decrypt_case_bytes(dek, blob, aad=b"cases/t1/abc.pdf") == CASE


def test_each_tenant_gets_a_different_key():
    """Two data keys are never the same, so two tenants never share one."""
    assert new_wrapped_dek() != new_wrapped_dek()
    assert unwrap_dek(new_wrapped_dek()) != unwrap_dek(new_wrapped_dek())


def test_one_tenants_key_cannot_read_anothers_case():
    """The isolation that matters. Not a WHERE clause -- arithmetic."""
    a, b = new_wrapped_dek(), new_wrapped_dek()
    blob = encrypt_case_bytes(a, CASE, aad=b"k")
    with pytest.raises(CryptoUnavailable):
        decrypt_case_bytes(b, blob, aad=b"k")


def test_ciphertext_is_bound_to_its_storage_key():
    """A case copied to a different object path must not decrypt.

    This is why the storage key is passed as additional authenticated data: it
    stops a ciphertext being moved somewhere it was never meant to live and
    still being readable.
    """
    dek = new_wrapped_dek()
    blob = encrypt_case_bytes(dek, CASE, aad=b"cases/t1/real.pdf")
    with pytest.raises(CryptoUnavailable):
        decrypt_case_bytes(dek, blob, aad=b"cases/t9/moved.pdf")


def test_tampering_is_detected():
    """AES-GCM is authenticated: a flipped byte fails rather than returning junk."""
    dek = new_wrapped_dek()
    blob = bytearray(encrypt_case_bytes(dek, CASE, aad=b"k"))
    blob[-1] ^= 0x01
    with pytest.raises(CryptoUnavailable):
        decrypt_case_bytes(dek, bytes(blob), aad=b"k")


def test_truncated_ciphertext_is_rejected_not_crashed():
    dek = new_wrapped_dek()
    with pytest.raises(CryptoUnavailable):
        decrypt_case_bytes(dek, b"short", aad=b"k")


def test_nonce_is_fresh_every_time():
    """Encrypting the same bytes twice must not produce the same ciphertext."""
    dek = new_wrapped_dek()
    assert encrypt_case_bytes(dek, CASE, aad=b"k") != encrypt_case_bytes(dek, CASE, aad=b"k")


def test_a_tenant_with_no_key_is_refused():
    with pytest.raises(CryptoUnavailable):
        unwrap_dek("")


def test_fingerprint_does_not_leak_the_key():
    fp = master_key_fingerprint()
    assert len(fp) == 12 and fp == validate_master_key()
    import os
    assert fp not in os.environ["CASE_ENCRYPTION_KEY"]
