"""Tests for the export runner's pure decisions: scan set, filter-repo args, push gate.

Synthetic values only (reserved example names and documentation addresses).
"""
import importlib.util
import pathlib

_SPEC = importlib.util.spec_from_file_location(
    "catalog_export_run",
    pathlib.Path(__file__).resolve().parents[1] / "scripts" / "catalog_export_run.py",
)
run = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(run)


def test_ship_refs_keeps_branches_and_tags_only():
    refs = [
        "refs/heads/main",
        "refs/heads/feature/x",
        "refs/tags/v1",
        "refs/merge-requests/12/head",
        "refs/pipelines/99",
        "refs/keep-around/abc",
    ]
    assert run.ship_refs(refs) == ["refs/heads/main", "refs/heads/feature/x", "refs/tags/v1"]


def test_filter_args_carry_inputs_and_drop_paths():
    args = run.filter_repo_args(
        paths_file="/scratch/drop-paths.txt",
        replace_file="/scratch/replace.txt",
        mailmap_file="/scratch/mailmap.txt",
    )
    assert args[:2] == ["git", "filter-repo"]
    assert "--paths-from-file" in args and "/scratch/drop-paths.txt" in args
    assert "--replace-text" in args and "/scratch/replace.txt" in args
    assert "--mailmap" in args and "/scratch/mailmap.txt" in args
    assert "--invert-paths" in args


def test_filter_args_never_include_a_force_or_push_flag():
    args = run.filter_repo_args("/s/p", "/s/r", "/s/m")
    assert "--force" not in args and "push" not in args


def test_decide_pushes_only_when_all_zero_and_target_empty():
    counts = {"emails": 0, "ipv4": 0, "literal-hash": 0}
    assert run.decide(counts, target_refs=[]) == ("push", "all checks zero, target empty")


def test_decide_stops_on_any_nonzero_count():
    counts = {"emails": 0, "ipv4": 2}
    action, reason = run.decide(counts, target_refs=[])
    assert action == "stop"
    assert "ipv4" in reason and "2" in reason


def test_decide_stops_when_target_has_refs_even_if_clean():
    counts = {"emails": 0}
    action, reason = run.decide(counts, target_refs=["refs/heads/main"])
    assert action == "stop"
    assert "target" in reason


def test_decide_reason_names_rules_not_values():
    action, reason = run.decide({"emails": 1}, target_refs=[])
    assert action == "stop"
    assert "203.0.113" not in reason
