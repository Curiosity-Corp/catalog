"""Decisions for the catalog export runner: which refs ship, how filter-repo is
invoked, and when a push is allowed.

Pure functions only. The mirror clone, the rewrite and the push are driven by the
job that calls these; nothing here touches a remote. Counts are reported per
check label, never with a matched value.
"""

SHIPPED_PREFIXES = ("refs/heads/", "refs/tags/")


def ship_refs(refs):
    """Only branches and tags leave the scratch clone; MR, pipeline and other refs are dropped."""
    return [ref for ref in refs if ref.startswith(SHIPPED_PREFIXES)]


def filter_repo_args(paths_file, replace_file, mailmap_file):
    """Arguments for git filter-repo in the scratch clone. No push, no force."""
    return [
        "git",
        "filter-repo",
        "--paths-from-file", paths_file,
        "--invert-paths",
        "--replace-text", replace_file,
        "--mailmap", mailmap_file,
    ]


def decide(counts, target_refs):
    """Return ("push", reason) only when every check reads zero and the target is empty.

    Otherwise ("stop", reason) naming the failing check labels and their counts.
    """
    if target_refs:
        return ("stop", "target project already has refs; export only into an empty project")
    nonzero = sorted((label, value) for label, value in counts.items() if value)
    if nonzero:
        detail = ", ".join(f"{label}={value}" for label, value in nonzero)
        return ("stop", f"checks not zero: {detail}")
    return ("push", "all checks zero, target empty")
