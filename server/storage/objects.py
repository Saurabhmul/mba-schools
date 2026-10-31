"""Object storage, with two interchangeable backends.

Three rules, each inherited from acharya-ai for a stated reason.

**Absent configuration never writes somewhere unexpected.** ``server/storage/r2.py``
there treats missing config as "the feature reports itself unavailable", and
nothing silently falls back to a different destination. Here the fallback is
explicit, local, development-only, and reported on ``/health``.

**Case bytes are encrypted before they leave this process.** Every write goes
through ``server/crypto``, and the storage key is passed as additional
authenticated data, so a ciphertext copied to a different path fails to decrypt
rather than quietly succeeding.

**Files that name people are streamed after a session check, never served from a
public URL.** There is deliberately no ``build_public_url`` in this module: a
case is licensed third-party material and a page image is a picture of it.
Nothing here can produce a shareable link.

**The two backends and the one branch.** R2 whenever its four settings are
present; the local-disk driver otherwise. ``_backend()`` is the only place that
chooses, and **encryption happens above it**, so which backend is in use can
never change whether a case is stored encrypted. The local driver exists so the
project runs without cloud credentials; its cost is that the R2 path is not
exercised locally, which ``tests/test_storage_r2.py`` covers against a mocked
client.
"""
from __future__ import annotations

from functools import lru_cache

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError

from server import config
from server.crypto import decrypt_case_bytes, encrypt_case_bytes
from server.logger import get_logger
from server.storage import local

logger = get_logger("storage")


class StorageUnavailable(RuntimeError):
    """Storage refused, or the object is not there.

    An operator problem. Callers turn this into a message that tells the teacher
    their upload did not happen, rather than pretending it did.
    """


# ------------------------------------------------------------ the R2 backend

@lru_cache(maxsize=1)
def _client():
    return boto3.client(
        "s3",
        endpoint_url=config.r2_endpoint(),
        aws_access_key_id=config.r2_access_key_id(),
        aws_secret_access_key=config.r2_secret_access_key(),
        region_name="auto",
        config=BotoConfig(
            signature_version="s3v4",
            retries={"max_attempts": 3, "mode": "standard"},
            connect_timeout=10,
            read_timeout=120,
        ),
    )


class _R2:
    """The R2 backend, as the same five operations the local driver offers."""

    @staticmethod
    def put(key: str, blob: bytes, *, content_type: str = "application/octet-stream") -> int:
        try:
            _client().put_object(
                Bucket=config.r2_bucket_name(),
                Key=key,
                Body=blob,
                # What is stored is ciphertext. Saying so stops anything
                # downstream treating the object as a PDF; the real type is
                # recorded in the database and echoed in the metadata.
                ContentType="application/octet-stream",
                Metadata={
                    "x-mba-encrypted": "aes256gcm",
                    "x-mba-original-type": content_type,
                    "x-mba-data-region": config.data_region(),
                },
            )
        except ClientError as exc:
            # Deliberately logs neither the key nor any part of the body.
            logger.error("upload refused by the storage provider", error=str(exc))
            raise StorageUnavailable("The storage provider refused the upload.") from exc
        return len(blob)

    @staticmethod
    def get(key: str) -> bytes:
        try:
            return _client().get_object(Bucket=config.r2_bucket_name(), Key=key)["Body"].read()
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code in ("404", "NoSuchKey", "NotFound"):
                raise FileNotFoundError(key) from exc
            logger.error("download refused by the storage provider", error=str(exc))
            raise StorageUnavailable("The storage provider could not return the object.") from exc

    @staticmethod
    def exists(key: str) -> bool:
        try:
            _client().head_object(Bucket=config.r2_bucket_name(), Key=key)
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return False
            raise StorageUnavailable("The storage provider could not be queried.") from exc

    @staticmethod
    def delete(key: str) -> None:
        try:
            _client().delete_object(Bucket=config.r2_bucket_name(), Key=key)
        except ClientError as exc:
            logger.error("delete refused by the storage provider", error=str(exc))
            raise StorageUnavailable("The storage provider refused the delete.") from exc

    @staticmethod
    def delete_prefix(prefix: str) -> int:
        """Paginated, because a tenant with many cases exceeds one listing page."""
        client, bucket, removed = _client(), config.r2_bucket_name(), 0
        try:
            for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
                keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
                for i in range(0, len(keys), 1000):  # the S3 delete_objects limit
                    batch = keys[i:i + 1000]
                    client.delete_objects(Bucket=bucket, Delete={"Objects": batch})
                    removed += len(batch)
        except ClientError as exc:
            logger.error("prefix delete refused by the storage provider", error=str(exc))
            raise StorageUnavailable("The storage provider refused the delete.") from exc
        return removed


# ---------------------------------------------------------------- selection

def storage_configured() -> bool:
    """Whether anything can be stored at all.

    True for the local driver too: a developer with no cloud credentials must be
    able to upload a case and the retention sweep must be able to delete one.
    What is *not* true is that an unconfigured deployment silently writes
    somewhere -- see :func:`using_local_storage`, which ``/health`` reports.
    """
    return True


def using_local_storage() -> bool:
    return not config.storage_configured()


def _backend():
    """The only place that chooses. R2 when configured, local otherwise."""
    return local if using_local_storage() else _R2


# ---------------------------------------------------------------- operations

def upload_case(*, wrapped_dek: str, storage_key: str, plaintext: bytes,
                content_type: str = "application/octet-stream") -> int:
    """Encrypt and store one object. Returns the stored (ciphertext) size.

    Used for case files and rendered page images alike: both are derived from
    licensed material and neither may sit in a store in the clear.
    """
    blob = encrypt_case_bytes(wrapped_dek, plaintext, aad=storage_key.encode("utf-8"))
    backend = _backend()
    if backend is _R2:
        backend.put(storage_key, blob, content_type=content_type)
    else:
        backend.put(storage_key, blob)
    logger.info("object stored", bytes=len(blob), region=config.data_region(),
                local=using_local_storage())
    return len(blob)


def download_case(*, wrapped_dek: str, storage_key: str) -> bytes:
    """Fetch and decrypt one object."""
    try:
        blob = _backend().get(storage_key)
    except FileNotFoundError as exc:
        raise StorageUnavailable("That object is not in the store.") from exc
    return decrypt_case_bytes(wrapped_dek, blob, aad=storage_key.encode("utf-8"))


def object_exists(storage_key: str) -> bool:
    return _backend().exists(storage_key)


def delete_object(storage_key: str) -> None:
    """Remove one object.

    **Idempotent in both backends**: deleting an absent key succeeds. The
    retention sweep depends on that -- a case whose object was already removed
    must still have its row deleted, rather than failing forever on the same job.
    """
    _backend().delete(storage_key)


def delete_prefix(prefix: str) -> int:
    """Remove a whole namespace. Returns how many objects went."""
    return _backend().delete_prefix(prefix)
