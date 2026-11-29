# Curiosity Workstation

> **Deliberate split.** This repository (`catalog`) is the reusable, scrubbed open-source base of Curiosity Workstation: no internal hostnames, trust anchors, inventories, credentials or secret-store paths, and it must work without Curiosity network access. Its private downstream is [`Curiosity-Corp/catalog-internal`](https://git.developerdojo.org/Curiosity-Corp/catalog-internal), which carries Curiosity Research Corporation's organization-specific operations (private workstation policy, the `agent_workstation` profile for many concurrent agent sessions per host, internal host inventories). The two repositories are kept separate on purpose and neither is a duplicate to archive. General improvements land here first and are brought into `catalog-internal` deliberately.

Curiosity Workstation is a free, open-source Ansible role and collection for
maintaining Linux computers and research VMs. It provides a dependable,
repeatable baseline for students and researchers so they can spend their time
on studies and research instead of system maintenance.

The project is maintained by Curiosity Research Corporation, a non-profit. It
is designed for personal machines, university labs, research groups, and
ephemeral development workspaces. It does not require a Curiosity account or
access to Curiosity infrastructure.

## What it manages

The `developer_workstation` role is organized around a small number of
profiles and independently tagged task groups:

- conservative package and security updates with health checks, provenance,
  snapshots, quarantine, and rollback;
- developer, scientific Python, data-science, CLI, container, Kubernetes, and
  infrastructure tooling;
- desktop, lightweight desktop, thin-client, and kiosk workstation profiles;
- hardware-aware drivers and power-management settings;
- optional firewall, disk-health, firmware, cleanup, and self-healing timers;
- optional Coder, Keycloak, OpenZiti, remote streaming, custom CA, and chat
  integrations;
- an optional suite desktop package (`hypersystem_desktop`) that installs the
  web apps a person's roles allow as PWAs on a laptop.

Integrations that depend on an organization's private services are disabled by
default. The role never ships private hostnames, credentials, CA material, or
secret-store paths. Supply those values through host/group variables,
Ansible Vault, or a secret manager.

## Status

This repository is in the public-hardening phase. The first collection version
is `0.1.0`; the compatibility matrix and release checklist live in
[`docs/compatibility.md`](docs/compatibility.md) and
[`docs/release-checklist.md`](docs/release-checklist.md). The
[0.1.0 release notes](docs/releases/0.1.0.md) cover installing from the
artifact, supported platforms, migration from a git checkout and rollback; the
release is prepared but not published yet.

Review the role in a disposable VM before applying it to a real workstation.
It changes packages, services, users, firewall rules, and system files. A
successful syntax check is not a guarantee that every optional hardware or
vendor integration works on a particular machine.

## Quick start

Install Ansible and the collection dependency on a clean controller:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip ansible-core ansible-lint yamllint pyyaml
ansible-galaxy collection install -r requirements.yml
```

Create an inventory for the machine you intend to manage. The checked-in
playbook targets localhost as a convenient example, so a local run can look
like this after reviewing the variables:

```bash
ansible-playbook \
  -i localhost, \
  -c local \
  playbooks/site.yml \
  -e "workstation_dev_user=$USER" \
  -e "workstation_dev_user_home=$HOME" \
  --become
```

For a first pass, use a disposable VM and select only a tagged task group,
such as `--tags updates` or `--tags packages`. Read
[`docs/dry-run-and-preview.md`](docs/dry-run-and-preview.md) first: it shows
how to preview with `--check --diff` and where check mode cannot predict what
the role will do. The role's default desktop
profile still installs a substantial workstation baseline; set the profile and
feature variables explicitly for a smaller machine.

## Collection usage

Build the collection artifact locally:

```bash
scripts/build-collection.sh
ansible-galaxy collection install curiosity-workstation-0.1.0.tar.gz
```

The build is reproducible and CI checks what is in it; see
[docs/collection-artifact.md](docs/collection-artifact.md). To install a
release artifact instead, and to move from a git checkout, follow the
[release notes](docs/releases/0.1.0.md).

Then use the role from a playbook:

```yaml
---
- name: Maintain a research workstation
  hosts: research_workstations
  become: true
  roles:
    - role: curiosity.workstation.developer_workstation
```

The collection metadata is in [`galaxy.yml`](galaxy.yml). Publishing to
Ansible Galaxy is a release milestone, not a claim that the registry already
contains this project.

## Configuration

The most important variables are:

| Variable | Default | Purpose |
| --- | --- | --- |
| `workstation_profile` | `desktop` | `desktop`, `workspace`, `thin-client`, or `byod-kiosk` |
| `workstation_dev_user` / `workstation_dev_user_home` | `curiosity` / `/home/curiosity` | Account that owns user-scoped tools |
| `workstation_apt_upgrade_enabled` | `true` | Enable safe APT maintenance |
| `workstation_coder_cli_enabled` | `false` | Opt into a configured Coder deployment |
| `workstation_cloud_clis_enabled` | `true` | Install the desktop/workspace Azure, AWS, and GitLab CLI baseline |
| `workstation_keycloak_sso_enabled` | `false` | Opt into Keycloak login integration |
| `workstation_ziti_enabled` | `false` | Opt into OpenZiti and supply local domains/provider |
| `workstation_sunshine_enabled` | `false` | Opt into remote desktop streaming |
| `workstation_hypersystem_desktop_enabled` | `false` | Install a suite's web apps for the person's roles as PWAs in one Chromium-family browser, with launchers and a dedicated suite profile, reached through the `ziti` task group's tunnel ([docs](docs/hypersystem-desktop.md)) |
| `workstation_streamstack_enabled` | profile flag | Teams/Zoom/OBS studio: DSLR + capture card cameras, voice chain, `streamstack doctor` ([docs](docs/streamstack.md)) |
| `workstation_bitwarden_browser_extensions_enabled` | `true` | Force-install the Bitwarden extension in Chrome, Edge and Brave (one managed-policy file per installed browser; `workstation_bitwarden_chromium_extension_targets` lists them). Firefox is covered by its own policy. Set `false` where automation-driven browsers must not see the first-run tab |
| `workstation_chromium_removed_extensions` | `[]` | Chromium store ids removed from every Chrome, Edge and Brave profile (managed `ExtensionSettings`, `installation_mode: removed`, in `25-removed-extensions.json` per installed browser). The browser also refuses to reinstall them. Empty: the policy file is deleted |
| `workstation_bitwarden_desktop_enabled` | `true` | Install the official Bitwarden desktop `.deb` system-wide on x86_64 `desktop` workstations (users sign in themselves) and its polkit unlock policy, so the app never runs `pkexec` itself |
| `workstation_litra_cli_enabled` | from hardware profile (`false` unless the profile sets `litra_cli: true`, as `deskmeet-b760` does) | Install the `litra` CLI to control Logitech Litra lightbars |
| `workstation_logitech_g604_enabled` | from hardware profile (`false` unless the profile sets `logitech_g604: true`, as `deskmeet-b760` does) | Map the G604 wheel tilt to copy/paste and thumb button 3 to a Litra lightbar toggle while the mouse is attached |
| `workstation_samsung_tv_cli_enabled` | from hardware profile (`false` unless the profile sets `samsung_tv_cli: true`, as `deskmeet-b760` does) | Install `curiosity-tv`, a CLI that controls the Samsung Tizen TV used as the monitor (power, keys, volume, apps, browser) without the remote |
| `workstation_minimal_desktop_double_click_ms` | from hardware profile (`500` unless the profile sets `double_click_ms`, as `deskmeet-b760` does with `200`) | Openbox and GTK double-click interval |
| `workstation_i915_pcon_frl_444_enabled` | from hardware profile (`false` unless the profile sets `i915_pcon_frl_444: true`, as `deskmeet-b760` does) | Build a patched Intel i915 module for each installed kernel so an HDMI 2.1 PCON keeps RGB 4:4:4 (see `docs/configuration.md`) |
| `workstation_cpu_max_perf_pct` | from hardware profile (empty = no cap unless the profile sets `cpu_max_perf_pct`, as `deskmeet-b760` does with `70`) | Cap `intel_pstate/max_perf_pct` at boot with a oneshot unit that skips cleanly without intel_pstate (see `docs/configuration.md`) |
| `workstation_cpu_thermal_log` | from hardware profile (`false` unless the profile sets `cpu_thermal_log`, as `deskmeet-b760` does) | Run `curiosity-thermal-log.service`: CPU temperatures, throttle events, fans and frequency to the journal every minute (`journalctl -t curiosity-thermal-log`) |
| `workstation_mouse_debounce_ms` | from hardware profile (`0` = off unless the profile sets `mouse_debounce_ms`, as `deskmeet-b760` does with `80`) | Debounce a chattering mouse button through a uinput clone: a release is held for this many ms and dropped with a press of the same button inside the window (`journalctl -t curiosity-mouse-debounce`); optional profile keys `mouse_debounce_buttons` and `mouse_debounce_devices` |
| `workstation_crash_diagnostics` | from hardware profile (empty = off unless the profile sets `crash_diagnostics`, as `deskmeet-b760` does) | Panic and reboot on a hard or soft lockup, keep the panic log in EFI pstore, sync journald often, and optionally arm a hardware watchdog (see `docs/configuration.md`) |
| `workstation_minimal_desktop_display_scale` | from hardware profile (`1` unless the profile sets `display_scale`, as `deskmeet-b760` does with `2.25`) | Render `~/.Xresources` and scale the tint2 panel for a high-DPI display (1 to 4 in steps of 0.25) |
| `workstation_minimal_desktop_display_broadcast_rgb` | from hardware profile (empty unless the profile sets `broadcast_rgb`, as `deskmeet-b760` does with `Full`) | xrandr `Broadcast RGB` value `curiosity-display-setup` applies to its output |
| `workstation_profile_cleanup_enabled` | `false` | Opt into shared-machine profile cleanup |
| `workstation_focuspass_screenlock_enabled` | `false` | Opt into the locally authenticated FocusPass-branded XScreenSaver package (requires a supplied `.deb` URL and SHA-256) |
| `workstation_t460_console_diagnostics_enabled` | `true` | Install the read-only T460 DRM/fbcon status helper when a T460 hardware profile is selected |
| `workstation_t460_fbcon_horizontal_enabled` | `false` | Write an explicit, operator-reviewed fbcon test command line; never changes GRUB automatically |
| `workstation_console_tuning_enabled` | `false` | Opt into full-screen text console, bitmap font, and soft palette tuning ([guide](docs/console-tuning.md)) |
| `workstation_custom_ca_certificates` | `[]` | Controller-local private CA files, kept outside Git |

See [`docs/configuration.md`](docs/configuration.md) for examples and the
full safety model. [`docs/reference.md`](docs/reference.md) is the generated
reference of every variable and tag, with type, default, valid values,
stability and safety impact; the role defaults remain the source it is built
from.

## Development checks

Run the same checks used by CI:

```bash
make validate
```

The checks cover YAML, Ansible syntax, Ansible Lint, policy regression tests,
public-surface checks, the generated variable reference, and collection
building. The catalog's tools are one Rust binary, `catalog-tools`, in
[`tools/`](tools/README.md). See
[`CONTRIBUTING.md`](CONTRIBUTING.md) before opening a change.

## Community and security

- [Contributing guide](CONTRIBUTING.md)
- [Code of conduct](CODE_OF_CONDUCT.md)
- [Security policy](SECURITY.md)
- [Support policy](SUPPORT.md)
- [Change log](CHANGELOG.md)
- [Architecture](docs/architecture.md)
- [Previewing changes (dry run, tags, redacted variable dump)](docs/dry-run-and-preview.md)
- [Console tuning](docs/console-tuning.md)
- [Remote workspaces: plain SSH or a workspace service](docs/workspace-providers.md)
- [PIA VPN split tunnel and managed WiFi](docs/pia-vpn-and-wifi.md)
- [Python research profile](docs/python-research-profile.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Glossary](docs/glossary.md)
- [Project identity and links](docs/project-identity.md)
- [Governance](GOVERNANCE.md)
- [Threat model](docs/threat-model.md)
- [Vulnerability response](docs/vulnerability-response.md)
- [Telemetry and evidence policy](docs/telemetry-and-evidence.md)
- [Researcher quickstarts](docs/quickstarts/README.md)
- [Generic VM and cloud-init examples](docs/quickstarts/cloud-init-libvirt.md)
- [Update rings](docs/update-rings.md)
- [Python research profile](docs/python-research-profile.md)
- [Accessibility and localization](docs/accessibility-and-localization.md)
- [Maintenance summary](docs/maintenance-summary.md)
- [Low-bandwidth and offline maintenance](docs/low-bandwidth-and-offline.md)
- [Documentation site index](docs/index.md) (build it with `make docs-site`)
- [Good-first and help-wanted backlog](docs/community/good-first-issues.md)
- [Review areas and maintainer onboarding](docs/community/maintainer-onboarding.md)
- [Pilot kit](docs/community/pilot-kit.md), [contributor session runbook](docs/community/contributor-session.md), [contributor cohorts](docs/community/contributor-cohorts.md) and [upstream stewardship](docs/community/upstream-stewardship.md)
- [Roadmap](docs/roadmap.md)

Please do not put passwords, tokens, private keys, internal inventories, or
private CA certificates in issues or pull requests.

## License

The automation and documentation are licensed under the
[Apache License 2.0](LICENSE). Optional vendored chat integrations retain their
own notices; see [`THIRD_PARTY.md`](THIRD_PARTY.md).
