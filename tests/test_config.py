"""Configuration readers."""
from __future__ import annotations

import pytest

from server import config


def test_upload_ceiling_sits_above_the_case_cap():
    """If they were equal, a slightly oversized upload would be cut off by the
    WSGI layer with a bare 413 instead of our own message naming the limit."""
    assert config.max_content_length() > config.case_max_upload_mb() * 1024 * 1024


def test_case_cap_is_the_number_the_design_promises():
    assert config.case_max_upload_mb() == 40


def test_regions_default_to_unset_rather_than_a_guess():
    """The residency question is open. Defaulting to a real region would be
    asserting an answer nobody has given."""
    assert config.data_region() == "unset"
    assert config.model_provider_region() == "unset"


def test_a_malformed_integer_fails_loudly(monkeypatch):
    """A typo'd worker count or upload cap is a boot error, not a silent
    reversion to the default."""
    monkeypatch.setenv("CASE_MAX_PAGES", "sixty")
    with pytest.raises(RuntimeError, match="must be an integer"):
        config.case_max_pages()


def test_storage_is_not_configured_without_all_four_values(monkeypatch):
    for name in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME"):
        monkeypatch.delenv(name, raising=False)
    assert config.storage_configured() is False
