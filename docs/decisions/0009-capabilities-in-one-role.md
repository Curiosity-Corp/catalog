# 0009: Capabilities in one role, selected by a variable

- Status: accepted
- Date: 2026-11-28
- Deciders: catalog maintainers (Claude, as owner of the collection's design)
- Affects: `developer_workstation` (a new public variable,
  `workstation_capabilities`, default every capability; a capability gate on
  each top-level task and update component); eight new thin roles,
  `workstation_<capability>`. No default value, tag, profile or platform
  changes: a host that sets nothing runs exactly what it ran before.
- Issues: catalog#26; builds on catalog#32 (decision 0008)

## Context

`developer_workstation` is one role of about 2,000 task entries. A lab that
wants only the updates, only the security baseline or only the science stack
has to take the whole role, or select tags, which an inventory cannot set
and which cut across the role's concerns (`packages`, `python`, `git`). The
issue asks for capability-focused public units that can be adopted on their
own, a compatibility path for the current role, examples, and measurements.

The tasks are not independent. The update transaction installs components of
every concern inside one snapshot, health check and rollback; facts set early
(`latest_github_releases`, `workstation_update_install_allowed`, the
dotfiles detection) are read by later tasks of other concerns; and 30 tests
read the task files at their current paths.

## Decision

The role keeps its tasks and gains capabilities: packages, system, security,
updates, developer, science, desktop and hardware.

- `workstation_capabilities` (default all eight) selects them. A capability
  brings those it needs, from one complete map in `vars/main.yml` whose order
  is the run order (docs/capabilities.md#dependency-order).
- Each top-level task of `tasks/main.yml` and each component of the update
  transaction names its capability first in its `when`. The checks, the
  capability resolution, home ownership, the update control plane and the
  update transaction always run. Nothing is reordered and no file moves.
- Each capability has a thin role, `workstation_<capability>`, that runs
  `developer_workstation` with that capability alone: the public unit a
  playbook can name. `developer_workstation` stays the role that holds the
  tasks and the compatibility path: a playbook that names it is unchanged.
- `tests/test_capabilities.py` fails when a task is neither gated nor listed
  as always running, when the map is incomplete or out of order, or when a
  thin role, example or doc section is missing.

## Safety impact

Nothing changes on a host that does not set `workstation_capabilities`: every
gate is true by default and comes first in its `when`, so the rest of each
condition and the task order are as before. A host that drops a capability
keeps what that capability installed; nothing is removed. An unknown
capability stops the run in validation, before any change.

## Alternatives considered

- Moving each capability's tasks into its own role: 117 task files and the
  update transaction would be split across roles, cross-capability facts
  would have to become public interfaces first, every test that reads a task
  file would move, and the role path every lab uses would change. The thin
  roles give playbooks the same unit now; tasks can still move one capability
  at a time later, behind the same variable and role names.
- Tags: an inventory cannot set them, and the existing tags name concerns
  inside capabilities, not capabilities.
- One role per capability with `meta/main.yml` dependencies: dependencies run
  once per play with their own variables, so two capabilities would run the
  base role twice with different selections and no single update transaction.

## Consequences

- A lab can take one capability by a variable or a role name, and the run
  says which capabilities it took and which it added.
- A new top-level task must name its capability (or be listed as always
  running), and a fact read across capabilities must be a declared need.
- Thin roles named together on one host each run the checks and the update
  control plane; docs/capabilities.md says to use the variable for several
  capabilities.
