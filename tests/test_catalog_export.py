"""Tests for the catalog export zero-check and target guard.

Synthetic values only: no real identity, host, address or key appears here.
"""
import importlib.util
import pathlib

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "catalog_export",
    pathlib.Path(__file__).resolve().parents[1] / "scripts" / "catalog_export.py",
)
catalog_export = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(catalog_export)


def test_clean_text_has_zero_counts():
    counts = catalog_export.count_leaks("nothing private here\n", {"ipv4": r"\b203\.0\.113\.\d+\b"})
    assert counts == {"ipv4": 0}


def test_counts_are_per_rule_and_never_contain_values():
    text = "a 203.0.113.5 b 203.0.113.9\nc 203.0.113.5\n"
    counts = catalog_export.count_leaks(text, {"ipv4": r"\b203\.0\.113\.\d+\b"})
    assert counts == {"ipv4": 3}
    assert all(isinstance(v, int) for v in counts.values())


def test_load_rules_skips_comments_and_blanks(tmp_path):
    rules = tmp_path / "rules.txt"
    rules.write_text("# comment\n\nlabel-one\tfoo\n")
    loaded = catalog_export.load_rules(rules)
    assert loaded == {"label-one": "foo"}


def test_load_rules_rejects_an_empty_list(tmp_path):
    rules = tmp_path / "rules.txt"
    rules.write_text("# only comments\n")
    with pytest.raises(ValueError):
        catalog_export.load_rules(rules)


def test_target_guard_refuses_a_non_empty_project():
    assert catalog_export.target_is_empty(["refs/heads/main"]) is False
    assert catalog_export.target_is_empty([]) is True


def test_push_is_allowed_only_when_every_count_is_zero():
    assert catalog_export.may_push({"ipv4": 0, "email": 0}) is True
    assert catalog_export.may_push({"ipv4": 0, "email": 1}) is False
