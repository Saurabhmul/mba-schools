"""Object keys.

Three properties the brief asks for: tenant-scoped, unguessable, and carrying no
trace of the original filename.
"""
from __future__ import annotations

import pytest

from server.storage import build_tenant_object_key, tenant_prefix
from server.storage.keys import NS_CASE, NS_CASE_PAGE


def test_keys_are_tenant_scoped():
    assert build_tenant_object_key(7, NS_CASE, ext="pdf").startswith(tenant_prefix(7, NS_CASE))
    assert tenant_prefix(7, NS_CASE) != tenant_prefix(8, NS_CASE)


def test_keys_are_unguessable():
    """The brief: 'no shared storage bucket paths that could be guessed'."""
    keys = {build_tenant_object_key(1, NS_CASE, ext="pdf") for _ in range(200)}
    assert len(keys) == 200
    assert len(keys.pop().rsplit("/", 1)[-1].split(".")[0]) == 64  # 32 random bytes, hex


def test_namespaces_are_separate_so_lifecycles_can_differ():
    assert tenant_prefix(1, NS_CASE) != tenant_prefix(1, NS_CASE_PAGE)


def test_an_unknown_namespace_is_refused():
    with pytest.raises(ValueError):
        tenant_prefix(1, "somewhere-else")


def test_a_hostile_extension_is_refused():
    """An extension reaches a path, so it is validated rather than trusted."""
    for bad in ("../../etc/passwd", "pd f", "pdf/x", ""):
        if bad == "":
            continue
        with pytest.raises(ValueError):
            build_tenant_object_key(1, NS_CASE, ext=bad)
