"""Object keys.

Two properties the brief asks for explicitly, and one that follows from them.

**Tenant-scoped.** Every key begins with the tenant, so a listing or a lifecycle
rule can be written per institution and a key can be read at a glance.

**Unguessable.** The brief says "no shared storage bucket paths that could be
guessed". The tenant id and the namespace are predictable, so the filename
carries 32 bytes of randomness. Knowing a case exists tells you nothing about
where its bytes are.

**No original filename in the key.** A licensed case is often named after the
publisher and the case number. Putting that in an object path leaks what an
institution has licensed to anyone who ever sees a key -- a log line, an error
report, a bucket listing. The filename lives in the database, not the path.

A namespace per concern, as acharya-ai does (``R2_NAMESPACE = "omr"``), so a case
file and a rendered page image can be given different lifecycle policies later
without rewriting either.
"""
from __future__ import annotations

import os
import posixpath

from server import config

NS_CASE = "cases"
NS_CASE_PAGE = "case-pages"
NS_EXPORT = "exports"

_NAMESPACES = (NS_CASE, NS_CASE_PAGE, NS_EXPORT)


def tenant_prefix(tenant_id: int, namespace: str) -> str:
    """Everything belonging to one tenant and one concern. Used by the retention
    sweep to delete a tenant's whole namespace in one call."""
    if namespace not in _NAMESPACES:
        raise ValueError(f"unknown storage namespace {namespace!r}")
    parts = [p for p in (config.r2_object_prefix(), namespace, f"t{int(tenant_id)}") if p]
    return posixpath.join(*parts)


def build_tenant_object_key(tenant_id: int, namespace: str, *, ext: str = "bin") -> str:
    """A fresh, unguessable key inside one tenant's namespace."""
    safe_ext = (ext or "bin").lower().lstrip(".")
    if not safe_ext.isalnum():
        raise ValueError(f"refusing a non-alphanumeric extension {ext!r}")
    return posixpath.join(tenant_prefix(tenant_id, namespace), f"{os.urandom(32).hex()}.{safe_ext}")
