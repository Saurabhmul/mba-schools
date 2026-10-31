"""A local-disk backend, for development only.

**Why this exists, and what it costs.** Without it nobody can run the project
without cloud credentials, and Phase 2 is the first phase that stores a file.
The cost is real and worth naming: the R2 path is then not exercised until
deploy, which is exactly where storage bugs hide. ``tests/test_storage_r2.py``
covers that branch against a mocked client so it is not untested, only
un-run-locally.

It is deliberately thin, and it stores **the same ciphertext** the real backend
stores -- encryption happens above both, in ``server/storage/objects.py``, so
switching backends cannot change whether a case is encrypted.

Never selected when R2 is configured, and never in a deployment: ``objects.py``
prefers R2 whenever its four settings are present.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from server.logger import get_logger

logger = get_logger("storage.local")

_ROOT_ENV = "LOCAL_STORAGE_PATH"
_DEFAULT_ROOT = "/app/.local-storage"


def root() -> Path:
    return Path(os.getenv(_ROOT_ENV) or _DEFAULT_ROOT)


def _path_for(key: str) -> Path:
    """The file for an object key.

    The key is built by ``server/storage/keys.py`` and is always
    ``<prefix>/<namespace>/t<id>/<64 hex>.<ext>`` -- but this joins it onto a
    filesystem path, so it is checked rather than trusted. A key containing
    ``..`` would otherwise write outside the store.
    """
    base = root().resolve()
    target = (base / key).resolve()
    if not str(target).startswith(str(base) + os.sep):
        raise ValueError(f"refusing an object key that escapes the store: {key!r}")
    return target


def put(key: str, blob: bytes) -> int:
    path = _path_for(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    return len(blob)


def get(key: str) -> bytes:
    path = _path_for(key)
    if not path.exists():
        raise FileNotFoundError(key)
    return path.read_bytes()


def exists(key: str) -> bool:
    return _path_for(key).exists()


def delete(key: str) -> None:
    """Idempotent, like S3's delete. The retention sweep depends on that: a
    case whose object is already gone must still have its row deleted."""
    path = _path_for(key)
    if path.exists():
        path.unlink()


def delete_prefix(prefix: str) -> int:
    path = _path_for(prefix)
    if not path.exists():
        return 0
    count = sum(1 for p in path.rglob("*") if p.is_file())
    shutil.rmtree(path)
    return count
