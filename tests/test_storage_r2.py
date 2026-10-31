"""The R2 backend, against a mocked client.

**This file exists because of a decision and its cost.** Local development uses
the on-disk driver, so the R2 path is not exercised until deploy -- which is
exactly where storage bugs hide. These tests run the real R2 code with the
boto3 client replaced, so the branch is covered even though it is not run
locally.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from server import config
from server.crypto import new_wrapped_dek
from server.storage import objects

CASE = b"%PDF-1.7 a licensed case document"


@pytest.fixture()
def r2(monkeypatch):
    """R2 configured, with a fake client underneath."""
    for name, value in [("R2_ACCOUNT_ID", "acct"), ("R2_ACCESS_KEY_ID", "key"),
                        ("R2_SECRET_ACCESS_KEY", "secret"), ("R2_BUCKET_NAME", "bucket")]:
        monkeypatch.setenv(name, value)
    client = MagicMock()
    monkeypatch.setattr(objects, "_client", lambda: client)
    assert config.storage_configured()
    return client


def _not_found():
    return ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")


def test_r2_is_chosen_when_it_is_configured(r2):
    assert objects.using_local_storage() is False
    assert objects._backend() is objects._R2


def test_the_local_driver_is_chosen_when_it_is_not(monkeypatch):
    for name in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME"):
        monkeypatch.delenv(name, raising=False)
    assert objects.using_local_storage() is True


def test_what_reaches_r2_is_ciphertext_not_the_case(r2):
    """Encryption happens above the backend, so which one is in use can never
    change whether a case is stored encrypted."""
    dek = new_wrapped_dek()
    objects.upload_case(wrapped_dek=dek, storage_key="cases/t1/x.bin", plaintext=CASE)

    body = r2.put_object.call_args.kwargs["Body"]
    assert CASE not in body
    assert r2.put_object.call_args.kwargs["ContentType"] == "application/octet-stream"
    assert r2.put_object.call_args.kwargs["Metadata"]["x-mba-encrypted"] == "aes256gcm"


def test_a_round_trip_through_r2_returns_the_case(r2):
    dek = new_wrapped_dek()
    objects.upload_case(wrapped_dek=dek, storage_key="cases/t1/x.bin", plaintext=CASE)
    stored = r2.put_object.call_args.kwargs["Body"]

    r2.get_object.return_value = {"Body": MagicMock(read=lambda: stored)}
    assert objects.download_case(wrapped_dek=dek, storage_key="cases/t1/x.bin") == CASE


def test_a_missing_object_is_reported_not_crashed(r2):
    r2.get_object.side_effect = _not_found()
    with pytest.raises(objects.StorageUnavailable):
        objects.download_case(wrapped_dek=new_wrapped_dek(), storage_key="cases/t1/gone.bin")


def test_exists_is_false_rather_than_an_error_for_a_missing_key(r2):
    r2.head_object.side_effect = _not_found()
    assert objects.object_exists("cases/t1/gone.bin") is False


def test_delete_is_idempotent(r2):
    """The retention sweep depends on it: a case whose object is already gone
    must still have its row deleted."""
    objects.delete_object("cases/t1/gone.bin")
    r2.delete_object.assert_called_once()


def test_prefix_delete_pages_through_a_large_namespace(r2):
    """A tenant with many cases exceeds one listing page."""
    paginator = MagicMock()
    paginator.paginate.return_value = [
        {"Contents": [{"Key": f"cases/t1/{i}.bin"} for i in range(1000)]},
        {"Contents": [{"Key": "cases/t1/last.bin"}]},
    ]
    r2.get_paginator.return_value = paginator
    assert objects.delete_prefix("cases/t1") == 1001


def test_an_upload_refused_by_the_provider_raises_rather_than_pretending(r2):
    r2.put_object.side_effect = ClientError({"Error": {"Code": "AccessDenied"}}, "PutObject")
    with pytest.raises(objects.StorageUnavailable):
        objects.upload_case(wrapped_dek=new_wrapped_dek(),
                            storage_key="cases/t1/x.bin", plaintext=CASE)
