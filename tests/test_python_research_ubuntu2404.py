"""catalog#134: the Python research profile is recorded on a second Ubuntu LTS.

The first record (docs/evidence/python-research-sample-install.md) is Ubuntu
26.04. This pins the second record for Ubuntu 24.04 next to it, and the CI job
that reruns the same validation on that image. The record is only checked for
shape and for leaks: the numbers come from a real run and are not re-derived here.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs/evidence/python-research-ubuntu-2404-sample-install.md"
FIRST = ROOT / "docs/evidence/python-research-sample-install.md"
CI = ROOT / ".gitlab-ci.yml"
JOB = "research-profile-ubuntu2404"


def _ci() -> dict:
    return yaml.safe_load(CI.read_text())


def test_second_evidence_file_sits_next_to_the_first():
    assert FIRST.is_file()
    assert EVIDENCE.is_file(), "record the Ubuntu 24.04 run next to the 26.04 one"


def test_evidence_records_release_python_pip_timings_and_result():
    text = EVIDENCE.read_text()
    assert re.search(r"Ubuntu 24\.04", text), "must name the Ubuntu LTS"
    assert re.search(r"python 3\.\d+\.\d+", text), "must record the Python version"
    assert re.search(r"pip \d+\.\d+(\.\d+)?", text), "must record the pip version"
    assert re.search(r"venv create \+ install: \d+(\.\d+)? s", text), "must record the timing"
    assert re.search(r"Result: (passed|failed)", text), "must record the result"


def test_evidence_has_no_hosts_addresses_or_paths():
    text = EVIDENCE.read_text()
    assert not re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", text), "no IP addresses"
    assert "/home/" not in text and "@" not in text, "no user paths or e-mail-like names"
    assert not re.search(r"\bdm\d", text), "no test bed or workstation host names"


def test_ci_reruns_the_validation_on_ubuntu_2404():
    job = _ci()[JOB]
    assert job["image"] == "public.ecr.aws/docker/library/ubuntu:24.04"
    assert any("scripts/validate_python_research.py" in line for line in job["script"])
    assert job["artifacts"]["when"] == "always"
