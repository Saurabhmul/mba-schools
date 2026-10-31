"""Object storage: Cloudflare R2 over the S3 API, via boto3.

Three rules, each inherited from acharya-ai for a stated reason.

**Absent configuration refuses the operation; it never writes somewhere else.**
``server/storage/r2.py`` there treats missing config as "the feature reports
itself unavailable", and nothing silently falls back. Same here.

**Case bytes are encrypted before they leave this process.** Every write goes
through ``server/crypto``, and the storage key is passed as additional
authenticated data, so a ciphertext copied to a different path fails to decrypt
rather than quietly succeeding.

**Files that name people are streamed after a session check, never served from a
public URL.** There is no ``build_public_url`` here, and that absence is the
point: a case is licensed third-party material and a transcript names a student.
Nothing in this module can produce a shareable link.
"""
from __future__ import annotations

from functools import lru_cache

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError

from server import config
from server.crypto import decrypt_case_bytes, encrypt_case_bytes
from server.logger import get_logger

logger = get_logger("storage")


class StorageUnavailable(RuntimeError):
    """Object storage is not configured, or the provider refused.

    An operator problem. Callers turn this into a message that tells the teacher
    their upload did not happen, rather than pretending it did.
    """


def storage_configured() -> bool:
    return config.storage_configured()


@lru_cache(maxsize=1)
def _client():
    if not config.storage_configured():
        raise StorageUnavailable(
            "Object storage is not configured: set R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, "
            "R2_SECRET_ACCESS_KEY and R2_BUCKET_NAME. Case uploads are refused until it is."
        )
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


def _bucket() -> str:
    name = config.r2_bucket_name()
    if not name:
        raise StorageUnavailable("R2_BUCKET_NAME is not set.")
    return name


# --- case files ----------------------------------------------------------

def upload_case(*, wrapped_dek: str, storage_key: str, plaintext: bytes, content_type: str) -> int:
    """Encrypt and store one case file. Returns the stored (ciphertext) size.

    The key is bound into the ciphertext as additional authenticated data, so
    these bytes can only ever be read back from this exact path.
    """
    blob = encrypt_case_bytes(wrapped_dek, plaintext, aad=storage_key.encode("utf-8"))
    try:
        _client().put_object(
            Bucket=_bucket(),
            Key=storage_key,
            Body=blob,
            # The real type is recorded in the database. What is stored is
            # ciphertext, and saying so stops anything treating it as a PDF.
            ContentType="application/octet-stream",
            Metadata={
                "x-mba-encrypted": "aes256gcm",
                "x-mba-original-type": content_type,
                "x-mba-data-region": config.data_region(),
            },
        )
    except ClientError as exc:
        # Deliberately does not log the key or any part of the body.
        logger.error("case upload refused by the storage provider", error=str(exc))
        raise StorageUnavailable("The storage provider refused the upload.") from exc
    logger.info("case stored", bytes=len(blob), region=config.data_region())
    return len(blob)


def download_case(*, wrapped_dek: str, storage_key: str) -> bytes:
    """Fetch and decrypt one case file."""
    try:
        obj = _client().get_object(Bucket=_bucket(), Key=storage_key)
        blob = obj["Body"].read()
    except ClientError as exc:
        logger.error("case download refused by the storage provider", error=str(exc))
        raise StorageUnavailable("The storage provider could not return the object.") from exc
    return decrypt_case_bytes(wrapped_dek, blob, aad=storage_key.encode("utf-8"))


# --- lifecycle -----------------------------------------------------------

def object_exists(storage_key: str) -> bool:
    try:
        _client().head_object(Bucket=_bucket(), Key=storage_key)
        return True
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise StorageUnavailable("The storage provider could not be queried.") from exc


def delete_object(storage_key: str) -> None:
    """Remove one object.

    S3 delete is idempotent: deleting an absent key succeeds. That is what the
    retention sweep needs -- a case whose object was already removed must still
    have its row deleted, rather than failing forever on the same job.
    """
    try:
        _client().delete_object(Bucket=_bucket(), Key=storage_key)
    except ClientError as exc:
        logger.error("case delete refused by the storage provider", error=str(exc))
        raise StorageUnavailable("The storage provider refused the delete.") from exc


def delete_prefix(prefix: str) -> int:
    """Remove everything under a prefix. Returns how many objects were removed.

    For removing a tenant's whole namespace. Paginated, because a tenant with
    many cases will exceed one listing page.
    """
    client, bucket, removed = _client(), _bucket(), 0
    try:
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if not keys:
                continue
            for i in range(0, len(keys), 1000):  # the S3 delete_objects limit
                client.delete_objects(Bucket=bucket, Delete={"Objects": keys[i:i + 1000]})
                removed += len(keys[i:i + 1000])
    except ClientError as exc:
        logger.error("prefix delete refused by the storage provider", error=str(exc))
        raise StorageUnavailable("The storage provider refused the delete.") from exc
    return removed
