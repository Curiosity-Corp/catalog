# 0008: Collection-scoped variable names, moved family by family

- Status: accepted
- Date: 2026-11-28
- Deciders: catalog maintainers (Claude, as owner of the collection's design)
- Affects: every public variable name of `developer_workstation`; the first
  family moved is logging (`logrotate_*`, `rsyslog_*`). No default value,
  tag, profile, platform or schema changes.
- Issues: catalog#32; catalog#26 depends on it

## Context

Most of the role's 568 variables have unprefixed names (`ziti_enabled`,
`dev_user`, `swap_size_gb`). In a lab's inventory they share one namespace with
every other role, and `.ansible-lint` has skipped
`var-naming[no-role-prefix]` since the start because of them. Renaming them at
once would break every lab that sets one, and the stable contract promises a
deprecation window before any rename. catalog#26 is about to split the role
into capability roles, so a name tied to today's role would have to change again
when its tasks move.

## Decision

Every public variable gets one collection-scoped name, `workstation_<current
name>` (`developer_workstation_<x>` becomes `workstation_<x>`; names already
starting with `workstation_` keep theirs). Families move one at a time. A moved
variable's default is `"{{ <old> | default(<value>) }}"`: the new name wins
wherever it is set, then the old name, then the default. Every run that still
sets an old name warns, listing the new name and the release that removes the
old one. Old names are removed only at a major release, after a window of at
least two minor releases and 90 days. `1.0.0` removes those whose window has
run out; later ones wait for `2.0.0`. `docs/variable-names.md` publishes the
whole mapping and `roles/developer_workstation/meta/variable_renames.yml`
records what has moved.

## Safety impact

Nothing changes on a research machine: every moved variable resolves to the
value it had, whichever name the host uses, and the warning task only reads
variables. A host that sets an old name sees a warning on each run until it is
renamed. The check runs before validation and under every `--tags`, and never
prints a value, so a secret set under an old name stays hidden.

## Alternatives considered

- Role-name prefixes (`developer_workstation_*`), the form ansible-lint's
  `no-role-prefix` asks for: rejected. The capability split (catalog#26) would
  rename every variable a second time. ansible-lint keeps skipping that rule,
  and `tests/test_variable_names.py` checks the collection prefix instead.
- A short prefix such as `cw_`: rejected. It is cryptic in an inventory, and
  `workstation_` is already the name of 51 variables and of the storage role.
- Renaming every variable in one release: rejected. It breaks every lab at once
  and leaves no window.
- A set_fact shim that copies old values into new names: rejected. A set_fact
  ranks above inventory and play variables, so an old name would beat a new
  one, and the role could not tell which of the two a host set. A default that
  falls back to the old name keeps Ansible's own precedence.

## Consequences

- Each remaining family moves in its own change, by the steps in
  `docs/variable-names.md#moving-a-family`, with a "Deprecated" changelog
  entry. Tracked on catalog#32's follow-up issues, family by family.
- `tests/test_variable_names.py` (policy job) holds the mapping, the renames
  file, the defaults, the spec, tasks and templates together.
  `tests/variable_names/play-fixture.yml` (config-validation job) proves the
  precedence and the warnings.
- `docs/reference.md` shows a moved variable's default as a template. Its type
  is the spec's.
- Revisit if Ansible gains native variable aliases or deprecation for role
  variables.
