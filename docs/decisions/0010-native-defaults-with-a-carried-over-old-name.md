# 0010: Native defaults with a carried-over old name

- Status: accepted
- Date: 2026-11-29
- Deciders: catalog maintainers (Claude, as owner of the collection's design)
- Affects: every renamed variable of `developer_workstation` (all 537);
  `tasks/deprecated-variables.yml`, `meta/variable_renames.yml`,
  `defaults/main.yml`. No default value, tag, profile, platform or schema
  changes. Supersedes the fallback mechanism of 0008; its naming rule stands.
- Issues: catalog#188; follows catalog#32

## Context

Decision 0008 moved the logging family by giving each new name the default
`"{{ <old> | default(<value>) }}"`. Moving the other 532 variables that way
breaks what reads the defaults as data: `docs/reference.md` would show a
template instead of a value for every variable, `catalog-tools register`
reads `apt_vendor_repos` and `latest_github_repositories` as mappings, the
reference generator lists the hardware profiles from the
`hardware_profiles` mapping, and about a hundred tests read
`DEFAULTS[...]` values. Templated defaults would also hide each value's type
from the argument spec until run time.

## Decision

`defaults/main.yml` defines only the new name, with its plain value. At the
start of the run `tasks/deprecated-variables.yml` loads the role defaults with
`include_vars` (as `_workstation_role_defaults`) and, for each old name still
set whose new name still equals its default, copies the old value to the new
name with `set_fact`. It warns for every old name still set, and says when both
are set to different values that the new one is used.

## Safety impact

A host keeps every value it set, under either name: the copy happens before
the configuration validation and before any task that reads the variable. A
`set_fact` ranks above inventory, play and local-vars values but only ever
fills a new name that nobody set, so the new name still wins wherever it is set,
and `-e` still wins over everything. The one case the role cannot tell apart is
a new name set to exactly its default while the old name holds another value:
the old value applies. It is documented in `docs/variable-names.md` and
covered by `tests/variable_names/play-fixture.yml`. Values are never printed.

## Alternatives considered

- Keep 0008's `default()` fallback for every variable: rejected for the
  reasons above; it turns 537 defaults into templates.
- A plain set_fact shim that always copies old to new (0008 rejected it): still
  rejected. It would let an old name beat a new one. Comparing against the role
  default first is what keeps the new name's precedence.
- Role-name prefixes, to satisfy ansible-lint's `var-naming[no-role-prefix]`:
  rejected for the reasons in 0008. That rule wants the role directory name
  (`developer_workstation_`), exempts only a leading `_` or `ansible_` and has
  no setting for another prefix, so `.ansible-lint` keeps skipping it and
  `tests/test_variable_names.py` enforces `workstation_` on every default and
  argument-spec option of both roles.

## Consequences

- Every row of `docs/variable-names.md` is `scoped` or `renamed`; the tests
  refuse a `planned` row and an unprefixed public variable.
- `docs/reference.md` shows real defaults and types for the renamed variables.
- `1.0.0` removes the old names, the carry-over and the warning together, and
  turns a still-set old name into a validation error that names the new one.
- Revisit if Ansible gains native variable aliases or deprecation for role
  variables.
