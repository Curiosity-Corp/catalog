# Threat model

This is the public threat model for the `curiosity.workstation` collection. It
says what a role that runs as root can affect, what it trusts, which failures
matter to students and researchers, and which test, if any, holds each control
in place. `tests/test_governance_docs.py` checks that every test file named here
exists, so the map does not rot silently.

Review it at the annual review in [GOVERNANCE.md](../GOVERNANCE.md) and again
whenever an integration is added, changed or removed (see
[Revisiting the model](#revisiting-the-model)).

## What the role can affect

The role runs through `become: true`. It can install and remove packages,
write APT sources and keyrings, change services and timers, edit the firewall,
install certificate authorities into the system trust store, write under
`/etc` and `/var/lib`, create or modify user accounts and files in home
directories, and reboot-sensitive pieces such as display and network
configuration. A defect or a compromised input therefore has the reach of an
administrator on every machine the role touches.

## Who matters

- A student or researcher with one laptop and no administrator to call.
- A lab running a shared or kiosk-style machine for several people.
- A maintainer who must approve a release without a security team.

Failures that matter most, in order: loss of research data or work in progress,
a machine that no longer boots or logs in, silent installation of something
unverified, and trust in a certificate authority the user did not choose.

## Trust boundaries

| Boundary | We trust | We do not trust | How it is enforced |
| --- | --- | --- | --- |
| Upstream release APIs (GitHub, GitLab) | That a tagged release exists | An unauthenticated answer as proof of integrity; a failed answer as permission to install an older build | Assets are chosen only when the API lists a SHA-256 digest, and failed discovery stops the run |
| Package managers (APT, pip, pipx) | Signed repository metadata | Unsigned or mutable installer scripts | `signed-by` keyrings, keyrings refetched through one shared flow, no shell pipelines that dearmor keys outside it |
| Host-local secrets (tokens, passwords, keys) | The operator's inventory or vault | The repository, logs and bug reports | None committed; `no_log` on secret-bearing tasks, enforced by `tests/test_no_log_policy.py` (inventory: `docs/secret-handling-audit.md`); secret scanning in CI |
| Controller-supplied files (custom CA bundles) | The operator who supplied them | Anything inside the public repository | The role ships no certificates; the operator names each file |
| The machine's own state before a run | Nothing | A partial earlier run | Snapshot before change, health check after, automatic rollback |
| Other users on a shared machine | Nothing beyond their own account | Their files and sessions | Per-user paths, cleanup that excludes live sessions, opt-in cleanup |
| Vendor binaries and installers that run as root (Claude Code, PIA, fleetd, kubectl, Helm, Go, Codex) | A pinned SHA-256, or a release manifest signed by a pinned key fingerprint | The download URL, the vendor's current "latest" answer, a cached file that was never verified | One verified-download flow; installers run only the verified file |
| Suite catalogs, overlay networks and device enrolment (HyperSystem desktop, OpenZiti, fleetd) | The operator who turns the integration on and supplies the token or secret | A machine that did not opt in; the catalog's network answer as permission to configure the tunnel | Off by default and naming no site; tokens and enrol secrets are used once, root-only and never printed |
| A user's own dotfiles repository | The user, for their own home | The role, to overwrite what the user changed | `workstation_user_dotfiles_apply: review` hands the home to the repository's own review gate |

## Risks, controls and evidence

Each row names the control, then the test that holds it, or states the
limitation honestly where no test does.

| Area | Risk | Control | Evidence |
| --- | --- | --- | --- |
| Supply chain | An upstream release is replaced or tampered with | Verified SHA-256 asset digests; refuse to proceed without them | `tests/test_sunshine_asset_selection.py` (an unpublished release selects nothing, so the assertion fails); `tests/test_restricted_network.py` (failed discovery installs nothing) |
| Supply chain | A vendor APT key or source is changed by a mutable step | Keyrings always refetched and converged through one flow; no shell pipelines that dearmor outside it | `tests/test_apt_keyring_policy.py` |
| Supply chain | The collection artifact itself is swapped | CI builds the artifact, an SBOM and provenance metadata; release checklist compares checksums | CI jobs `collection`, `sbom` (dependency-complete CycloneDX, schema-validated and checked for completeness, `docs/sbom.md`), `provenance`; `tests/test_public_contract.py` (metadata). Limitation: release signing is not in place yet |
| Supply chain | A vulnerable dependency is pulled in by a pin | Renovate configuration, digest-pinned CI images and a hash-checked CI tooling lock (`docs/ci-toolchain.md`), and secret scanning in CI | `tests/test_public_contract.py::test_renovate_is_public_and_valid_json`, `::test_ci_toolchain_is_locked`; CI job `secret_detection`. Limitation: no automated license or vulnerability gate on Python packages the role installs for users |
| Privilege escalation | A mistyped or non-boolean variable silently changes which privileged tasks run | Conditionals must be real booleans; tagged includes apply their tags to the included tasks | `tests/test_conditionals_are_boolean.py`; `tests/test_include_tags_apply.py`; ansible-lint in CI. Limitation: there is no complete review of every `command` and `shell` task for injection from variable values |
| Privilege escalation | A per-user systemd or session helper acts beyond its user | User-scoped masks are opt-in and native | `tests/test_user_systemd_policy.py` |
| Private CA | A certificate authority is trusted that the user did not choose | Empty by default; only operator-named files are installed | `tests/test_public_contract.py::test_defaults_are_safe_for_unrelated_machines`; `tests/test_quickstarts.py` (the thin-client example uses a placeholder path). Limitation: the role does not check a CA's name constraints or pin its fingerprint; review the file before listing it |
| Identity | A private identity provider or overlay network is configured by default | Keycloak, OpenZiti, Coder and streaming default off; host pins and domains default empty | `tests/test_public_contract.py::test_defaults_are_safe_for_unrelated_machines` |
| Identity | Shared-machine cleanup removes another user's live session files | Cleanup is off by default and excludes live sessions | `tests/test_tmp_hygiene.py`. Limitation: no test covers one user reading another's files; that relies on ordinary file permissions |
| Network | A machine exposes services to an untrusted LAN | Default-deny firewall option with trusted-interface SSH, mDNS and MTA silenced on untrusted LANs, strict DNS-over-TLS per link | `tests/test_firewall_posture.py`. Limitation: the firewall is turned on by the operator or a hardware profile, not for every machine |
| Network | A proxy or outage silently downgrades the run | The run fails closed and writes no state | `tests/test_restricted_network.py` |
| Network | A notebook or dev server is exposed publicly by accident | Examples bind to loopback and keep the token on | `tests/test_quickstarts.py`; `docs/evidence/notebook-loopback-check.md` (one manual run) |
| Rollback | An update leaves the machine broken | Snapshot before change, health check, automatic rollback, quarantine of a bad release | `tests/test_update_policy.py`; `tests/test_update_rollback_symlinks.py`; `tests/test_update_snapshot_retention.py` |
| Rollback | Rollback follows a symlink out of the snapshot | Snapshot records symlinks as links and never follows them | `tests/test_update_rollback_symlinks.py` |
| Rollback | Rollback fails on a read-only or damaged state directory | The snapshot and retention rules above | Limitation: only the cases above are tested; a full rollback drill on a disposable machine is on the roadmap, none yet |
| Data loss | Storage migration destroys data | Never writes live mount files before a verified copy and cutover marker; refuses devices with signatures; seed sync never deletes | `tests/test_workstation_storage.py` |
| Data loss | Cleanup deletes work in progress | Off by default; excludes live sessions; ages configurable | `tests/test_tmp_hygiene.py` |
| Disclosure | Real credentials or private hostnames land in the public repository | Marker scan of roles, playbooks and renovate configuration; secret scanning | `tests/test_public_contract.py::test_private_material_is_not_in_the_public_surface`; `tests/test_quickstarts.py` (examples); CI job `secret_detection` |
| Process | A leftover merge-conflict marker or half-applied change ships | Marker scan | `tests/test_no_conflict_markers.py` |
| Supply chain | A vendor binary or installer that runs as root is swapped upstream | Pinned SHA-256 or a manifest signed by a pinned key; a valid signature from any other key is refused; the installer runs only the verified file; fleetd checks the package signature before it trusts any checksum | `tests/test_verified_download.py::test_valid_signature_from_an_unpinned_key_is_refused`; `tests/test_verified_download.py::test_installers_run_only_the_verified_file`; `tests/test_verified_download_vendors.py::test_claude_code_release_check_rejects_an_altered_real_manifest`; `tests/test_fleetd.py::test_signature_is_verified_before_any_checksum_is_trusted`. Limitation: a pin is only as good as the review that set it, and moving a pin (the PIA build, the Claude Code release key) is a manual, reviewed change |
| Supply chain | An opt-in vendor APT source (StreamStack) or its access token is abused | Off by default (the vendored release stays); `signed-by` a keyring with a pinned fingerprint; the token lives in a root-only file written by a bootstrap that never prints it | `tests/test_streamstack_apt.py::test_the_apt_source_is_signed_by_the_pinned_keyring`; `tests/test_streamstack_apt.py::test_the_credentials_must_be_root_only_and_come_from_the_bootstrap`; `tests/test_streamstack_apt.py::test_a_malformed_secret_keeps_the_old_file_and_prints_nothing_of_it` |
| Identity | A suite or device-management integration is configured on a machine that did not ask for it, or its enrolment token or enrol secret leaks | HyperSystem desktop and fleetd default off and name no site; the desktop checks the tunnel but never configures it, enrols only its own identity from a supplied token and never prints it; the fleetd enrol secret is written root-only and never logged | `tests/test_hypersystem_desktop.py::test_defaults_are_off_and_name_nothing_private`; `tests/test_hypersystem_desktop.py::test_task_group_checks_ziti_but_never_configures_it`; `tests/test_hypersystem_desktop.py::test_check_mode_run_previews_the_enrollment_and_never_prints_the_token`; `tests/test_fleetd.py::test_secret_is_written_root_only_and_never_logged` |
| Identity | A git token for a workspace service or the pull repository leaks or is offered to another host | The workspace helper is off by default, wired for one host, keeps nothing on `store` or `erase` and never prints the token; the pull wrapper's helper replaces inherited helpers and answers only `get` | `tests/test_workspace_credential_helper.py::test_service_refusing_the_token_fails_clearly_without_printing_it`; `tests/test_workspace_credential_helper.py::test_store_and_erase_keep_nothing`; `tests/test_ansible_pull_poll.py::test_credential_helper_answers_only_get` |
| Privilege escalation | A per-user install reaches an account nobody listed, or a crafted entry writes outside a home | `workstation_claude_native_users` is empty by default; names and homes are validated before the install and run through the same per-user task file | `tests/test_claude_native_users.py::test_default_adds_no_account`; `tests/test_claude_native_users.py::test_malformed_accounts_fail`; `tests/test_claude_native_users.py::test_validation_runs_before_the_install_and_under_the_same_switch` |
| Network | Traffic from an app routed through the PIA tunnel leaves outside it | The app runs in a fail-closed network namespace; a tunnel without a handshake is torn down, not left half built; no login, token or key reaches an argument list | `tests/test_pia_tunnel.py::test_a_missing_handshake_removes_the_half_built_tunnel`; `tests/test_pia_tunnel.py` (argument and output checks). Limitation: the tunnel is a hardware-profile option tested with stand-in commands, not against the live service |
| Rollback | A bad catalog change reaches every machine within minutes through the `ansible-pull` poll | The poll only starts the normal converge (same ring gate, snapshot and rollback); later rings wait for the observation window; a failed fetch never reapplies an old checkout | `tests/test_ansible_pull_poll.py::test_later_ring_waits_for_the_observation_window`; `tests/test_ansible_pull_poll.py::test_failed_fetch_never_reapplies_the_old_checkout`; `tests/test_ansible_pull_poll.py::test_poll_starts_the_baseline_unit_instead_of_converging_itself` |
| Data loss | The role overwrites a user's own edits to managed dotfiles | `review` mode clones without applying and runs the repository's own gate; a home with its own chezmoi source keeps its shell and tmux files | `tests/test_user_dotfiles.py::test_review_mode_clones_without_applying_then_runs_the_gate`; `tests/test_user_dotfiles.py::test_chezmoi_home_skips_the_shell_fallback_and_tmux_block`. Limitation: the default stays `force` for existing machines, so local edits to managed dotfiles are overwritten unless the operator chooses `review` |

## What is out of scope

- A malicious operator or a compromised controller: the role runs what the
  operator tells it to.
- A compromised upstream vendor whose signed packages are themselves malicious.
- Physical attacks on a machine, firmware compromise, and hardware-specific
  vulnerabilities.
- Application security of the tools the role installs.

## Revisiting the model

Change this page in the same merge request that does any of the following, and
say in the description what you reviewed:

- adds, removes or changes the default of an integration (identity, tunnels,
  streaming, remote access, a new network service);
- adds a new source of downloaded code or a new package repository;
- changes snapshot, rollback or quarantine behaviour;
- adds a new way to run as another user or to install a certificate.

The merge request template has a checkbox for this.

## Review history

| Date | What was reviewed | Outcome |
| --- | --- | --- |
| 2026-11-04 | Initial model | Written by an automated agent for maintainer review |
| 2026-11-26 | Release SBOM, CI toolchain lock, secret-handling audit | Supply-chain and host-local-secret rows updated |
| 2026-11-29 | Integrations added since the model was written: verified vendor downloads (Claude Code, PIA, fleetd), the opt-in StreamStack APT source, HyperSystem desktop with OpenZiti enrolment, fleetd, the workspace git credential helper, `workstation_claude_native_users`, the PIA app tunnel, the `ansible-pull` poll and the dotfiles review gate | Three trust boundaries and nine risk rows added; the dotfiles default and manual pin moves recorded as limitations |
