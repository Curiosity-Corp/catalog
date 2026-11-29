# Capabilities

The workstation role is one role with eight capabilities. A host takes all of
them by default, as it always has, or only the ones it names in
`workstation_capabilities`. Each capability brings the capabilities it needs,
and the role runs them in dependency order whatever order the host wrote.
Decision record: [0009](decisions/0009-capabilities-in-one-role.md);
issue: catalog#26.

## Selecting capabilities

With a variable, in the host's or group's variables, or in
`/etc/ansible/local-vars.yml` on the machine:

```yaml
workstation_capabilities: [science, security]
```

The run reports what it takes, for example `Capabilities: packages,
security, science (packages added as needed)`. An unknown name stops the run
before any change, with the allowed values (docs/configuration.md#validation).

With a thin capability role, one per capability (`workstation_packages`,
`workstation_system`, `workstation_security`, `workstation_updates`,
`workstation_developer`, `workstation_science`, `workstation_desktop`,
`workstation_hardware`):

```yaml
- hosts: lab_shared
  become: true
  environment:
    TMPDIR: /var/tmp
  roles:
    - role: curiosity.workstation.workstation_updates
```

A thin role runs `developer_workstation` with only its capability; its
selection wins over the host's `workstation_capabilities`, and every other
variable of the role applies as usual. To take several capabilities on the
same hosts, use one `developer_workstation` play with
`workstation_capabilities`: each thin role runs the role's checks and update
control plane again.

Examples: [examples/capability-updates.yml](../examples/capability-updates.yml),
[examples/capability-science.yml](../examples/capability-science.yml) and
[examples/capability-roles.yml](../examples/capability-roles.yml).

## What always runs

Whatever the selection, a run loads the local variables, reports deprecated
variable names, validates the public configuration, runs the pre-flight
checks, resolves the capabilities, keeps every managed user's home owned by
that user, initializes the update control plane, resolves upstream releases
and runs the update transaction (snapshot, health checks, rollback and the
update manifest). Inside the transaction each component belongs to a
capability and runs only with it.

The health checks after an update are opportunistic: a check runs when its
program is installed, so a component a capability skipped is not checked. A
host that drops a capability keeps what that capability installed earlier;
removing it is a separate, explicit change.

## Dependency order

| Capability | Needs |
| --- | --- |
| packages | nothing |
| system | nothing |
| security | packages |
| updates | packages |
| developer | packages, system |
| science | packages |
| desktop | packages, system |
| hardware | packages |

`roles/developer_workstation/vars/main.yml` holds this map
(`_workstation_capability_requires`). Its order is the order the role runs
the capabilities in; each list is complete, so a capability that needs one
that needs another lists both.

## The capabilities

### packages

It sets up the APT repositories and installs the package set of the workstation profile. The other capabilities install their tools on top of it, from those repositories.

Needs: nothing. Thin role: `workstation_packages`.

In `tasks/main.yml`: APT repository setup (desktop); APT repository setup (workspace); APT repository setup (thin client); APT repository setup (byod-kiosk); APT package installation (desktop); APT package installation (workspace); APT package installation (thin client); APT package installation (byod-kiosk); assistive technology packages (opt-in, decision record 0003).

### system

The host itself: systemd lingering and user policy, the time zone, keyboard layout and locale, declared retirements and timers, log rotation, swap and sysctl tuning, /tmp hygiene, the shell and dotfiles bootstrap, and the maintenance and self-healing stack.

Needs: nothing. Thin role: `workstation_system`.

In `tasks/main.yml`: Enable systemd lingering for the configured users; Set the system time zone; keyboard layout enforcement (US unless workstation_keyboard_layout says otherwise); system locale management (opt-in); Enforce declarative user systemd policy; Retire declared system services and remove declared paths; Run declared user timers from pinned git checkouts; log rotation hardening; system tuning (swap, earlyoom, sysctl); Detect an existing chezmoi source for workstation_dev_user; user environment (system-level setup); /tmp hygiene (age-based cleanup and pressure relief); shell RC fallback; chezmoi dotfiles bootstrap; profile cleanup timer.

In the update transaction (`tasks/managed-updates.yml`): catalog-tools diagnostics; free/open-source maintenance stack; self-healing tasks.

### security

Trust and network access: the internal CA, the firewall, Keycloak SSO, the Ziti tunnel and its DNS, the PIA tunnel for routed apps, the free Ubuntu Pro equivalents and the security tools.

Needs: packages. Thin role: `workstation_security`.

In `tasks/main.yml`: internal CA trust; free Ubuntu-Pro equivalents (origins, ssh, MOTD, kernel, display); firewall (UFW); Keycloak SSO (authd + authd-oidc); Ziti edge tunnel + OIDC session hooks; Look for the configured Ziti tunnel unit; Ziti tunnel health check; Ziti split-DNS configuration (dual-stack resolver); the PIA tunnel for routed apps (fail-closed network namespace).

In the update transaction (`tasks/managed-updates.yml`): security tools.

### updates

Keeping the machine current without anything else: daily system package updates, the Fleet agent and the ansible-pull timer.

Needs: packages. Thin role: `workstation_updates`.

In `tasks/main.yml`: the Fleet agent (fleetd); ansible-pull timer.

In the update transaction (`tasks/managed-updates.yml`): daily system package updates.

### developer

Tools for writing and running code. It needs system because the workspace helpers read the dotfiles state that system detects (`_dev_user_chezmoi_source`).

Needs: packages, system. Thin role: `workstation_developer`.

In `tasks/main.yml`: Refresh user-scoped npm packages before upstream release discovery; workspace launcher repairs; the standalone Codex CLI install; Git configuration; remote workspace helpers (opt-in credential helper, login environment, bash_profile); hyper-workspace helpers; the hhtest unprivileged test-bed account; agent CPU policy (bounded agent and IDE CPU).

In the update transaction (`tasks/managed-updates.yml`): Coder CLI installation; cloud CLI installation; Kubernetes tools; language runtimes; DevOps utilities; Python tools; modern CLI tools; testing frameworks; Microsoft 365 CLI; missionctl; VS Code extensions; WeeChat TUI chat client.

### science

The scientific Python environment and data-science tools.

Needs: packages. Thin role: `workstation_science`.

In the update transaction (`tasks/managed-updates.yml`): scientific Python and data-science tools.

### desktop

Everything a person sees: display and session, the minimal desktop, kiosk, desktop apps, fonts, streaming and StreamStack. It needs system for the user session it configures.

Needs: packages, system. Thin role: `workstation_desktop`.

In `tasks/main.yml`: Inspect FocusPass ownership state before optional package cleanup; Inspect FocusPass digest state before optional package cleanup; Remove FocusPass lock package outside its enabled minimal-desktop profiles; Remove stale FocusPass artifact digest when integration is inactive; Remove stale FocusPass ownership marker when integration is inactive; Restore saved workstation state when leaving the kiosk profile; display configuration (GDM, VNC, GNOME); minimal desktop (Openbox, LightDM, Firefox); the Media folder (media server launchers); kiosk session lockdown (Chromium kiosk, no shell, no idle lock); Sunshine remote streaming; hypersystem-desktop (suite web apps, launchers, suite browser profile); Configure the StreamStack call and stream studio; Tune the StreamStack host for low latency; Install the StreamStack auto-framing dependencies; Install the StreamStack DeepFilterNet noise remover library; fonts.

In the update transaction (`tasks/managed-updates.yml`): collaboration tools; Bitwarden desktop app; Slack desktop app; Jellyfin desktop app; Remove the Jellyfin (web) menu entry when Jellyfin is not enabled; fonts; Sunshine remote streaming.

### hardware

Settings for the machine's own devices: console and boot, monitor sleep, drivers and video decode, thermal guard, crash diagnostics, WiFi and input devices.

Needs: packages. Thin role: `workstation_hardware`.

In `tasks/main.yml`: T460 console support; console tuning (full-screen fbcon, bitmap font, soft palette); GRUB autoboot (never wait at the boot menu); monitor sleep (console blank kernel argument); console video (kernel video= argument for a native-mode console); hardware-specific drivers; browser hardware video decode (Intel VA-API driver, Chrome wrapper); the CPU thermal guard; crash diagnostics (lockup panics, pstore, hardware watchdog); Manage the WiFi profile with netplan; the pointer speed for named mice; Configure the Logitech G604 button profile; the mouse button debounce; Install the Samsung TV remote-control CLI; the patched i915 module for an HDMI 2.1 PCON.

In the update transaction (`tasks/managed-updates.yml`): hardware-specific drivers and userspace tools; Litra CLI.

## Adding a task

Every top-level task in `tasks/main.yml` after "Resolve the selected
capabilities", and every component in `tasks/managed-updates.yml`, names its
capability first in its `when`:

```yaml
  when:
    - "'desktop' in _workstation_capabilities_active"
    - workstation_profile == 'desktop'
```

A task that must run whatever the selection is added to `ALWAYS` in
`tests/test_capabilities.py`, with the reason in the comment above it. A task
that reads a fact another capability sets needs that capability: add it to
the map, complete, and say why in its section here.

## Measurements

Static size, counted from the task files on 2026-11-28 (every task entry,
reached through includes, including blocks and nested includes; the
capabilities share a few files, so the rows add up to more than the role):

| Part | Top-level tasks and includes | Task entries |
| --- | --- | --- |
| whole role, every run before catalog#26 | 87 in main.yml, 27 components | 2077 |
| always runs | 13 | 158 |
| packages | 9 | 137 |
| system | 18 | 262 |
| security | 10 | 234 |
| updates | 3 | 57 |
| developer | 20 | 407 |
| science | 1 | 13 |
| desktop | 24 | 603 |
| hardware | 17 | 235 |

A host that takes only `updates` runs the always part plus packages and
updates: about 352 task entries instead of 2077.

Converge time and failure isolation, from the Debian 13 VM run
(`debian13-vm-run`, the laptop quickstart under TCG emulation, which is
several times slower than a real laptop):

- Before: job 3219386 (2026-11-28, every capability, the quickstart's tags):
  the first apply took 5,563 s and the second 1,994 s. Both stopped at the
  same task, the Claude Code native installer (developer capability), which
  dies with SIGILL on the emulated CPU, so nothing after it converged.

The VM job takes `VM_CAPABILITIES` (for example `science`) to run the same
guide with a selection; the run with only `science` is recorded on
catalog#26.
