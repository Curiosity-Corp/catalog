"""Zero-check and guards for the catalog export job.

Reports counts per rule only. Never prints or returns a matched value.
Rules come from a private input file that never enters the exported tree.
"""
import pathlib
import re


def load_rules(path):
    """Read 'label<TAB>regex' lines; skip blanks and '#' comments."""
    rules = {}
    for raw in pathlib.Path(path).read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        label, _, pattern = line.partition("\t")
        if not label or not pattern:
            raise ValueError("malformed rule line (label and pattern required)")
        rules[label] = pattern
    if not rules:
        raise ValueError("rule file holds no rules; refusing an empty check")
    return rules


def count_leaks(text, rules):
    """Return {label: match_count}. Values are not returned."""
    return {label: len(re.findall(pattern, text)) for label, pattern in rules.items()}


def target_is_empty(existing_refs):
    """The export may push only into a project with no refs at all."""
    return len(existing_refs) == 0


def may_push(counts):
    """Push only when every rule reads zero."""
    return all(value == 0 for value in counts.values())
