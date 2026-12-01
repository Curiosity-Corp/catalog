"""The Draft fast lane (catalog#189, docs/ci-toolchain.md).

catalog!283 ran ten merge request pipelines in one day, eight of them red, and
every Draft push ran the whole job set: VM runs, quickstart builds, platform
evidence, the package stage. CI policy v2 (DroidOpsInc/launch-sequence
workflow/policy-v2.yml) gives a Draft merge request tier T1, which runs only
the checks a broken push most often fails. These tests read .gitlab-ci.yml,
evaluate its workflow and job rules the way GitLab does for the expressions it
uses, and fail when

- a Draft pipeline runs anything but DRAFT_LANE, or misses part of it;
- a job is in neither DRAFT_LANE nor behind the T1 skip rule (a new job must
  pick its lane);
- a ready merge request, a merge train, the default branch or a tag loses any
  job it ran before the lane existed: the T1 skip rule must be inert there,
  even when someone sets LS_TIER to T1 by hand;
- a Draft-lane job needs a job outside the lane.

GitLab's rules are evaluated here for the forms this file uses: variables,
string and regex literals, ==, !=, =~, !~, && and || with parentheses.
`changes:` is taken as matched, the widest set a pipeline can get.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG: dict[str, Any] = yaml.safe_load((ROOT / ".gitlab-ci.yml").read_text())

# Keys at the top of .gitlab-ci.yml that are not jobs.
GLOBAL_KEYS = frozenset(
    {"include", "image", "stages", "variables", "workflow", "default", "cache", "services", "before_script", "after_script"}
)

# The T1 fast lane. Each failed catalog!283 pipeline on 2026-11-29 failed in
# one of these: tools (180782, 180929, 180973), yaml (180888), governance
# (181015), config-validation (181094), accessibility-summary (181178) and
# policy (181372). galaxy-collections feeds every .python_setup job.
DRAFT_LANE = frozenset(
    {
        "galaxy-collections",
        "yaml",
        "syntax",
        "lint",
        "collection-floor",
        "tools",
        "quickstarts",
        "config-validation",
        "governance",
        "accessibility-summary",
        "policy",
        "secret_hygiene",
    }
)
# From the included Jobs/Secret-Detection template; its rules run it on every
# merge request pipeline, Draft or not, while AST_ENABLE_MR_PIPELINES is "true".
TEMPLATE_JOBS = frozenset({"secret_detection"})
# Jobs that run on merge requests only (before the lane existed too).
MR_ONLY = frozenset({"cloud-init-schema", "debian13-quickstart", "debian13-vm-run"})
TAG_ONLY = frozenset({"release_assets", "release_evidence"})

T1_SKIP = {
    "if": '$LS_TIER == "T1" && $CI_PIPELINE_SOURCE == "merge_request_event" && $CI_MERGE_REQUEST_EVENT_TYPE != "merge_train"',
    "when": "never",
}

MR_BASE = {
    "CI_PIPELINE_SOURCE": "merge_request_event",
    "CI_MERGE_REQUEST_SOURCE_BRANCH_NAME": "agent/abc/topic",
    "CI_MERGE_REQUEST_IID": "283",
    "CI_DEFAULT_BRANCH": "main",
    "CI_OPEN_MERGE_REQUESTS": "Curiosity-Corp/catalog!283",
}
CONTEXTS: dict[str, dict[str, str]] = {
    "draft-mr": {**MR_BASE, "CI_MERGE_REQUEST_EVENT_TYPE": "merged_result", "CI_MERGE_REQUEST_DRAFT": "true", "CI_MERGE_REQUEST_TITLE": "Draft: ci: fast lane"},
    "draft-title-only": {**MR_BASE, "CI_MERGE_REQUEST_EVENT_TYPE": "detached", "CI_MERGE_REQUEST_TITLE": "Draft: ci: fast lane"},
    "ready-mr": {**MR_BASE, "CI_MERGE_REQUEST_EVENT_TYPE": "merged_result", "CI_MERGE_REQUEST_DRAFT": "false", "CI_MERGE_REQUEST_TITLE": "ci: fast lane"},
    "merge-train": {**MR_BASE, "CI_MERGE_REQUEST_EVENT_TYPE": "merge_train", "CI_MERGE_REQUEST_DRAFT": "false", "CI_MERGE_REQUEST_TITLE": "ci: fast lane"},
    "main": {"CI_PIPELINE_SOURCE": "push", "CI_COMMIT_BRANCH": "main", "CI_DEFAULT_BRANCH": "main", "CI_COMMIT_REF_NAME": "main"},
    "tag": {"CI_PIPELINE_SOURCE": "push", "CI_COMMIT_TAG": "v1.4.0", "CI_DEFAULT_BRANCH": "main", "CI_COMMIT_REF_NAME": "v1.4.0"},
}
DRAFT_CONTEXTS = ("draft-mr", "draft-title-only")
FULL_CONTEXTS = ("ready-mr", "merge-train", "main", "tag")


# --- A small evaluator for GitLab rules:if ------------------------------------

TOKEN = re.compile(
    r"""\s*(?:
      (?P<op>&&|\|\||==|!=|=~|!~|\(|\))
    | \$\{?(?P<var>\w+)\}?
    | "(?P<dq>[^"]*)"
    | '(?P<sq>[^']*)'
    | /(?P<re>(?:\\.|[^/\\])*)/(?P<flags>[a-z]*)
    | (?P<null>null)
    )""",
    re.VERBOSE,
)


def _tokens(expression: str) -> list[tuple[str, Any]]:
    tokens: list[tuple[str, Any]] = []
    position = 0
    expression = expression.strip()
    while position < len(expression):
        match = TOKEN.match(expression, position)
        if not match or match.end() == position:
            raise AssertionError(f"rules:if this test cannot read at {position}: {expression!r}")
        position = match.end()
        if match["op"]:
            tokens.append(("op", match["op"]))
        elif match["var"]:
            tokens.append(("var", match["var"]))
        elif match["dq"] is not None:
            tokens.append(("str", match["dq"]))
        elif match["sq"] is not None:
            tokens.append(("str", match["sq"]))
        elif match["re"] is not None:
            flags = re.IGNORECASE if "i" in match["flags"] else 0
            tokens.append(("re", re.compile(match["re"], flags)))
        else:
            tokens.append(("null", None))
    return tokens


class _Expr:
    def __init__(self, expression: str, env: dict[str, str]) -> None:
        self.tokens = _tokens(expression)
        self.index = 0
        self.env = env
        self.expression = expression

    def _peek(self) -> tuple[str, Any] | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def _take(self) -> tuple[str, Any]:
        token = self._peek()
        if token is None:
            raise AssertionError(f"rules:if ends early: {self.expression!r}")
        self.index += 1
        return token

    def evaluate(self) -> bool:
        value = self._or()
        if self._peek() is not None:
            raise AssertionError(f"rules:if has trailing tokens: {self.expression!r}")
        return value

    def _or(self) -> bool:
        value = self._and()
        while self._peek() == ("op", "||"):
            self._take()
            right = self._and()
            value = value or right
        return value

    def _and(self) -> bool:
        value = self._comparison()
        while self._peek() == ("op", "&&"):
            self._take()
            right = self._comparison()
            value = value and right
        return value

    def _value(self) -> Any:
        kind, value = self._take()
        if kind == "var":
            return self.env.get(value)
        if kind in ("str", "re", "null"):
            return value
        raise AssertionError(f"unexpected {value!r} in {self.expression!r}")

    def _comparison(self) -> bool:
        if self._peek() == ("op", "("):
            self._take()
            value = self._or()
            if self._take() != ("op", ")"):
                raise AssertionError(f"unbalanced parentheses: {self.expression!r}")
            return value
        left = self._value()
        token = self._peek()
        if token and token[0] == "op" and token[1] in ("==", "!=", "=~", "!~"):
            operator = self._take()[1]
            right = self._value()
            if operator in ("==", "!="):
                equal = left == right
                return equal if operator == "==" else not equal
            pattern = right if isinstance(right, re.Pattern) else re.compile(str(right or "").strip("/"))
            found = pattern.search(left or "") is not None
            return found if operator == "=~" else not found
        return bool(left)


def _true(expression: str, env: dict[str, str]) -> bool:
    return _Expr(expression, env).evaluate()


def _resolve(name: str, seen: tuple[str, ...] = ()) -> dict[str, Any]:
    if name in seen:
        raise AssertionError(f"extends cycle: {' -> '.join(seen + (name,))}")
    job = CONFIG[name]
    parents = job.get("extends", [])
    if isinstance(parents, str):
        parents = [parents]
    merged: dict[str, Any] = {}
    for parent in parents:
        merged.update(_resolve(parent, seen + (name,)))
    merged.update(job)
    return merged


JOBS = {
    name: _resolve(name)
    for name, job in CONFIG.items()
    if not name.startswith(".") and name not in GLOBAL_KEYS and isinstance(job, dict)
}
LOCAL_JOBS = {name: job for name, job in JOBS.items() if name not in TEMPLATE_JOBS}


def _pipeline_env(context: str, force_tier: str | None = None) -> dict[str, str] | None:
    """The variables a job's rules see, or None when workflow makes no pipeline."""
    env = {key: str(value) for key, value in (CONFIG.get("variables") or {}).items()}
    env.update(CONTEXTS[context])
    for rule in CONFIG["workflow"]["rules"]:
        if "if" in rule and not _true(rule["if"], env):
            continue
        if rule.get("when") == "never":
            return None
        env.update({key: str(value) for key, value in (rule.get("variables") or {}).items()})
        break
    else:
        return None
    if force_tier is not None:
        # A project or pipeline variable outranks workflow:rules:variables.
        env["LS_TIER"] = force_tier
    return env


def _when(rules: list[dict[str, Any]] | None, env: dict[str, str]) -> str | None:
    """What GitLab makes of a job: its when, or None when it is not created."""
    if rules is None:
        return "on_success"
    for rule in rules:
        if "if" in rule and not _true(rule["if"], env):
            continue
        when = rule.get("when", "on_success")
        return None if when == "never" else when
    return None


def _created(context: str, *, force_tier: str | None = None, strip_t1: bool = False) -> dict[str, str]:
    env = _pipeline_env(context, force_tier)
    assert env is not None, f"{context}: workflow creates no pipeline"
    created: dict[str, str] = {}
    for name, job in LOCAL_JOBS.items():
        rules = job.get("rules")
        if strip_t1 and rules is not None:
            rules = [rule for rule in rules if rule != T1_SKIP]
        when = _when(rules, env)
        if when is not None:
            created[name] = when
    return created


# --- The lane ------------------------------------------------------------------


def test_workflow_gives_each_pipeline_its_policy_v2_tier() -> None:
    tiers = {context: (_pipeline_env(context) or {}).get("LS_TIER") for context in CONTEXTS}
    assert tiers == {
        "draft-mr": "T1",
        "draft-title-only": "T1",
        "ready-mr": "T2",
        "merge-train": "T2",
        "main": "T3",
        "tag": "T3",
    }
    assert "LS_TIER" not in (CONFIG.get("variables") or {}), "LS_TIER is set per pipeline by workflow:rules only"


def test_draft_pipelines_keep_auto_cancel_on_first_failure() -> None:
    draft_rule = next(rule for rule in CONFIG["workflow"]["rules"] if (rule.get("variables") or {}).get("LS_TIER") == "T1")
    assert draft_rule["auto_cancel"] == {"on_job_failure": "all"}
    assert CONFIG["workflow"]["auto_cancel"] == {"on_new_commit": "interruptible"}


@pytest.mark.parametrize("context", DRAFT_CONTEXTS)
def test_a_draft_pipeline_runs_exactly_the_fast_lane(context: str) -> None:
    created = _created(context)
    assert set(created) == DRAFT_LANE, (
        f"Draft lane drifted: extra {sorted(set(created) - DRAFT_LANE)}, missing {sorted(DRAFT_LANE - set(created))}"
    )
    assert set(created.values()) == {"on_success"}, created


def test_every_job_picks_a_lane() -> None:
    for name, job in LOCAL_JOBS.items():
        rules = job.get("rules")
        if name in DRAFT_LANE:
            assert not any("LS_TIER" in str(rule.get("if", "")) for rule in rules or []), (
                f"{name} is in the Draft lane and must not test LS_TIER"
            )
        else:
            assert rules and rules[0] == T1_SKIP, (
                f"{name} is outside the Draft lane: start its rules with *t1_skip, or add it to DRAFT_LANE"
            )
            assert T1_SKIP not in rules[1:], name


def test_secret_detection_runs_on_draft_pipelines_from_its_template() -> None:
    assert "rules" not in CONFIG["secret_detection"], "secret_detection keeps the template's rules"
    assert CONFIG["variables"]["AST_ENABLE_MR_PIPELINES"] == "true"


def test_no_draft_lane_job_needs_a_job_outside_it() -> None:
    for name in DRAFT_LANE:
        for need in JOBS[name].get("needs") or []:
            needed = need["job"] if isinstance(need, dict) else need
            assert needed in DRAFT_LANE, f"{name} needs {needed}, which a Draft pipeline does not create"


# --- Nothing is lost before merge or on main -------------------------------------


@pytest.mark.parametrize("context", FULL_CONTEXTS)
def test_the_t1_rule_changes_nothing_outside_draft(context: str) -> None:
    assert _created(context) == _created(context, strip_t1=True)


@pytest.mark.parametrize("context", ("merge-train", "main", "tag"))
def test_a_hand_set_ls_tier_cannot_drop_jobs_from_the_merge_gate_or_main(context: str) -> None:
    assert _created(context, force_tier="T1") == _created(context)


@pytest.mark.parametrize("context", ("ready-mr", "merge-train"))
def test_a_ready_merge_request_runs_every_job(context: str) -> None:
    assert set(_created(context)) == set(LOCAL_JOBS) - TAG_ONLY


def test_main_runs_every_job_but_the_merge_request_and_tag_ones() -> None:
    assert set(_created("main")) == set(LOCAL_JOBS) - MR_ONLY - TAG_ONLY


def test_a_tag_builds_and_keeps_the_release() -> None:
    created = _created("tag")
    assert {"collection", "sbom", "provenance", "third_party", "release_assets", "release_evidence", "tools"} <= set(created)


@pytest.mark.parametrize("context", FULL_CONTEXTS)
def test_the_scanners_gate_t2_and_t3(context: str) -> None:
    # catalog#19: gitleaks and dependency-scan gate every ready merge request,
    # merge train, main and tag pipeline; a Draft keeps the fast lane.
    created = _created(context)
    assert created.get("gitleaks") == "on_success", context
    assert created.get("dependency-scan") == "on_success", context
    assert not {"gitleaks", "dependency-scan"} & DRAFT_LANE


def test_the_release_path_is_proven_before_a_tag() -> None:
    # catalog#19: the dry-run release evidence runs where the real one does not.
    for context in ("ready-mr", "merge-train", "main"):
        assert "release_evidence_dry_run" in _created(context), context
    assert "release_evidence_dry_run" not in _created("tag")


def test_heavy_jobs_wait_for_a_ready_merge_request() -> None:
    heavy = {
        "debian13-vm-run",
        "debian13-quickstart",
        "quickstart-check-preview",
        "platform-packages",
        "platform-evidence",
        "collection",
        "sbom",
        "provenance",
        "third_party",
        "release_assets",
        "release_evidence",
        "release_evidence_dry_run",
    }
    assert heavy <= set(LOCAL_JOBS)
    assert not heavy & DRAFT_LANE


# Infrastructure failures every job retries by default (catalog pipeline
# 188273: the merge train dropped a Renovate update when a node went NotReady).
RUNNER_FAILURES = frozenset(
    {"runner_system_failure", "stuck_or_timeout_failure", "scheduler_failure", "api_failure", "data_integrity_failure"}
)


def test_jobs_retry_runner_failures_and_never_a_failing_script_by_default() -> None:
    retry = CONFIG["default"].get("retry")
    assert isinstance(retry, dict), "default.retry must list the failures it retries, not retry everything"
    assert retry.get("max") == 2
    assert set(retry.get("when", [])) == RUNNER_FAILURES


def test_a_job_with_its_own_retry_still_retries_runner_failures() -> None:
    for name, job in CONFIG.items():
        if name in GLOBAL_KEYS or not isinstance(job, dict) or "retry" not in job:
            continue
        own = job["retry"]
        assert isinstance(own, dict), f"{name}: retry must name its failure kinds"
        assert {"runner_system_failure", "stuck_or_timeout_failure"} <= set(own.get("when", [])), name
