# Configuration guide

The role defaults are deliberately useful for a generic Linux workstation and
conservative for optional integrations. Put site-specific values in inventory,
`group_vars`, `host_vars`, Ansible Vault, or a secret manager. The tracked
`playbooks/host_vars/localhost.yml` is a documentation-safe example, not a
machine inventory.

[`reference.md`](reference.md) lists every variable and tag with its type,
default, valid values, stability (supported, experimental, internal or
private hook) and safety impact. It is generated from the role defaults and
tasks, and CI fails when it is out of date.

## Variable names

Public variables are moving to collection-scoped names, `workstation_` followed
by the current name, one family at a time
([variable-names.md](variable-names.md), decision 0008). Both names work while a
family moves: the new name wins where it is set, an old name still set prints a
`DEPRECATED:` warning, and old names are removed only at a major release
(`1.0.0` at the earliest). The first family moved is log rotation:
`workstation_logrotate_maxsize`, `workstation_logrotate_rotate_count`,
`workstation_logrotate_ziti_maxsize`, `workstation_rsyslog_ratelimit_interval`
and `workstation_rsyslog_ratelimit_burst`.

## Capabilities

A host takes every part of the role by default. `workstation_capabilities`
selects only some of them: packages, system, security, updates, developer,
science, desktop and hardware. Each capability brings those it needs, and the
role runs them in dependency order. A thin role per capability
(`workstation_updates`, `workstation_science`, ...) selects one from a
playbook. What each capability holds, what always runs and how to add a task:
[capabilities.md](capabilities.md), decision 0009.

## Validation

Every run of the `developer_workstation` role checks the public configuration
before it installs a package, writes a file or touches a service. The check
(`roles/developer_workstation/tasks/validate-config.yml`, tag `validate`) runs
right after the local variables load. It runs under any `--tags`, including
`--skip-tags preflight`, and needs neither root nor facts. It reads variables
and changes nothing. An invalid configuration stops the run there, and the host
is left as it was.

It checks three layers:

1. **Types and allowed values.** Each role's `meta/argument_specs.yml` gives the
   type of every public variable (`str`, `bool`, `int`, `list`, `dict`, `raw`)
   and the allowed values of the enums (`workstation_profile`,
   `workstation_update_ring`, `workstation_catalog_integrity_mode`, `workstation_display_manager_mode`,
   `workstation_minimal_desktop_greeter`, `workstation_minimal_desktop_tint2_layout`). Ansible checks
   the spec automatically before the role starts, and `validate_argument_spec`
   checks it again once `local-vars.yml` has loaded. `workstation_storage` has
   its own spec, which Ansible checks automatically. Variables whose default is
   derived from the hardware profile are typed too, so an override is checked;
   the three whose defaults need host facts are not.
2. **Shapes the type check lets through.** A list must really be a list (Ansible
   would quietly split `"a,b"`), and a mapping must be a mapping. A `*_url` must
   be empty or `https://` with no login part before an `@`. `workstation_jellyfin_web_url`
   and `workstation_kiosk_target_url` may also use `http://`. A `*_sha256` must be 64 hex
   digits and a `*_fingerprint` 16 or 40. A path-like name (`*_path`, `*_dir`,
   `*_home`, `*_bin`, `*_file`, `*_venv` and so on) must be empty or an absolute
   path.
3. **Rules between variables:**
   - `workstation_hardware_profile` must name a profile in `workstation_hardware_profiles`.
   - The update ring needs an age and a delay policy, and its numbers must be
     whole numbers.
   - `workstation_catalog_integrity_mode: enforce` needs a 40-digit fingerprint.
   - An enabled integration needs the values it uses: `workstation_coder_cli_enabled` needs
     `workstation_coder_deployment_url`; the byod-kiosk profile needs `workstation_kiosk_target_url`;
     missionctl needs its URL and checksum on thin-client; focuspass and
     catalog-tools need their URL and checksum; Keycloak SSO needs its host,
     realm and client ID; WeeChat Teams needs its client ID; Jellyfin needs its
     web URL; fleetd needs its registry ID and package URL; Wi-Fi needs a PSK of
     at least 8 characters; the workspace credential helper needs its Git host,
     external-auth provider, client command and user name, each in a form that
     is safe in a shell script and `/etc/gitconfig`
     ([remote workspaces](workspace-providers.md)).
   - `workstation_pia_tunnel_apps` cannot be combined with a hardware profile that already
     routes everything through PIA.
   - The [agent CPU policy](agent-cpu-policy.md) values must be usable:
     `workstation_agent_cpu_policy_quota` is `auto` or a percentage such as `800%`, the
     share is 1 to 100 percent, the weight 1 to 10000, and each
     `workstation_agent_cpu_policy_wrapped_commands` entry and `workstation_agent_cpu_policy_slice` is
     a name that is safe as a shell function and a systemd unit.
   - `workstation_accessibility_packages` must be empty on the workspace profile, which has
     no desktop session; its names come from a fixed list (layer 1).
   - `workstation_user_dotfiles_apply: review` with a `workstation_user_dotfiles_repo` needs
     `workstation_user_dotfiles_review_argv`, the repo's own review gate as an argv list
     starting with an absolute path ([user dotfiles](#user-dotfiles)).
   - The [memory resilience](memory-resilience.md) values must be usable:
     each earlyoom level is 1 to 100 or a `TERM,KILL` pair with KILL not above
     TERM, the report interval a whole number, and the prefer/avoid regexes
     carry no quote, backslash or line break; with `workstation_browser_memory_cap_enabled`,
     the slice is a `.slice` unit name and each browser has a unique lowercase
     `name`, an absolute `command`, a `.desktop` `desktop_id` and systemd sizes
     with `memory_high` not above `memory_max`.
   - [hypersystem-desktop](hypersystem-desktop.md), when enabled, needs exactly
     one source of apps (`workstation_hypersystem_desktop_catalog_src`, an https URL
     without a login or an absolute path, or `workstation_hypersystem_desktop_apps`), the
     desktop or thin-client profile, at least one of `beta` and `ga` in
     `workstation_hypersystem_desktop_statuses`, a browser that is `auto` or a key of
     `workstation_hypersystem_desktop_browser_targets`, and, with the hyperharness hook, its
     argv and an absolute `creates` path. Whether it is on or off, the Ziti
     identity and service names must be file-safe names, the tunnel command a
     command name or absolute path, the DNS range an IPv4 CIDR, and an
     enrollment token needs an identity name (checked without printing it).

   Each rule uses the same profile condition as the task it protects, so a
   setting a profile ignores is never required.

Every problem the check finds is reported in one failed task:

```text
The public configuration is invalid and nothing on this host was changed.
Fix these setting(s), then run the role again (docs/configuration.md#validation):
- workstation_coder_deployment_url must be empty or an https:// URL without login details before an @, such as https://host.example.org/path; got "http://***@coder.example.org".
- workstation_hardware_profile must name an entry of workstation_hardware_profiles, one of generic, arm-thin-client, x86-byod-laptop, z590, deskmeet-b760, t460 (use generic when no hardware-specific profile applies); got "z591".
```

A wrong type or enum value stops the run one step earlier, with Ansible's own
messages, for example:

```text
Validation of arguments failed:
value of workstation_profile must be one of: desktop, workspace, thin-client, byod-kiosk, got: lab
argument 'workstation_swap_size_gb' is of type str and we were unable to convert to int: "'lots'" cannot be converted to an int
```

Secrets are never printed. A variable marked `no_log` in the spec (tokens, the
Wi-Fi PSK, enroll secrets, key files, webhook URLs) appears as `$REDACTED$` in
Ansible's messages and as `(hidden: no_log value)` in the role's own. A login
part in a URL appears as `***@`. The rules that read a secret run in their own
`no_log` task, and their messages name the variable without its value.

A retired variable (such as `claude_native_installer_url`, retired by
catalog#171) is not in the spec: a host that still sets one gets only the
role's warning that it is ignored, never a validation error.

The later checks inside each feature's tasks stay as a second line of
defence. A configuration that used to fail half-way through a run now fails at
the start, before anything changes.

When you add a public variable, give it a line in the role's
`meta/argument_specs.yml`: a type, `choices` for an enum, and `no_log: true` for
a secret. Name a URL, checksum or path so that its suffix matches the shape
check. A requirement between variables becomes an entry in `_config_rules`
(`_config_hidden_rules` when it reads a secret). Tests: add a valid and an
invalid case under `tests/config_validation/` (see its README). The
`config-validation` CI job runs them with `scripts/config_validation_check.sh`.
`tests/test_argument_specs.py` fails when a public variable of
[`reference.md`](reference.md) has no spec entry, or when a secret is not marked
`no_log`.

## Minimal local variables

```yaml
---
workstation_dev_user: researcher
workstation_dev_user_home: /home/researcher
workstation_profile: desktop
workstation_hardware_profile: generic

# Optional: permanently mask obsolete user-scoped systemd units. Keep this in
# protected host/group inventory when the names identify private applications.
workstation_user_systemd_masked_units:
  - obsolete-helper.service
  - obsolete-helper.timer
```

For a VM or an existing user, pass the actual account and home directory. The
role asserts that the account exists and that its home is a directory before it
changes anything else.

## Time zone

`workstation_timezone` sets the system clock's IANA zone (empty, the default,
leaves it alone). The properties run on Eastern time:

```yaml
workstation_timezone: America/New_York   # EST/EDT, switches with daylight saving
```

An unknown zone fails the run before the clock changes. Apply it alone with
`--tags timezone`.

## Hardware profile opt-ins

A hardware profile in `workstation_hardware_profiles` may set `litra_cli: true` to install
the upstream `litra` CLI (`timrogers/litra-rs`) to `/usr/local/bin/litra` so a
Logitech Litra lightbar is controllable from software. The derived
`workstation_litra_cli_enabled` variable follows the selected profile (`deskmeet-b760`
opts in; every other profile is `false`) and can be overridden per host. The
release asset is verified against its GitHub SHA-256 digest, the binary is part
of the update rollback inventory, and the `litra --version` healthcheck only
warns on hosts where the flag is off. The profile's udev rule must still grant
the user hidraw access to the lightbar.

A profile may set `logitech_g604: true` (derived `workstation_logitech_g604_enabled`;
`deskmeet-b760` opts in) to install a Logitech G604 mouse button profile. The
role installs `xbindkeys` and `xdotool`, renders
`/etc/curiosity/g604-xbindkeys.rc` and installs `/usr/local/bin/curiosity-g604`,
which the Openbox autostart starts. The launcher detects the mouse by its X
input name at run time and binds the buttons only while a G604 is attached, so
an unplugged or re-paired mouse is picked up again without a re-login. The
defaults are wheel tilt left (X button 6) = copy (`Ctrl+Insert`), tilt right
(button 7) = paste (`Shift+Insert`, which also works in terminals) and the
top thumb button 3 = `litra toggle` for the lightbar (it needs `litra_cli`). The
thumb buttons 1-3 on the top of the side are not mouse buttons: they are key
presses (keycodes 10, 11, 12) from the G604's own keyboard device. The launcher
floats that device so the buttons stop typing digits, and runs the lightbar
command on `workstation_logitech_g604_lightbar_keycode` (12). Change
`workstation_logitech_g604_copy_button`, `workstation_logitech_g604_paste_button`,
`workstation_logitech_g604_lightbar_keycode` or `workstation_logitech_g604_lightbar_command` to remap;
`xinput test <id>` on the G604 keyboard device shows a button's keycode.

The launcher autostarts in any Openbox (X11) session via `/etc/xdg/autostart/curiosity-g604.desktop`; on GNOME/Wayland it does nothing, so set `workstation_logitech_g604_onboard_buttons: false` there to keep the thumb buttons from typing digits (the `workstation_logitech_g604_dpi` pointer speed still applies).

Solaar also stores a DPI per device and re-applies it whenever it starts or the
mouse reconnects, which overrode the onboard `workstation_logitech_g604_dpi` (a saved 1600
replaced 3200). The role installs `/usr/local/bin/curiosity-solaar-g604-dpi` and,
for each `workstation_dev_users` account, `~/.config/autostart/solaar.desktop` (it takes the
place of the packaged `/etc/xdg/autostart/solaar.desktop`). At login, `curiosity-solaar-g604-dpi --launch` marks
Solaar's `dpi` setting for the G604 as `ignore` (and records `workstation_logitech_g604_dpi`
there) and then starts `solaar --window=hide` (even if the config cannot be read), so the onboard profile is the only
source of the pointer speed. It changes nothing while Solaar has no G604 entry
yet, and only edits the file while Solaar is not running.

The lower right thumb button (keycode 13) toggles the microphone (`workstation_logitech_g604_mic_keycode`) and the button that sends KEY_5 (keycode 14) toggles the focused window between its place and the middle zone (`workstation_logitech_g604_zone_keycode`, `openbox-zone toggle`).
Rollback: remove the `curiosity-g604` line from `~/.config/openbox/autostart`
and `pkill -f curiosity-g604; pkill xbindkeys`.

The two buttons on top by the left click are DPI down/up inside the mouse and
send nothing to the computer, so the role reassigns them in the onboard profile
with `ratbagctl` (package `ratbagd`) to F13/F14. `curiosity-g604` turns those
keys into `curiosity-desktop prev` / `curiosity-desktop next`, which rotate
through the Openbox desktops (1 to 4, wrapping around). They never switch
virtual terminals. Thumb button 1 is browser forward (`Alt+Right`) and the lower thumb button
the onboard profile sets to `KEY_6` is back (`Alt+Left`). To give the top buttons back their DPI function:
`ratbagctl <device> profile 0 button 9 action set resolution-down` and
`... button 10 action set resolution-up`.

A profile may also set `double_click_ms` (default `500`), which feeds
`workstation_minimal_desktop_double_click_ms` for Openbox's `doubleClickTime` and GTK's
`gtk-double-click-time`. A lower value needs a quicker, more deliberate
double-click (`deskmeet-b760` uses `200`, because its G604 switch chatters; a
shorter interval does not filter chatter, so replacing the switch is the real
fix).

A profile may also set `display_scale` (a number from `1` to `4` in steps of
`0.25`, such as `1.5`, `2` or `2.25`; default `1`) and
`broadcast_rgb` (`Full`, `Limited 16:235` or `Automatic`, default unset), which
feed `workstation_minimal_desktop_display_scale` and `workstation_minimal_desktop_display_broadcast_rgb`.
At a scale above 1 the role renders each managed user's `~/.Xresources`
(`Xft.dpi` of 96 times the scale, `Xcursor.size` of 24 times the scale, plus
the font rendering keys; the 0.25 steps keep both whole numbers), the Openbox
autostart merges it with `xrdb`, and the tint2 panel height and launcher icon
size are multiplied by the scale and rounded to whole pixels (for example the
`top` layout becomes a 72px bar with 50px icons at 2x and an 81px bar with
56px icons at 2.25x). Whole-number scales render the same files as before
fractional scales were allowed. Any other value fails the run. At 1 an
existing hand-made `~/.Xresources` and tint2 config are not touched.
`broadcast_rgb` is written to `/etc/curiosity/display-broadcast-rgb` and
applied by `curiosity-display-setup` to its chosen output through
`xrandr --set "Broadcast RGB"`, only when that output has the property (Intel
i915). i915 chooses limited range for HDMI/CEA modes by default, which washes
out a PC desktop on a TV; `Full` fixes that. `deskmeet-b760` sets
`display_scale: 2.25` (`Xft.dpi: 216`, `Xcursor.size: 54`) and
`broadcast_rgb: Full`.

A profile may set `compositor_enabled: false` (derived
`workstation_minimal_desktop_compositor_enabled`, default `true`, so every other machine
keeps picom). The role then leaves the marker
`~/.config/picom/compositor-disabled` for each managed user, the Openbox
autostart checks it before the `picom --config ...` line, and the session runs
uncomposited with no picom process; with the flag back on the marker is removed.
The role stops nothing in a live session, so a picom that is already running
ends at the next login (or stop it by hand). `deskmeet-b760` sets it to
`false`: picom composites the full 7680x4320 frame with vsync and
fading/opacity, which made the pointer and dense-text areas laggy on the Arc
A380 (stopping picom fixed it).

A profile may also set `pointer_accel_speed` (a number from `-1` to `1`, default
unset; derived `workstation_logitech_g604_accel_speed`). It is written to
`/etc/curiosity/g604.env` and `curiosity-g604` applies it to the Logitech G604
with `xinput set-prop "Logitech G604" "libinput Accel Speed" <value>` once each
time the mouse appears on the X display (a replugged mouse gets it again),
so it needs `logitech_g604`. Unset leaves the pointer speed alone.
`deskmeet-b760` sets `0.6`, which suits the 8K desktop at 2.25x.

`pointer_accel_products` (a list of Xorg product names as `xinput list` shows
them, default empty) gives further mice the same `pointer_accel_speed`: one
libinput `InputClass` per name in
`/etc/X11/xorg.conf.d/40-curiosity-pointer-accel.conf`, read when X starts.
An empty list or no speed removes the file. `deskmeet-b760` lists the
Kensington Pro Fit Ergo (`MG Pro Fit Ergo Keyboard & Mouse`), so a desk of that
profile moves the same with either mouse.

`monitor_off_minutes` (whole minutes, `0` to `1440`, default `0` = off;
derived `workstation_monitor_sleep_minutes`) turns the screens off after that idle time:
XScreenSaver gets `dpmsStandby`, `dpmsSuspend` and `dpmsOff` at that value, and
a GRUB drop-in (`/etc/default/grub.d/93-curiosity-console-blank.cfg`) appends
`consoleblank=<seconds>` so an idle text console blanks too (next boot). `0`
removes the drop-in and leaves XScreenSaver's DPMS alone. `deskmeet-b760` sets
`60`, the same as its lock.

### Samsung TV remote control

A profile that sets `samsung_tv_cli: true` (`deskmeet-b760`; derived variable
`workstation_samsung_tv_cli_enabled`) installs `python3-websocket` and
`/usr/local/bin/curiosity-tv`, which controls the Samsung QN55QN700B (Tizen) TV
(MAC `70:09:71:93:5A:20`; found by MAC through the shared `/usr/local/lib/curiosity/curiosity_tv_locate.py`, also used by the display guard, because DHCP moved it from `.250` to `.5`) without the physical remote. It uses
the REST API (`:8001/api/v2/`), the WebSocket remote (`wss://:8002`), UPnP
RenderingControl (`:9197`) and Wake-on-LAN. `--host`/`--mac` (or
`CURIOSITY_TV_HOST`/`CURIOSITY_TV_MAC`) override the address. The WebSocket
client name is `Curiosity DeskMeet`, the name the TV already trusts.

```
curiosity-tv status                      # power, model, resolution (no token)
curiosity-tv on                          # Wake-on-LAN, wait up to --wait 30 s for PowerState on
curiosity-tv off                         # KEY_POWER, only if the TV is on
curiosity-tv key KEY_VOLUP sleep:1 KEY_VOLDOWN --repeat 2
curiosity-tv volume up 3 | down | mute   # keys; `volume get|set 20` uses UPnP
curiosity-tv channel up|down|7           # also: home, back
curiosity-tv input hdmi1..hdmi4          # changes what the TV shows; `input source` opens the list
curiosity-tv apps                        # installed apps (appId and name)
curiosity-tv launch youtube              # alias, app name or appId
curiosity-tv browse https://example.org  # TV browser at a URL
curiosity-tv text "hello"                # while an on-screen keyboard is open
curiosity-tv cursor move 40 0 | click    # pointer
curiosity-tv pair                        # new pairing; press Allow on the TV
```

`launch` posts to `/api/v2/applications/<id>` and falls back to the WebSocket
`ed.apps.launch` event. Built-in aliases: youtube, netflix, browser (internet),
plex, prime (primevideo, amazon), disney, hulu, spotify, appletv, youtubetv;
`curiosity-tv apps` shows the ids this TV really has. `input hdmiN` launches the
TV's source app `org.tizen.hdmiN` over the WebSocket, which is best effort and
untested on this firmware; `input source` (KEY_HDMI) is the reliable way to open
the source list. `volume get|set` needs the TV's UPnP service on port 9197, which
is only reachable while the TV is awake.

Everything over the WebSocket needs the pairing token. It is read from
`$CURIOSITY_TV_TOKEN`, else the cache `$XDG_STATE_HOME/curiosity-tv/token`
(mode 0600, default `~/.local/state`), else Azure Key Vault through `az keyvault secret show` (the value is then
cached). Set `workstation_samsung_tv_key_vault` (default empty, so no private name is in
this repository; `workstation_samsung_tv_key_vault_secret` defaults to
`deskmeet-samsung-tv-ws-token`) and the role renders the names, not the value,
into `/etc/curiosity/samsung-tv.env`; `CURIOSITY_TV_KEY_VAULT` and
`CURIOSITY_TV_KEY_VAULT_SECRET` override them per user. The token is never printed, logged or passed on a command
line; it only appears in the TLS URL inside the process. If the TV issues a new
token on connect, only the cache is updated and the tool says so on stderr:
write the new value to the Key Vault secret (`az keyvault secret set`) so other machines
stay in sync. Exit status is 0 on success, 1 on failure, 2 for a usage error and
3 when there is no usable token or the TV refuses it. When the TV is in standby
its ports are closed, so run `curiosity-tv on` first.

### Patched i915 for an HDMI 2.1 PCON

A profile that sets `i915_pcon_frl_444: true` (`deskmeet-b760`; derived variable
`workstation_i915_pcon_frl_444_enabled`) keeps RGB 4:4:4 on a DisplayPort to HDMI 2.1 PCON
cable at 8 bpc. At 8K30 stock i915 fits the mode into HBR3 without DSC by
dropping to 6 bpc RGB with dithering. The role installs
`/usr/local/share/i915-pcon-frl-444/i915-pcon-frl-444.patch` (only
`drivers/gpu/drm/i915/display/intel_dp.c`) and
`/usr/local/sbin/i915-pcon-frl-444-build <kver>`. The build script fetches the
Ubuntu kernel source that matches the installed `linux-modules-<kver>` with
`apt-get source` against a private `deb-src` list derived from the host's Ubuntu
archive entries (no system apt change, no extra repository), applies the patch
(dry run first), builds only i915 against `/lib/modules/<kver>/build`, requires
the same vermagic and the same imported modversion CRCs as the stock module,
strips it and installs it to `/lib/modules/<kver>/updates/i915.ko` (depmod
searches `updates/` first) with a marker holding the patch SHA-256. Any failure
exits non-zero, logs at error level to the journal (tag `i915-pcon-frl-444`),
writes `/var/lib/i915-pcon-frl-444/<kver>.failed` and leaves the stock module in
place. `/etc/kernel/postinst.d/zz-i915-pcon-frl-444` starts the build for every
newly installed kernel as a transient systemd unit and always exits 0 so it
cannot fail a kernel upgrade; `/etc/kernel/postrm.d/zz-i915-pcon-frl-444` removes
the module with its kernel. The role builds for the running kernel when the
marker is missing or the patch changed, and reports a failed build without
failing the pull. It never reloads i915: reboot to use a new module, or run
`/usr/local/sbin/i915-reload` from a console (it ends every graphical
session). `i915-pcon-frl-444-build --check <kver>` reports whether a build is
needed, and `--destdir DIR` builds and verifies without touching `/lib/modules`.

Since 2026-10-27 `deskmeet-b760` drives its TV primarily from the A380's DP-4
over a different DP-to-HDMI 2.1 cable at 7680x4320@60 with DSC (10 bpp
compressed, RGB 4:4:4, 12 bpc uncompressed, no dithering, Broadcast RGB Full).
[Decision 0012](decisions/0012-dm45s2-8k-low-refresh.md) (catalog#222) moves
it to 7680x4320@30 CVT-RB1, RGB 8 bpc with no DSC, through the `display_guard`
`modeline` key. The carried patch does not act on DP-4, because that PCON reports
no FRL caps. The PCON settings below were tuned for the StarTech/VL605 cable on DP-3, which
stays connected as the 8K30 fallback; they are unchanged.

The patched module's parameter `i915.pcon_frl_444` turns the 4:4:4 path on or
off without a rebuild. Until 2026-11-03 `deskmeet-b760` set it to `0` (and
`pcon_max_frl_gbps=32`) through a `curiosity-i915-pcon-frl-444` modprobe option.
That option is retired: the 7.0.0-42 i915 rejects both parameters as unknown at
every boot, so the profile no longer writes it and the role removes
`/etc/modprobe.d/curiosity-i915-pcon-frl-444.conf` from every host
(`workstation_retired_modprobe_options`, `state: absent`). Background: on its Samsung 8K TV,
8K30 RGB 4:4:4 runs FRL at 40G (the TV's maximum) and the TV lost the signal
about once a minute while the PCON still reported the HDMI link up with no FRL
errors. With the parameter at `0`, i915 sends 8K30 the stock way (HBR3, no DSC)
at the same resolution. On a kernel that runs the patched module, to test 4:4:4 live, write `1` to
`/sys/module/i915/parameters/pcon_frl_444` and force a modeset (for example
`xrandr --output DP-3 --mode 7680x4320 --rate 25`, then `--rate 30`); write `0`
and modeset again to go back.

The module parameter `i915.pcon_max_frl_gbps` (int, default `0` = no cap)
caps the HDMI FRL rate the PCON is asked to train at, below the lower of the
PCON's and the sink's (EDID) maximum. It only changes FRL link training in
`intel_dp_pcon_start_frl_training()`, not mode validation, and is independent of
`pcon_frl_444`. FRL only has the rates 9, 18, 24, 32, 40 and 48 Gbps, so any other
value is rounded down to the next of these (`35` trains at 32G; `1` to `8` train
at 9G); `dmesg` with `drm.debug=0x4` (KMS) logs the cap and the rate used.
`deskmeet-b760` used to set `pcon_max_frl_gbps=32` in the same (now retired)
modprobe option: both paths trained its
VL605 PCON at FRL 40G (the TV's EDID maximum) and the TV still blanked about every
20 minutes on the stock path. 8K30 over HDMI is 8 bpc RGB (~28.5 Gbps including
blanking, ~23.9 Gbps active), which fits FRL 32G (8G x 4 lanes) with more per-lane
margin. Caveat: on the running link the VL605 does not honour a lower rate. It
reports the requested rate in DPCD `0x3036` (`0x91`) within milliseconds, but
the TV's SCDC `0x31` (read through the PCON's DDC, I2C address `0x54`) stays at
FRL_Rate 5 (40G): the PCON trains the HDMI link on its own at the sink's EDID
maximum. Whether it honours the cap during the boot-time training is untested;
check SCDC `0x31` after a reboot (`0x34` means 32G). The SCDC character error
counters (`0x50`-`0x58`) are the reliable view of link health, the PCON's DPCD
FRL error counters stay at zero. The parameter arrived with a new patch, so the next pull rebuilds the
module (the marker's patch SHA-256 changes) and a reboot is needed before
`/sys/module/i915/parameters/pcon_max_frl_gbps` exists. After that it can be
written at runtime (root, mode `0600`) and applies at the next FRL training,
i.e. the next modeset or hotplug.

### CPU thermal guard (intel_pstate cap)

`workstation_cpu_max_perf_pct` (derived from the hardware profile's
optional `cpu_max_perf_pct`; empty, meaning off, everywhere except
`deskmeet-b760`, which sets `70`) caps `intel_pstate/max_perf_pct` at boot.
deskmeet1 (ASRock B760-ITX DeskMeet, i7-14700) ran 83-92 C at modest load and
had growing memory corruption and freezes; its BIOS locks RAPL (MSR 0x610 bit 63
set, powercap `constraint_*_power_limit_uw` writes return `ENODATA`), so the
performance-state cap is the only OS-side lever. To tune one host, set
`workstation_cpu_max_perf_pct: 60` in `/etc/ansible/local-vars.yml`
(a whole number from 1 to 100); an empty string turns the cap off.

When set, the role installs `/usr/local/sbin/curiosity-cpu-max-perf` and
`curiosity-cpu-max-perf.service` (oneshot, `RemainAfterExit`, enabled at boot,
started at once when its definition changes). The unit has
`ConditionPathExists=/sys/devices/system/cpu/intel_pstate/max_perf_pct`, and the
helper also exits 0 with a log line when the knob is missing, so a host without
intel_pstate skips cleanly. A bad percentage or a failed write exits non-zero.
Stopping the unit restores 100; emptying the setting stops and removes it.
Check with `cat /sys/devices/system/cpu/intel_pstate/max_perf_pct`.

`deskmeet-b760` also lists `nct6775` in its profile `kernel_modules`, so the
Nuvoton hwmon driver (fan and temperature sensors) is loaded now and at boot
through `/etc/modules-load.d/curiosity-hardware.conf`.

`workstation_cpu_thermal_log` (hardware-profile flag `cpu_thermal_log`,
off by default, on for `deskmeet-b760`) runs `curiosity-thermal-log.service`
(`/usr/local/sbin/curiosity-thermal-log`, a sandboxed `DynamicUser` service). It
samples the coretemp sensors every 2 s and writes one journal line a minute:
package peak and mean, the hottest core, the cores that reached 90 C, how often
each core and the package throttled in that minute, fan speeds (nct6775), the
highest current frequency and `max_perf_pct`. A throttle-counter increase is
logged at once at warning priority. Read it with
`journalctl -t curiosity-thermal-log`; after a freeze-reboot use
`journalctl -b -1 -t curiosity-thermal-log`, which crash diagnostics keep within
15 s of the freeze. Turning the flag off stops and removes the service.

### Hardware video decode in Google Chrome

Chrome decodes video on an Intel GPU only when three things line up
(catalog#144; deskmeet1 played YouTube choppily at 8K with GPU compositing,
rasterization and decode all `disabled_software` on an ANGLE llvmpipe renderer):

1. X offers DRI3. Chrome's GBM/VA-API path and Mesa's Vulkan presentation need
   it, and the modesetting driver provides it only through glamor, so the
   hardware profile's `xorg_accel_method` must not be `none` (`deskmeet-b760`
   sets `glamor`; it is read at the next X start).
2. The VA-API driver exposes the codec. `workstation_intel_media_non_free`
   (hardware-profile flag `intel_media_non_free`, off by default, on for
   `deskmeet-b760`) installs `intel-media-va-driver-non-free` (multiverse) when an
   Intel GPU is present; apt replaces the conflicting free
   `intel-media-va-driver`. It is the build that lists AV1 decode on an Arc A380.
   A profile that sets it must not list `intel-media-va-driver` in `packages`,
   and StreamStack's media task follows the same flag.
3. Chrome starts with the VA-API decode feature. `workstation_browser_hw_video_decode`
   (hardware-profile flag `browser_hw_video_decode`, off by default, on for
   `deskmeet-b760`) writes `/usr/local/bin/google-chrome` and
   `/usr/local/bin/google-chrome-stable` (they run Chrome with
   `--enable-features=` the list in `workstation_browser_hw_decode_features`,
   default `AcceleratedVideoDecodeLinuxGL`) and a
   `/usr/local/share/applications/google-chrome.desktop` copy of the packaged
   entry that points at the wrapper, when Chrome and an Intel GPU are present.
   Chrome upgrades leave them alone. Turning the flag off removes only files that
   carry the role's marker line.

Chrome keeps the flags it was started with: quit every Chrome window (and any
background Chrome apps) of the profile, then start it again. Check with
`chrome://gpu` (Video Decode: Hardware accelerated) and `chrome://media-internals`
(decoder `VaapiVideoDecoder`).

### Mouse button debounce (chattering switch)

`workstation_mouse_debounce_ms` (hardware-profile key
`mouse_debounce_ms`; `0`, meaning off, everywhere except `deskmeet-b760`, which
uses `80`) fixes a worn mouse switch that sends one click as two (catalog#143).
A 2 h recording of deskmeet1's Logitech G604 showed 67 of 372 left presses
arriving 3-150 ms after the previous release (median 22 ms). Application-level
double-click intervals cannot fix that, so the filter works on the input device:

- `/usr/local/sbin/curiosity-mouse-debounce` (python3-evdev, installed by the
  role) grabs the mouse's evdev node and re-emits every event through a uinput
  clone named `<device name> (debounced)` (same bus, vendor, product and version,
  so libinput and X treat it as the same model).
- Each release of a debounced button is held back for the window. A press of the
  same button inside the window drops the held release and that press: the
  button just stays down, so a drag that glitches stays held and a phantom double
  click vanishes. Presses are never delayed; motion, wheel, other buttons and MSC
  pass through unchanged. Gaps are measured on kernel event timestamps, so a busy
  CPU cannot turn a real double click into a bounce.
- `90-curiosity-mouse-debounce.rules` starts `curiosity-mouse-debounce@<eventN>.service`
  (hardened, `BindsTo` the node's device unit) for every matching mouse, so
  hot-plug and replug need no action; the service exits 0 when the mouse goes away.
  If the service stops, the kernel releases the grab and the real mouse is live again.
- `curiosity-g604` works on the clone while it exists (pointer speed, thumb-button
  keyboard) and on the real device otherwise.

Tuning: set `mouse_debounce_ms` in the hardware profile (1-1000) and pull; running
instances restart with the new window. Pick a window above the chatter's longest
release-to-press gap and below your fastest deliberate double click. Optional
profile keys `mouse_debounce_buttons` (default `[BTN_LEFT]`; evdev names or
numbers) and `mouse_debounce_devices` (default `[{name: "Logitech G604", vendor:
"046d"}]`; the exact input `name` from `/proc/bus/input/devices` and an optional
four digit hex vendor) cover other buttons and mice. Verify with
`journalctl -t curiosity-mouse-debounce` (one debug line per suppressed bounce, one
info summary per minute while bounces occur) and `systemctl list-units
'curiosity-mouse-debounce@*'`. Setting `mouse_debounce_ms` to `0` stops the
instances and removes the rule, unit, script and module list.

### PIA tunnel for chosen apps

Hardware-profile key `pia_tunnel_apps` (derived `workstation_pia_tunnel_apps`; empty, meaning
off, everywhere except `deskmeet-b760`, which lists `brave-browser` and
`qbittorrent`) runs the
listed apps inside a fail-closed network namespace whose only way out is a PIA
WireGuard tunnel (catalog#145). The other settings are `workstation_pia_tunnel_region`,
`workstation_pia_tunnel_login_file`, `workstation_pia_tunnel_netns`, `workstation_pia_tunnel_interface`,
`workstation_pia_tunnel_mtu`, `workstation_pia_tunnel_keepalive`, `workstation_pia_tunnel_max_handshake_age`,
`workstation_pia_tunnel_session_max_hours`, `workstation_pia_tunnel_watchdog_interval`,
`workstation_pia_tunnel_port_forward` (on when a routed app takes PIA's forwarded port, which
limits the tunnel to port-forwarding regions), `workstation_pia_tunnel_bind_interval` and
`workstation_pia_tunnel_users`. Adding an app is a one-line profile change plus an entry in
`workstation_pia_tunnel_app_definitions`. It cannot be combined with `pia_vpn`. See
`docs/pia-tunnel.md` for the design, the login provisioning and how to add an app.

### Crash diagnostics (lockup panics, pstore, hardware watchdog)

`workstation_crash_diagnostics` (derived from the hardware profile's
optional `crash_diagnostics` mapping; empty, meaning off, everywhere except
`deskmeet-b760`) turns a silent hard freeze into a logged panic and an automatic
reboot (catalog#139). deskmeet1 froze hard seven times between 2026-10-10 and
2026-10-31; each time the journal just stopped and the power button was the only
way out. kdump is not used: the root file system is LUKS, so the crash kernel
would wait at a passphrase prompt.

When set, the role installs:

- `/etc/sysctl.d/60-curiosity-crash-diagnostics.conf`: `hardlockup_panic`,
  `softlockup_panic` and the all-CPU backtraces on, `kernel.panic` =
  `panic_reboot_seconds` (default 30). A kernel Oops stays non-fatal.
- systemd-pstore stays enabled: the panic log the kernel writes to EFI pstore
  (`efi_pstore`) lands in `/var/lib/systemd/pstore/` at the next boot.
- `/etc/systemd/journald.conf.d/60-curiosity-crash-diagnostics.conf`:
  `SyncIntervalSec` = `journal_sync_seconds` (default 15) instead of 5 minutes.
- With `watchdog_module` (deskmeet-b760: `iTCO_wdt`, the Intel PCH TCO timer):
  `/etc/modules-load.d/curiosity-watchdog.conf` loads it by name (Ubuntu's
  blacklist only stops alias autoloading), and once `/dev/watchdog0` exists
  `/etc/systemd/system.conf.d/60-curiosity-watchdog.conf` sets
  `RuntimeWatchdogSec` = `watchdog_seconds` (default 120). The running manager
  is armed at once over D-Bus (`RuntimeWatchdogUSec`), without re-executing PID 1.
  If PID 1 cannot run for that long, the board resets.

After an unexpected reboot, read `ls /var/lib/systemd/pstore/` (the panic and
its backtraces) and `journalctl -b -1 -e` (the last synced journal). Check the
setup with `sysctl kernel.hardlockup_panic kernel.panic` and
`systemctl show -p RuntimeWatchdogUSec`. Dropping the profile key removes the
files, restores the kernel defaults and disarms the watchdog.

### StreamStack call and stream studio

`workstation_streamstack_enabled` (from the hardware profile's `streamstack` flag; only
`deskmeet-b760` sets it) installs the camera tools and StreamStack's own
packages, creates two `exclusive_caps` loopback cameras
(`workstation_streamstack_camera_video_nr`/`_label` for the camera bridge,
`workstation_streamstack_program_video_nr`/`_label` for the program camera the native
video engine writes) and installs the vendored StreamStack app (`streamstack`,
`streamstack-console`, `streamstack-tray`, `streamstack-auto`). OBS Studio and
Easy Effects are not installed and are removed where an earlier release put
them (`workstation_streamstack_retired_packages`). `workstation_streamstack_console_users` (default
`[mrh]`) lists the accounts that run the Console headless at login: it hosts the
video engine and starts the voice chain "StreamStack Mic", which the role makes
that account's default microphone. `workstation_streamstack_microphone` names the call
microphone (part of its PipeWire name; empty picks an Elgato Wave, then the
default input). Enable it on any other desktop with
`workstation_streamstack_enabled: true` in `/etc/ansible/local-vars.yml`. The Canon bridge
is `workstation_streamstack_canon_bridge` (`gphoto2`, `command` with
`workstation_streamstack_canon_bridge_command`, or `none`); `workstation_streamstack_width`,
`workstation_streamstack_height` and `workstation_streamstack_fps` set the engine's canvas and bridge frame.
`workstation_streamstack_camera_external: true` adopts a camera node another tool on the
host already configures and feeds: StreamStack then adds only its program node.
Auto mode (off until `streamstack auto on`) is set by `workstation_streamstack_auto_backend`
(`claude-cli`, `api` or `local`), `workstation_streamstack_auto_model`,
`workstation_streamstack_auto_interval` (seconds, at least 5), `workstation_streamstack_auto_ai_interval`
(seconds, at least 60), `workstation_streamstack_auto_video`, `workstation_streamstack_auto_audio`,
`workstation_streamstack_auto_notify` and `workstation_streamstack_auto_autostart`.
`workstation_streamstack_framing_enabled` and `workstation_streamstack_deepfilter_enabled` (both
`true`) install the DeepFilterNet LADSPA library for the voice chain, and the auto-framing
and background-blur dependencies (OpenVINO, OpenCV, the Intel GPU compute runtime where an Intel GPU
exists, the YuNet face model); the pinned versions and checksums are the
`streamstack_openvino_*`, `streamstack_deepfilter_*` and
`streamstack_framing_model_*` variables.
`workstation_streamstack_source` (default `vendored`) picks where StreamStack comes from:
`vendored` installs the release in the role, exactly as before; `apt` installs
the native build from StreamStack's signed apt repository instead
(`workstation_streamstack_apt_gitlab_host`, required, `workstation_streamstack_apt_project_id`,
`workstation_streamstack_apt_repo_url`, `workstation_streamstack_apt_release` (the pinned package
version), `workstation_streamstack_apt_keyring` and `workstation_streamstack_apt_auth_file`). An apt
host needs the repository's deploy token written once by
`scripts/bootstrap-streamstack-apt.sh`; see
[Install from the apt repository](streamstack.md#install-from-the-apt-repository).
See [`streamstack.md`](streamstack.md) for the Teams and Zoom setup.

## Optional private services

Keep these values out of the repository:

```yaml
---
workstation_coder_cli_enabled: true
workstation_coder_deployment_url: https://coder.example.edu

workstation_keycloak_sso_enabled: true
workstation_keycloak_host: login.example.edu
workstation_keycloak_realm: research
workstation_keycloak_desktop_client_id: workstation-login

workstation_ziti_enabled: true
workstation_ziti_oidc_provider: lab-oidc
workstation_ziti_intercept_domains:
  - registry.lab.example.edu
  - notebooks.lab.example.edu
workstation_ziti_etc_hosts_pins:
  - registry.lab.example.edu
```

Use `workstation_ziti_service_name` and `workstation_ziti_manage_service: false` when a separate
operator-managed tunnel unit owns the interface. Pins are refreshed only for
names explicitly supplied by the operator, and those names belong in host-local
variables (host_vars, a host-local vars file or `-e`), never in public defaults.
A pin is re-resolved on every start of `workstation_ziti_service_name` through an
`ExecStartPost` drop-in, and one the tunnel cannot answer is removed rather than
left stale; `workstation_ziti_pin_lifecycle_enabled: false` opts out. See
[`ziti-pin-lifecycle.md`](ziti-pin-lifecycle.md) for the lifecycle, the opt-out
and the redacted before/after check.

### Tunnel health check

With `workstation_ziti_enabled`, or on a host whose tunnel is managed by hand
(`workstation_ziti_enabled: false` but the `workstation_ziti_service_name` unit exists, so the guard needs no
catalog-managed tunnel and a host without Ziti is left alone), `curiosity-ziti-health.timer` (every
`workstation_ziti_health_check_interval`, default 2 minutes) runs a root check that restarts
`workstation_ziti_service_name` when `ziti-edge-tunnel tunnel_status` shows a watched identity
Active but not Loaded for at least `workstation_ziti_health_check_grace` seconds (60), or when an
identity is Loaded yet a host in `workstation_ziti_health_check_probe_hosts` (empty by default,
because the public role knows no private names; set it per host, for example
`[registry.lab.example.edu]`) does not resolve. Restarts are limited to
one per `workstation_ziti_health_check_min_interval` seconds (600), so a tunnel that cannot
authenticate is not restarted in a loop. `workstation_ziti_health_check_identities` limits the
watched identities (empty means all the system tunnel reports). The check queries
only the system tunnel's default IPC socket and restarts only the one unit; a
hand-started tunneler with its own IPC prefix is never touched. The unit passes
`workstation_ziti_health_check_tunnel_bin` (`/opt/openziti/bin/ziti-edge-tunnel`, the package
path, which systemd's PATH lacks) as `ZITI_HEALTH_TUNNEL_BIN`; without it the script
tries `ziti-edge-tunnel` on PATH, then that same path, and a missing binary is a
one-line failed check naming where it looked (nothing is restarted). Set
`workstation_ziti_health_check_enabled: false` to remove it. Activity:
`journalctl -u curiosity-ziti-health --since today`.

The same check restarts a tunnel stuck unauthenticated (catalog#193). After a
controller restart the SDK's internal token refresh can fail and give up: the
identity stays Loaded and DNS keeps resolving, but the tunnel's journal repeats
`status is not authorized`, `no API session` and `is not fully authenticated`
and every service is dark until the SDK retries on its own, 8 to 20 minutes later
on v1.20.0. When those lines have run for `workstation_ziti_health_check_auth_grace`
seconds (90) with no `authorization successful` since, the newest is at most five
minutes old, and every active identity in the unit is a cert identity (a cert and
key in its identity file, no external sign-in, no `-oidc.json` name), the unit is
restarted behind the same min-interval guard; a cert identity re-authenticates from
disk with no human step. A unit carrying an OIDC identity is never restarted
for this, since that person would have to sign in again in a browser; the check logs why it held off. The 90 seconds ride out a controller
fail-over the SDK recovers from by itself and still end a real stall within about
three and a half minutes. Only the journal from the unit's start is read, and
nothing from an identity file is logged. `workstation_ziti_health_check_auth_restart: false`
turns this part off.

### Suite web apps on a laptop (hypersystem-desktop)

`workstation_hypersystem_desktop_enabled: true` reads a suite app catalog
(`workstation_hypersystem_desktop_catalog_src`, or `workstation_hypersystem_desktop_apps`), keeps the apps
`workstation_hypersystem_desktop_roles` allow, and force-installs each as a web app in one
Chromium-family browser with a launcher and a dedicated suite profile, plus
`ssh <app>` entries for apps with a terminal UI. It relies on the tunnel above
and fails with the setting to change when `workstation_ziti_enabled` is off (and no
hand-managed tunnel exists) or an app host is outside `workstation_ziti_intercept_domains`.
Given `workstation_hypersystem_desktop_ziti_identity_name` and, once, a one-time
`workstation_hypersystem_desktop_ziti_enrollment_jwt` from Vault, it enrols the laptop's
device identity; given `workstation_hypersystem_desktop_ziti_services`, it checks the tunnel
offers them. See [hypersystem-desktop](hypersystem-desktop.md).

## Fleet agent (fleetd)

`workstation_fleetd_enabled` (default `false`) installs a site-built fleetd package
(Fleet's orbit, osquery and Fleet Desktop, made with `fleetctl package`) on a
Debian-family amd64 or arm64 host and enrolls it with the site's Fleet server.
The role names no server, package host or secret; set everything per host in
protected inventory or `/etc/ansible/local-vars.yml`:

```yaml
---
workstation_fleetd_enabled: true
workstation_fleetd_registry_id: lab-ws-17          # the id in the site's device registry
workstation_fleetd_device_class: workstation       # written to /etc/curiosity/device-class
workstation_fleetd_package_class: workstation      # which recipe: fleetd-<class>-<orbit>-<arch>.deb
workstation_fleetd_package_base_url: https://packages.lab.example.edu/fleetd
workstation_fleetd_package_release: 1.62.1-osquery5.24.0-0123456789ab
workstation_fleetd_package_netrc_file: /etc/lab/fleetd-package.netrc   # optional, root 0600
workstation_fleetd_signing_certificate: |
  -----BEGIN CERTIFICATE-----
  ...the site's public package signing certificate...
  -----END CERTIFICATE-----
```

The package host serves one directory per recipe version under
`workstation_fleetd_package_base_url`, holding the packages, a `SHA256SUMS` list and its
detached Notation (COSE) signature `SHA256SUMS.cose.sig`. Each run:

1. Downloads `SHA256SUMS` and the signature (with the netrc file's credentials
   when `workstation_fleetd_package_netrc_file` is set; the role checks the file is root
   0600 or 0400 and never reads it), verifies the signature with a pinned
   Notation release whose trust store holds only `workstation_fleetd_signing_certificate`,
   and only then takes the package checksum from that list. A missing entry,
   a bad signature or a checksum mismatch fails the run before anything is
   installed. `workstation_fleetd_signature_verify: false` skips the signature (not
   recommended); `workstation_fleetd_sha256sums_sha256` adds a pin on the list itself.
2. Writes `/etc/curiosity/device-class` and `/etc/curiosity/registry-id`.
3. Makes sure the enroll secret is in place before the package is installed,
   because the package carries only Fleet's placeholder and its postinst starts
   orbit at once. The secret lives in `workstation_fleetd_enroll_secret_env_file`
   (`/etc/fleetd/enroll-secret.env`, root, 0600, one
   `ORBIT_ENROLL_SECRET=<secret>` line), loaded by the drop-in
   `/etc/systemd/system/orbit.service.d/10-enroll-secret.conf` after the
   package's `/etc/default/orbit`. Deliver that file out of band (the
   recommended way), or set `workstation_fleetd_enroll_secret` from a vault and the role
   writes it with `no_log`. The role checks the file's owner, mode and shape
   with `grep` and never reads the value into the play.
4. Installs the package with `dpkg` when it is missing or the recipe changed
   (the recipe and package checksum are kept in
   `/var/lib/curiosity/fleetd/installed`, since the package version is only
   orbit's), and keeps `orbit.service` enabled and running. A changed secret or
   drop-in on an installed agent restarts orbit. The install touches only
   orbit; no other service is restarted.

orbit then keeps orbit, osquery and Fleet Desktop on the update channels the
package was built with. Turning `workstation_fleetd_enabled` off stops managing the agent
but does not uninstall it.

### Converge stamp

Where fleetd is enabled (`workstation_converge_stamp_enabled`, default
`workstation_fleetd_enabled`), `site.yml` writes `/var/lib/curiosity/converged.json`
(`workstation_converge_stamp_path`) as its last step. Only a run that got
through every role reaches it, so the file's modification time is the last
complete converge, and a Fleet policy can fail a host whose catalog stopped
converging.

## User-scoped systemd masks

`workstation_user_systemd_masked_units` is an opt-in list of bare user-unit
names. For each entry the role stops and disables a running unit when the
managed user's systemd session is available, removes stale `default.target`
and `timers.target` links, and converges the unit path to systemd's native
`/dev/null` mask. It also clears any stale failed state recorded for the unit,
so a retired timer cannot continue to appear as a failed user service after it
is masked. A mask prevents a superseded timer or service from being started
again by an installer or helper. The default is empty so unrelated workstations
are unchanged; keep organization-specific unit names in protected inventory
rather than in this public collection.

## User timers from pinned git checkouts

`workstation_user_git_timers` (tag `user-git-timers`) is for tools that a user runs from a git repository as user systemd timers. When such scripts are copied into `~/.local/bin` by hand, a fix merged in the repository never reaches the host, and the timer keeps running the stale copy without anyone noticing. Every entry in the list is applied on each converge.

The role:

1. Checks the repository out at `version`, which must be a full 40-character commit SHA. A branch or tag would move under the host. The checkout goes to `workstation_user_git_tools_root/<name>` (`/opt/curiosity/user-git-tools` by default). It is owned by root, so the user can run it but not edit it.
2. Renders `<unit>.service` and `<unit>.timer` for each unit in the user's `~/.config/systemd/user`. `ExecStart` is the checkout path plus `command`, which is relative to the checkout and may not start with `/` or contain `..`. Then it enables and starts the timer. If the user's manager is down, it links the timer into `timers.target.wants` instead.
3. Removes each `remove_paths` entry, for example the old `~/.local/bin` copies.
4. Runs `curiosity-user-timer-drift` (installed at `workstation_user_timer_drift_check`). The check fails the converge when any declared service's effective `ExecStart` points outside the checkout. Drop-ins count, symlinks are resolved, and a missing unit also fails. An environment-only drop-in, such as a `PATH` override, is allowed.

```yaml
workstation_user_git_timers:
  - name: tool
    user: alice
    repo: https://git.example.org/group/tool.git
    version: "0123456789abcdef0123456789abcdef01234567"   # quoted: a SHA can parse as a number
    credentials_file: /etc/curiosity/git-credentials/tool   # optional
    units:
      - name: tool-sync
        description: Tool sync
        command: bin/tool sync
        on_boot_sec: 10min           # or on_calendar
        on_unit_active_sec: 30min
        environment: {PATH: "/home/alice/.npm-global/bin:/usr/local/bin:/usr/bin:/bin"}
    remove_paths:
      - /home/alice/.local/bin/tool-sync
```

**Private repositories.** Set `credentials_file` to the path of a git-credential-store file that is owned by root with mode `0600` or `0400`. Bootstrap that file from your secret manager; the role checks it but never writes it. Git reads the file through `GIT_CONFIG_*` environment variables, so the secret never appears in git, argv or the Ansible log. A `repo` URL that embeds credentials is rejected.

**Running the check by hand or in CI:** `curiosity-user-timer-drift --unit-dir ~/.config/systemd/user --root /opt/curiosity/user-git-tools/tool tool-sync.service`. Exit codes: 0 clean, 1 drift (each finding is printed on stderr), 2 usage error.

The default is empty. Keep repositories, users and credential paths in protected inventory, not in this public collection.

## Retired system services and removed paths

`workstation_system_masked_units` (bare system unit names with a type suffix,
for example `old-helper.service`) and `workstation_removed_paths` (absolute,
glob-free files or directories) are opt-in lists, empty by default. Keep real
names in `/etc/ansible/local-vars.yml` or protected inventory, never in this
public collection.

For each unit the role stops it, disables it, removes its `multi-user`,
`timers`, `sockets` and `default` target links, converges
`/etc/systemd/system/<unit>` to systemd's native `/dev/null` mask (replacing a
regular unit file), reloads systemd and clears any failed state. Each listed
path is then deleted. Plain `systemctl disable` is not a retirement: it leaves
the unit running until the next reboot, and a `Wants=` dependency or
needrestart's automatic restart after a library upgrade starts it again. A
masked unit cannot be started by any of those.

The last tasks are a tripwire. The run fails, naming the unit or path, when a
declared unit is not `LoadState=masked`, is active, activating or reloading,
or when a declared path exists after convergence. Remove whatever brought it
back; do not unmask. Paths must be at least two levels deep and may not point
at system roots (`/usr`, `/proc`, ...), `/etc/ansible`, `/etc/systemd`,
`/etc/ssh`, other core `/etc` files or a whole home directory. Tags:
`system-retirement`, `systemd`.

```yaml
workstation_system_masked_units:
  - old-helper.service
  - old-helper.timer
workstation_removed_paths:
  - /opt/old-helper
  - /etc/old-helper/credentials.json
```

## Replaced and deprecated tools

The role installs no tool from an archived upstream (catalog#171,
`ci/dependency-register.yml`). When an upstream is archived, the role moves to
a maintained replacement or deprecates the tool, and this section says what
changed for a user.

* **FileBrowser** (`workspace` profile). `/usr/local/bin/filebrowser` is now
  [FileBrowser Quantum](https://github.com/gtsteffaniak/filebrowser), the
  maintained fork of the archived `filebrowser/filebrowser`, installed from its
  latest release after a check against the release's SHA-256 digest. The
  `filebrowser version` command is unchanged. The server is configured with a
  `config.yaml` (`filebrowser -c config.yaml`) instead of command-line flags
  and the `config` subcommands. An existing database from the original is not
  read in place: set `server.database.migrateFrom` to it in `config.yaml` and
  Quantum imports its users and shares on first start (see the project's v2
  migration guide). The role runs no FileBrowser service itself, so nothing
  changes until you start it.
* **talhelper** is deprecated. `budimanjojo/talhelper` is archived, so the
  role no longer installs or updates `/usr/local/bin/talhelper`. A binary an
  earlier run installed is left in place, and each run prints a warning while
  it is there. Generate Talos configuration with `talosctl` (installed by the
  role): `talosctl gen config <cluster> <endpoint> --config-patch @patch.yaml`
  covers what a `talconfig.yaml` described. Then delete the binary, or retire
  it on every host with `workstation_removed_paths: [/usr/local/bin/talhelper]`
  ([above](#retired-system-services-and-removed-paths)).
* **speedtest**. The `speedtest` alias in the fallback `~/.bash_aliases` used
  to pipe `speedtest.py` from the archived `sivel/speedtest-cli` master branch
  into `python3`, unverified, on every use. It now runs `librespeed-cli`, which
  the role installs from the latest
  [LibreSpeed CLI](https://github.com/librespeed/speedtest-cli) release after a
  digest check. It measures against LibreSpeed servers rather than
  Speedtest.net; `librespeed-cli --list` shows them and `--server <id>` picks
  one.

## Custom CA certificates

The source path is local to the Ansible controller. With `ansible-pull`, that
means a root-readable path on the managed machine, outside the checkout:

```yaml
workstation_custom_ca_certificates:
  - name: research-registry
    src: /etc/ansible/private/research-registry.crt
    nss_name: Research registry
```

The role updates the system trust store and, when `nss_name` is set, imports
the certificate into the managed user's NSS database. Do not commit a private
CA certificate merely because it is not a private key: certificate subjects,
names, and topology can still disclose sensitive infrastructure.

## Screen locking

The standard minimal Openbox desktop installs XScreenSaver and `vlock`, and
removes Light Locker, `i3lock`, and `xss-lock`. LightDM starts the graphical
session no earlier than VT8, leaving the lower virtual terminals available for
text consoles. Openbox starts XScreenSaver with a 10-minute idle timeout (a hardware profile can set `idle_lock_minutes`; `deskmeet-b760` uses 60) and
blank-only mode. It uses the host's login PAM policy and displays its prompts in
the unlock dialog, so a machine that requires a password and a second factor
asks for them separately. The lock uses the current account; no username or
password change is needed. Accounts whose login PAM requires Google
Authenticator must be enrolled before automatic locking is enabled; the role
does not create or replace MFA secrets. Press **Super+L** or run
`xscreensaver-command --lock` to lock manually. XScreenSaver also locks on
system suspend through its systemd integration.

The locker uses the host's PAM authentication factors. The packaged
XScreenSaver 6.08 implementation does not reliably enforce PAM account-expiry
or account-disable checks for an already-running desktop session; terminate
the user session to revoke an existing session immediately.

A host can turn the automatic lock off for one account while keeping blanking
and DPMS, for example a display whose signed-in browser sessions agents use.
Set `screen_lock: false` on that account's `workstation_dev_users` item, or
`workstation_minimal_desktop_screen_lock: false` for every listed account (default
`true`). The managed block in `~/.xscreensaver` then writes `lock: False`
and the unlockable-password check is skipped for that account; Light Locker
and `xfce4-screensaver` stay hidden, so no other locker starts. A running
XScreenSaver applies the new file when it re-reads it or restarts.

The managed block owns each key it sets: `timeout`, `lock`, `lockTimeout`,
`mode`, `splash` and, when monitor sleep is on, the `dpms*` keys. A converge
removes any other line for those keys, above or below the block, so the file
states each setting once (catalog#187). Other keys in `~/.xscreensaver`, such
as `programs` or `fade`, are left as they are.

```yaml
workstation_dev_users:
  - { name: user-a, home: /home/user-a, screen_lock: false }
```

To lock a text console, log in on that TTY and run `vlock`. It locks the
current virtual console; other VTs remain available. Do not use `vlock --all`
unless you intentionally want to disable VT switching. The role checks that
the graphical account has a usable password hash before enabling automatic
locking and never changes account passwords.

For the `desktop` profile, this Openbox setup is opt-in:

```yaml
workstation_minimal_desktop_enabled: true
```

The `thin-client` profile includes the minimal desktop automatically. The
`byod-kiosk` profile is deliberately separate: it replaces the normal Openbox
startup, disables blanking and system sleep, and does not install or start
these locking tools. The kiosk also disables the lower virtual terminals as
part of its lockdown policy. The role records original TTY/sleep-unit and user
group state so leaving kiosk mode can restore it without unmasking units that
were already masked by an administrator.

After `ansible-pull` updates a running machine, reboot once so LightDM restarts
on VT8 and the new Openbox autostart and keybinding load. An existing graphical
session keeps its already-started processes until it restarts.

## Shared workstations

`workstation_dev_user` stays the primary account for every user-scoped task that is not
listed here. To converge the desktop for several interactive accounts, list
them in `workstation_dev_users` (the primary account must be included):

```yaml
workstation_dev_users:
  - { name: user-a, home: /home/user-a }
  - { name: user-b, home: /home/user-b }
workstation_user_linger: [user-a]
```

The default is a one-item list built from `workstation_dev_user` and `workstation_dev_user_home`, so
single-user hosts are unchanged. An entry may add `group` when the account's
primary group is not named after the account. Per-user home checks, ownership repair, the
user-systemd mask policy, the Openbox, picom, tint2, dunst, rofi, GTK and
Firefox configuration, and the XScreenSaver settings (including the unlockable
password check) run once for each listed account. Everything else, including
LightDM autologin, remains primary-account or system-wide; set
`workstation_minimal_desktop_autologin: false` on hosts where several people log in.
`workstation_user_linger` enables `loginctl enable-linger` for the named users.

### LightDM

| Variable | Default | Effect |
| --- | --- | --- |
| `workstation_minimal_desktop_greeter` | `gtk` | `slick` installs and configures slick-greeter instead of the GTK greeter. |
| `workstation_minimal_desktop_lightdm_minimum_vt` | `8` | First VT LightDM may use. |
| `workstation_minimal_desktop_lightdm_vtswitch_wrapper` | `false` | Installs `/usr/local/bin/lightdm-xserver-wrapper`, which drops `-novtswitch` so Ctrl+Alt+Fn keeps working. |
| `workstation_minimal_desktop_lightdm_remove_dropins` | `[]` | File names to delete from `/etc/lightdm/lightdm.conf.d`. |
| `workstation_minimal_desktop_xorg_accel_method` | `''` (profile key `xorg_accel_method`) | `none` or `glamor` sets the modesetting driver's `AccelMethod` through `/etc/X11/xorg.conf.d/20-curiosity-modesetting-accel.conf`; empty removes the file. `none` removes X's DRI3 extension, which leaves Chrome on llvmpipe (catalog#144); `deskmeet-b760` sets `glamor` (it had used `none` for the catalog#122 greeter SIGBUS, whose root cause was corrupted RAM, not glamor). |
| `workstation_minimal_desktop_xorg_auto_add_gpu` | `''` (profile key `xorg_auto_add_gpu`) | `true`/`false` sets the X server flag `AutoAddGPU` in `/etc/X11/xorg.conf.d/20-curiosity-server-flags.conf`; empty removes the file. `deskmeet-b760` sets `false` so X does not drive the display-less iGPU as a second GPU (catalog#122). |
| `workstation_minimal_desktop_xorg_preferred_modes` | `{}` (profile key `xorg_preferred_modes`) | Connector to mode map written as `PreferredMode` Monitor sections in `/etc/X11/xorg.conf.d/20-curiosity-preferred-modes.conf`; empty removes the file. `deskmeet-b760` starts `DP-3` at `3840x2160` while the 8K60 DP-4 path is down (catalog#122). |
| `workstation_minimal_desktop_lightdm_restart_sec` | `10` | `RestartSec` of the `lightdm.service` drop-in. The packaged unit restarts with no delay, so an X server that dies at start was relaunched every ~3 s. |
| `workstation_minimal_desktop_integrity_enabled` | `true` | Installs `curiosity-display-integrity.timer`, which reinstalls a display package whose installed (non-conffile) files fail dpkg's md5 check. Guards against page-cache corruption on non-ECC hosts (catalog#122). `false` removes the timer and helper. |
| `workstation_minimal_desktop_integrity_interval` | `10min` | How often the integrity timer runs (systemd time span). |
| `workstation_minimal_desktop_integrity_packages` | X server, pixman, libdrm, libxfont2, LightDM and both greeters | Packages the integrity timer verifies; ones not installed are skipped. |
| `workstation_minimal_desktop_lightdm_start_limit_burst` | `10` | Failures inside the interval after which systemd stops restarting LightDM. The next pull (`state: started`) or a reboot tries again. |
| `workstation_minimal_desktop_lightdm_start_limit_interval_sec` | `600` | Window for the start limit (must cover burst x restart_sec). |

The role starts the Openbox user session, selects the greeter explicitly, and
keeps `lightdm.service` enabled and running. It does not restart LightDM, so
an active session survives a pull; reboot to apply a greeter or VT change.

### Pinned per-user VT sessions

```yaml
workstation_minimal_desktop_lightdm_minimum_vt: 10
workstation_minimal_desktop_pinned_vt_sessions:
  - { user: user-a, vt: 8 }
  - { user: user-b, vt: 9 }
```

Each VT gets a getty that skips the user-name prompt and starts `login` for the
pinned account, which still asks for the password. The account's login shell
then runs `startx /usr/bin/openbox-session -- vtN -keeptty`, but only on that
user's own VT and outside SSH or an existing graphical session. Every pinned VT
must be below `workstation_minimal_desktop_lightdm_minimum_vt`, and every pinned user must be
listed in `workstation_dev_users`, so the per-user Openbox autostart starts the same PAM
screen locker as a LightDM session. The hook is a `/etc/profile.d` script and
therefore needs a POSIX or bash login shell. The getty is enabled but not
started during the pull: reboot or run `systemctl start getty@ttyN` to use a
VT that is currently idle. Removing an entry deletes its getty drop-in.

While any VT is pinned the role also installs `libpam-gnome-keyring` and adds two
`optional` lines to `/etc/pam.d/login`, placed as in Ubuntu's `/etc/pam.d/lightdm`:
`auth optional pam_gnome_keyring.so` right after `@include common-auth`, and
`session optional pam_gnome_keyring.so auto_start` right after
`@include common-session`. This unlocks the user's gnome-keyring at console
login so Secret Service clients such as Google Chrome do not hang. Auto-unlock
only works when the keyring password matches the account password. The lines
are removed again when no VT is pinned, and the run fails rather than edit a
login stack that lacks the stock `@include` anchors. The Openbox autostart also
exports `DISPLAY` and `XAUTHORITY` to systemd and the D-Bus activation
environment, so the keyring prompt opens on the session's own display.

### Display setup

```yaml
workstation_minimal_desktop_display_setup_enabled: true
workstation_minimal_desktop_display_outputs: [DP-1, HDMI-A-1]
```

A hardware profile can also set `display_outputs` (derived variable
`workstation_minimal_desktop_display_outputs_preferred`, empty by default): those names are
written first and the host's `workstation_minimal_desktop_display_outputs` follow without
repeats, so the profile's connector wins on that hardware and other hosts' files
do not change. `deskmeet-b760` sets `display_outputs: [DP-4]`, so its DP-4
output (8K30 CVT-RB1, decision 0012) beats the 8K30 DP-3 fallback when both
cables are connected.

A hardware profile can also set `display_guard` (`output`, `mode`, `rate`,
`lane_count`, `tv_host`, `tv_mac`, `modeline`; derived variable `workstation_minimal_desktop_display_guard`, empty
by default). `modeline` (optional) is an xrandr modeline for a timing the EDID
does not list, such as `deskmeet-b760`'s 8K30 CVT-RB1
([decision 0012](decisions/0012-dm45s2-8k-low-refresh.md)). Its name must start
with `<mode>_` and its refresh must be within 0.5 Hz of `rate`.
`curiosity-display-setup` adds it with `xrandr --newmode` and `--addmode`, and
both tools apply and check it by that name. A profile without it pins the
EDID mode as before. It pins that output and mode in `/etc/curiosity/display-guard.conf`
and installs `curiosity-display-guard`: a watch service (TV PowerState edge,
the sink returning after a disconnect, DPMS, idle wake, the kernel log and a
slow link/mode watchdog), a drm change udev rule and a resume hook, all running
one rate-limited repair that re-applies the pinned mode and never falls back to
another one. Its routine check reads X's cached state (`xrandr --current`) and
sysfs; it never re-probes the sink or reads its EDID while the picture is
healthy, because each probe is a DDC transaction through the TV's HDMI
converter. It follows `/dev/kmsg` for the sink's CEC re-registration on the
pinned output (`rc rcN: <output> as ...`), which means a renegotiated link that
X still reports as lit, and answers a burst of them with one forced re-apply.
It does not act on `User-defined mode not supported`: drm prints that line on
every connector probe when the `video=` boot argument's mode fails validation,
so it is not a refused modeset. A forced re-apply that finds another repair
running (the udev hotplug run) stays pending and runs when the lock frees,
unless that run already repaired. A sink that returns five times inside two
minutes while the TV is on is a fault (`FAULT: the sink is not locking` in the
journal, `sink-not-locking` from `curiosity-display-guard check`): the pinned
mode does not train on that cable, and only a different pin or cable fixes it.
A sink that drops and returns while the TV says standby or off is the TV
powering down, so neither the watch loop nor the udev hotplug run re-applies
for it. A wake edge (the TV coming on, a sink return, resume) forces a retrain
and re-apply only on evidence of no picture: the DP link lost or unreadable, a
wrong mode, or the sink not locking. With the pinned mode up and the link
locked it assesses and leaves the picture alone (a forced re-apply there blanked
a healthy 8K60 picture right after the TV came on). `repair --reason
manual-force` still re-applies unconditionally.
The guard re-reads `/etc/curiosity/display-guard.conf` whenever it changes and
from then on judges and repairs only against the new pin (an unreadable or
invalid conf stops it rather than leave it acting on the old one), and the role
restarts the service in the same run when the program, the pin or the units
change, not from an end-of-play handler. When a panel cannot hold the top mode on its
cable and port, pin the best mode it holds with the profile's `mode` and
`rate` (and `console_video` to match): a stable picture outranks the top mode. `tv_mac` makes it find the TV by MAC when DHCP moves it (the TV went from
`.250` to `.5`). Read the result with
`journalctl -u curiosity-display-guard -u 'curiosity-display-guard@*'`. The watch service also runs one `startup` check whenever X first answers (boot, greeter to session, X restart): `assessed reason=startup`.

When the pinned `output` is a DisplayPort connector, the role also installs
`curiosity-display-chain.timer` (catalog#196; `tasks/display-chain-evidence.yml`):
a root oneshot every ten minutes that reads, and never writes, the evidence of
each link that needs root. From the connector's DP AUX device it reads the
DPCD of the PCON in the cable: the trained link rate and lane count, per-lane
clock recovery, equalisation and symbol lock, inter-lane alignment, symbol
error counts (they clear on read, so each run shows the errors since the last
one), DSC and FEC state, the branch OUI, device id, hardware and firmware
revision, the HDMI-side FRL training result, HDMI TX link status, per-lane
HDMI error flags and the PCON's DSC encoder and YCbCr 4:2:0 conversion
controls. From i915 debugfs it copies the connector's directory (DSC, FEC,
bpc and link-rate files), `i915_display_info`, `i915_dmc_info` and
`i915_display_capabilities`. The full snapshot is
`/var/lib/curiosity-display-chain/latest.json` and a decoded line per run is
appended to `history.jsonl` (both world-readable, so the display lane reads
them without root) and logged to `journalctl -t curiosity-display-chain`.
A udev rule (`/etc/udev/rules.d/90-curiosity-display-chain.rules`) also starts
`curiosity-display-chain-hotplug.service` at every DRM hotplug event, so a drop
is read while it happens; those records carry `trigger=hotplug`, the timer's
`trigger=timer`, and systemd folds a burst of hotplugs into at most one queued
run. The summary takes the DPCD revision and maximum link rate from the
extended receiver caps at `0x2200` when the device has them (a DPCD 1.4 PCON
reports 1.2 and HBR2 at `0x000` for old sources), as i915 does.
Without a DP pin the timer, units, rule and script are removed.

`/usr/local/bin/curiosity-display-setup` reads the output names (one per line in
`/etc/curiosity/display-outputs`), picks the first connected one (or the first
connected output when none matches), sets its largest progressive mode at the
highest refresh rate, and makes it primary. Other outputs are switched off only
when a listed output matched. LightDM runs it as `display-setup-script`, and the
Openbox autostart runs it for startx sessions. It reports problems on stderr but
never blocks a login. Disabling the option removes the helper and its hooks.

### Declared display layout and touch panels

```yaml
workstation_minimal_desktop_display_setup_enabled: true
workstation_minimal_desktop_display_layout:
  - {output: DP-2, mode: 3840x2160, rate: 60, pos: "0x0", primary: true}
  - {output: DP-3, mode: 3840x2160, rate: 60, pos: "3840x0"}
  - {output: HDMI-2, mode: auto, pos: "0x2160"}
workstation_minimal_desktop_touch_outputs:
  - {device: "PIXCIR Inc. PIXC65 Touch", output: HDMI-2}
```

A host with more than one screen declares the whole layout. It is written to
`/etc/curiosity/display-layout`, and when any declared output is connected
`curiosity-display-setup` lights every connected declared output in one xrandr
call: the declared mode at the listed rate nearest the declared `rate` (a mode
the output does not list falls back to `--auto` with a warning), the declared
position, and `primary`. Declared outputs that are not connected are turned
off; outputs the layout does not name are left alone. Broadcast RGB goes to the
primary. Quote positions (`pos: "0x2160"`): YAML reads a bare `0x2160` as a hex
number, which the role refuses. With an empty layout, or none of its outputs connected, the
single-output logic above runs unchanged. A layout cannot be combined with a
`display_guard` pin, which drives one output only; a host whose hardware
profile pins a guard it does not use sets `workstation_minimal_desktop_display_guard: {}`
in its host values, and the role then stops, disables and removes the guard.

`workstation_minimal_desktop_touch_outputs` maps each touch panel to its screen with
`xinput map-to-output`, by the exact xinput device name (the X device id
changes with every plug). Only pointers with absolute axes are mapped, so the
relative mouse interface some panels also expose keeps working normally, and a
panel is mapped only while its output is lit. The role installs `xinput` for it.

When either list is set the role also installs `curiosity-display-hotplug`,
which the Openbox autostart starts once per X display. Openbox has no RandR
policy of its own, so a monitor that asserts hot-plug after X started (dm313red's
second monitor stayed dark for a whole boot, Curiosity-Corp/catalog-internal#24)
or a touch panel plugged in later used to stay unlit or unmapped until the next
login. The watcher compares the DRM connector status files and the presence of
the declared touch devices every two seconds, and once a change has held for
one more interval it runs the helper again. Its own modesets do not change
connector status, so it cannot loop; it exits with the X server.

### Panel layouts

| Variable | Default | Effect |
| --- | --- | --- |
| `workstation_minimal_desktop_tint2_layout` | `bottom` | tint2 layout deployed to each user's `~/.config/tint2/tint2rc`. |
| `workstation_dev_users[].tint2_layout` | unset | Per-user override of the variable above. |
| `workstation_minimal_desktop_tint2_launcher_apps` | entries of the PIA-routed apps | Desktop entries added to the panel as one-click launcher icons; the bottom layout gains a launcher section for them. `[]` for a bare panel. |

```yaml
workstation_minimal_desktop_tint2_layout: bottom
workstation_dev_users:
  - { name: user-a, home: /home/user-a }
  - { name: user-b, home: /home/user-b, tint2_layout: top }
```

`bottom` is a dark 32px bar at the bottom of the screen with the desktop
taskbar, system tray and clock. `top` is a 36px bar at the top with a launcher
(file manager, Firefox, terminal, display settings, volume mixer), a
multi-desktop task list, the tray, a PulseAudio volume item and the clock. The
volume item runs `/usr/local/bin/tint2-volume-status`, installed by the role,
and needs `pactl` (installed as `pulseaudio-utils`; PipeWire-pulse works too).
Both layouts end with the same "Screens off" button, which runs
`/usr/local/bin/screens-off` (installed by the role). It turns every monitor of
the display off through DPMS; it is not suspend, and any key or mouse move
wakes them. When DPMS is enabled (XScreenSaver's `dpmsEnabled` from
`monitor_off_minutes`) its timeouts are left alone; when it is disabled, the
helper sets them to 0 and switches it on, so no automatic blanking is added.
Any other value fails the run before a config is written. The layouts are
`roles/developer_workstation/files/minimal-desktop/tint2/<layout>.tint2rc`; each
background block must be defined before an id refers to it, because tint2 17
crashes on an undefined `panel_background_id`.

### XDG autostart

The role installs `python3-xdg`, so Openbox's `openbox-xdg-autostart` runs the
entries in `/etc/xdg/autostart` that are not restricted to other desktops, and
those in `~/.config/autostart` (for example device helpers such as Solaar or a
user's own entries). The `byod-kiosk` profile keeps XDG autostart off. The Openbox autostart already starts
nm-applet, blueman, pasystray and picom itself, and XScreenSaver handles
locking, so each `workstation_dev_users` account gets a managed
`~/.config/autostart/<id>.desktop` with `Hidden=true` for every id in
`workstation_minimal_desktop_xdg_autostart_hidden`:

```yaml
workstation_minimal_desktop_xdg_autostart_hidden:
  - nm-applet
  - blueman
  - pasystray
  - picom
  - light-locker
  - xfce4-screensaver
  - solaar   # example host-specific addition: replaces the list, so repeat the defaults
```

The PolicyKit authentication agent for GUI privilege prompts is `lxpolkit`
(`policykit-1-gnome` is not in Debian trixie). Its own autostart entry is not
restricted to other desktops, so the XDG autostart starts it once under Openbox.
As a safety net, the managed Openbox autostart checks about ten seconds later
(`CURIOSITY_POLKIT_AGENT_GRACE`, default 10) whether an `lxpolkit` runs on its
own `DISPLAY`; if none does it starts one and writes "No PolicyKit agent on
`:N` after XDG autostart" to stderr and, when `logger` exists, to the journal
under `openbox-autostart`. That line, or its absence, is how to tell whether the
XDG step failed in a session: a vt8 startx session once ran without an agent
although both packages were installed. Sessions that were already running keep
their current processes until they restart.

Bitwarden Desktop asks polkit to confirm the user before it unlocks, through the
action `com.bitwarden.Bitwarden.unlock`. The `.deb` does not ship that action's
policy and the app would otherwise install it by running `pkexec`. In a
startx/Openbox session that is a background process group on the console tty,
so with no agent running `pkexec` prompts on the tty and the kernel stops the
whole session's process group; every window freezes while Xorg and Openbox stay
up. With `workstation_bitwarden_desktop_enabled`, the role installs
`/usr/share/polkit-1/actions/com.bitwarden.Bitwarden.policy` itself (root-owned,
`0644`: `allow_active` is `auth_self`, `allow_any` and `allow_inactive` are `no`)
and fails the run unless `pkaction --action-id com.bitwarden.Bitwarden.unlock`
reports that. Applying the role needs no logout or restart: polkit watches the
actions directory. If a session does freeze this way, `kill -CONT -- -<openbox pgid>` resumes it once the
offending `pkexec` has been killed.

The per-user pieces stay outside the role: each user signs in to the desktop app
and the browser extension themselves. The extension itself is force-installed in
every managed browser by `collaboration.yml`: Firefox through its enterprise
policy, and Chrome, Edge and Brave through one managed-policy file each,
`20-bitwarden-extension.json` in `/etc/opt/chrome/policies/managed`,
`/etc/opt/edge/policies/managed` and `/etc/brave/policies/managed`. Each file
holds a single `ExtensionInstallForcelist` entry (Chrome and Brave use the
Chrome Web Store id, Edge its own Add-ons id) and is written only when that
browser's binary exists. Browsers that are already running pick the policy up
without a restart and install the extension in every profile, which opens
Bitwarden's first-run tab once per profile. A browser keeps only the last
policy file that sets `ExtensionInstallForcelist`, so any other file that sets it
must list the Bitwarden entry too. To opt out, for example on a host whose
Chromium-family browsers are driven by automation that must not see the first-run
tab, set `workstation_bitwarden_browser_extensions_enabled: false`; the Firefox policy is not
affected by that switch. The `bw` CLI session helper is not part of the catalog.

A host can also remove Chromium-family extensions, for example a second
password manager beside Bitwarden: list their store ids (32 letters a-p) in
`workstation_chromium_removed_extensions`. The role then writes `25-removed-extensions.json`
(`ExtensionSettings` with `installation_mode: removed` for each id) next to the
Bitwarden file of every installed Chrome, Edge and Brave. Running browsers
apply it without a restart: the extension is uninstalled from every profile and
cannot be installed again. Chrome and Brave use Chrome Web Store ids; an Edge
Add-ons copy of the same extension has another id. With an empty list (the
default) the file is deleted. A browser keeps only the last policy file that
sets `ExtensionSettings`, so no other Chromium policy file may set it. The
role never opens a profile or its data.

Slack Desktop is opt-in. With `workstation_slack_desktop_enabled: true` on a desktop
profile (x86_64 only), the role installs the official `slack` snap (publisher
Slack, verified; strict confinement) from `workstation_slack_desktop_snap_channel`
(default `latest/stable`) and fails the run unless `snap info slack` reports it
installed with the store snap-id in `workstation_slack_desktop_snap_id`, so another snap
published under the name is refused. The snap puts `/snap/bin/slack` on PATH and
`slack_slack.desktop` (menu entry and `slack://` handler) in
`/var/lib/snapd/desktop/applications`, which the managed Openbox session already
has in `XDG_DATA_DIRS`; sign-in opens the user's default browser through snapd's
session launcher. Updates come from the nightly `snap refresh`. The post-update
healthcheck is `/usr/local/sbin/curiosity-slack-desktop-check` (application
contract `slack_desktop`), installed only where Slack is. Each user signs in to
their own workspaces; the role never touches Slack data or sign-in. Setting the
flag back to false leaves an installed snap in place (remove it with
`snap remove slack`).

Jellyfin Desktop is opt-in, and it is the first Flatpak app. With
`workstation_jellyfin_desktop_enabled: true` on a desktop profile (x86_64 only), the role
runs `tasks/flatpak.yml`, which installs the `flatpak` package and adds the
Flathub remote (`workstation_flatpak_flathub_url`, GPG-signed) at system level,
then installs `org.jellyfin.JellyfinDesktop` system-wide and fails the run
unless `flatpak info --system` reports the ref in `workstation_jellyfin_desktop_flatpak_ref`
from origin `flathub`. Flatpak is never installed for the baseline; the next
Flatpak app includes `tasks/flatpak.yml` from its own task file the same way.
Set `workstation_jellyfin_web_url` next to the flag (it has no public default and the run
fails while it is empty): `/usr/local/share/applications/curiosity-jellyfin-web.desktop`
("Jellyfin (web)") opens it with `xdg-open` in the user's default browser. No
browser policy or profile is written. The Flatpak exports "Jellyfin Desktop" in
`/var/lib/flatpak/exports/share/applications`, which the `flatpak` package adds
to `XDG_DATA_DIRS` for login shells (`/etc/profile.d/flatpak.sh`, the pinned-VT
`startx` sessions) and LightDM sessions (`/etc/X11/Xsession.d/20flatpak`) from
the next login; the Openbox Applications menu lists both entries. Updates come
from `flatpak update -y --noninteractive --system`, run nightly beside
`snap refresh` wherever Flatpak is installed. The post-update healthcheck is
`/usr/local/sbin/curiosity-jellyfin-desktop-check` (application contract
`jellyfin_desktop`). Setting the flag back to false removes the web entry and
the menu items and leaves the Flatpak in place (remove it with
`flatpak uninstall --system org.jellyfin.JellyfinDesktop`).

The Media folder (`workstation_media_folder_enabled`, default `false`; Curiosity-Corp/catalog#158)
puts the media server entries in one folder named `workstation_media_folder_name` ("Media"),
like the Media folder on a phone's home screen. It holds only Jellyfin Desktop
(when `workstation_jellyfin_desktop_enabled` is on) and one launcher per entry of
`workstation_media_folder_web_entries`: Watch, Request, Books and Music, the names of the
media server's viewer guide. Each launcher is
`/usr/local/share/applications/curiosity-media-<id>.desktop` and opens its
address with `xdg-open` in the user's default browser; no browser policy or
profile is written. The default addresses are `https://<id>.` plus
`workstation_media_folder_web_domain`, which is site configuration with no public default:
set it next to the flag (the run fails while an address is not a full http(s)
URL), or replace `workstation_media_folder_web_entries` with literal `url` values. On the
minimal desktop the folder is a "Media" submenu of the Openbox Applications
menu, read at Openbox's next start or "Reconfigure Openbox" (the role never
touches a running session); rofi lists the launchers too. Where GNOME Shell is
installed the folder is also a GNOME app-grid folder, written as the system dconf
default `/etc/dconf/db/local.d/50-curiosity-media-folder`, which a user's own
layout overrides. `/usr/local/sbin/curiosity-media-folder-check` reads the
folder back (the launcher files, each desktop user's submenu and the dconf
folder); `--probe` also asks each address for its HTTP status and prints only
the host a redirect goes to. Every desktop run converges: launchers that are no
longer declared are removed, and turning the flag off removes the launchers, the
dconf folder and the helper.

The branded FocusPass screen-lock package is an optional local-PAM integration.
It is installed only when all three variables below are supplied for a
desktop or thin-client profile with the minimal desktop enabled:

```yaml
workstation_focuspass_screenlock_enabled: true
workstation_focuspass_screenlock_install_url: https://artifact-host.example/focuspass-screenlock.deb
workstation_focuspass_screenlock_install_sha256: <64-hex-character-sha256>
```

The role downloads the package into its digest-addressed artifact cache and
installs it with APT. The supplied URL must use HTTPS, its SHA-256 must match,
the host must be amd64, and the package must identify as
`focuspass-screenlock` and provide both expected launchers. The role records
the installed artifact digest and
reinstalls when that pin changes, even if the Debian version does not.
Ansible check mode validates the architecture, URL, and digest settings, then
skips downloading and installing the package; run a normal pull to apply it.
Disabling the option, disabling the minimal desktop, or switching to another
profile removes the package when Catalog previously installed it and recorded
its ownership marker. An unmanaged package already on the host is left in
place. The default `false` setting prevents Ansible from installing
FocusPass; Openbox still prefers its launcher if it was installed separately.
When FocusPass is installed, Openbox starts
`focuspass-screenlock` and Super+L runs `focuspass-screenlock-command`; both
commands fall back to the distribution XScreenSaver launcher if FocusPass is
missing. The package
uses the same `/etc/pam.d/xscreensaver` contract shown above and does not
authenticate to a network IdP or require a FocusPass account. It is excluded
from `byod-kiosk`.

## Safety-sensitive switches

`workstation_sunshine_enabled`, `workstation_profile_cleanup_enabled`, `workstation_tmp_hygiene_enabled`,
`workstation_agent_cpu_policy_enabled`, `workstation_ziti_enabled`, and all
identity-provider integrations default to `false`. If enabling Sunshine,
provide a non-default credential from a protected variable or configure it
interactively. If enabling cleanup, test the retention window on a disposable
shared machine. If enabling automatic updates, choose an update ring and keep
the local rollback state on a persistent filesystem.

## Update snapshots and the pull service

Before each managed update the role copies every regular file in
`workstation_update_managed_paths` into
`/var/lib/curiosity/workstation-updates/snapshots/<run_id>` (`<epoch>-<host
hash>`), which can be several GB per pull. Rollback restores only from the
current run's snapshot; the quarantine marker (`quarantine.json`) names the run
that failed.

| Variable | Default | Meaning |
| --- | --- | --- |
| `workstation_update_snapshot_keep` | `3` | Snapshots kept after a successful update transaction, newest first by the run ID's epoch (directory mtime breaks ties). At least `1`. |
| `workstation_update_snapshot_retention` | `3` | Days; older snapshots are also removed at the start of every pull. |
| `workstation_ansible_pull_memory_high` | `8G` | `MemoryHigh=` on `ansible-pull.service`. |

Count-based pruning (`tasks/update-snapshot-retention.yml`) runs only after the
transaction block has finished healthy with status `success`. A failed health
gate restores the snapshot and fails the pull first, so a rolled-back or held
run never prunes. It never removes the current run's snapshot or a snapshot
whose run ID the quarantine marker names, and it ignores directories whose
names are not run IDs. Nothing outside
`snapshots/` is touched.

`MemoryHigh=` makes the kernel reclaim the pull's page cache (snapshot copies
and downloads) above the limit instead of letting it press on the rest of the
host. There is deliberately no `MemoryMax=`, so the pull's own cgroup never
OOM-kills it. Use any systemd size value, or `infinity` to remove the limit.

### Converging within one poll of a merge

`ansible-pull.timer` is the full converge: 02:00 (plus the ring's randomized
delay) and five minutes after boot. `ansible-pull-poll.timer` (catalog#159)
runs `curiosity-ansible-pull --if-behind` every `workstation_ansible_pull_poll_schedule`.
It reads the branch head with one `git ls-remote` and compares it with
`<workstation_ansible_pull_state_dir>/applied-commit`, the commit of the last run that
finished successfully. When the branch has moved it starts
`ansible-pull.service` itself, so a polled run has the same lock,
`MemoryHigh=` and `OnSuccess=` chain as the nightly one.

| Variable | Default | Meaning |
| --- | --- | --- |
| `workstation_ansible_pull_poll_enabled` | `true` | `false` stops the poll timer and removes its units; the 02:00 run stays. |
| `workstation_ansible_pull_poll_schedule` | `*:0/15` | `OnCalendar=` of the poll. A poll with nothing new is one `git ls-remote`. |
| `workstation_ansible_pull_state_dir` | `/var/lib/curiosity/ansible-pull` | Holds `applied-commit` and `poll-started-commit`. |

The poll does nothing while a run is in progress or holds
`/var/lock/ansible-pull.lock`. It starts one run per commit
(`poll-started-commit`): when that run fails, the next commit or the 02:00 run
retries, so a broken commit never restarts a full converge every poll. A
reviewed local checkout (local changes, or commits the branch does not
contain) is left to the 02:00 run. The update ring holds: `canary` converges
at once, `early` and `general` wait until the commit is
`workstation_update_ring_min_age_seconds` old. An unreadable remote or a failed
fetch fails `ansible-pull-poll.service`, so it shows in `systemctl --failed`
and the journal instead of passing silently.

### Pulling a private catalog

A failed fetch now fails the full run too (catalog#116): the wrapper never
re-applies the old checkout silently, so a host whose credential broke shows in
`systemctl --failed` instead of drifting for days. Set
`workstation_ansible_pull_force_on_update_failure: true` on a host that must keep running
its known-good checkout while the remote is unreachable.

For a private `workstation_ansible_pull_repo`, the site's bootstrap writes the deploy
credential from its secret manager into a root-only git-credential-store file
and sets `workstation_ansible_pull_credentials_file` to its path. The role only checks
that the file exists, is owned by root and has mode `0600` or `0400`; it never
reads, writes or logs it. The wrapper clears every inherited credential helper
for the catalog URL and reads the file through a helper that answers only
`get`, so a 401 can no longer erase the line the way a host-wide `store`
helper did. A URL with embedded credentials is refused.

| Variable | Default | Meaning |
| --- | --- | --- |
| `workstation_ansible_pull_credentials_file` | `""` | Root-only credential-store file for a private catalog; empty uses git's own configuration. |
| `workstation_ansible_pull_force_on_update_failure` | `false` | `true` runs the existing checkout when the fetch fails, instead of failing the run. |

## Console tuning

`workstation_console_tuning_enabled` (default `false`) opts a large or mixed-size-display
workstation into a full-screen text console, a readable PSF bitmap font
(`workstation_console_tuning_font`), and softer console colours (`workstation_console_tuning_palette`).
It never edits the bootloader or kernel command line and is skipped in
containers and on workspace/kiosk profiles. See
[`docs/console-tuning.md`](console-tuning.md) for the cause, variables,
verification (`curiosity-console-status`), and the documented-only kernel
command-line option.

## Swap, zram and earlyoom

With `workstation_system_tuning_enabled` (default `true`, desktop profile) the role keeps
a `/swap.img` file of `workstation_swap_size_gb` (16), writes
`/etc/sysctl.d/99-workstation-tuning.conf` and runs `earlyoom`.

`workstation_zram_swap_enabled` (default `false`) adds a compressed swap device in RAM
through `systemd-zram-generator`, used before the swap file. It is started
at once; when the running device has another size it is recreated only while
it holds no pages (`files/curiosity-zram-converge`), otherwise the new size
applies at the next boot. `false` never removes a zram device set up by
other means.

| Variable | Default |
| --- | --- |
| `workstation_zram_swap_enabled` | `false` |
| `workstation_zram_swap_size_expression` | `min(ram / 2, 32768)` (zram-generator expression; `ram` is MemTotal in MiB; result in MiB) |
| `workstation_zram_swap_algorithm` | `zstd` |
| `workstation_zram_swap_priority` | `100` (the swap file is `-1`) |
| `workstation_vm_swappiness` | `100` with zram, else `10` |
| `workstation_vm_page_cluster` | `0` with zram (no swap-in readahead), else empty (kernel default, no line written) |
| `workstation_earlyoom_mem_percent` / `workstation_earlyoom_swap_percent` | `"8,4"` / `"15,8"` (SIGTERM,SIGKILL percent; a single number means SIGKILL at half) |
| `workstation_earlyoom_report_interval` | `300` (seconds between memory reports in the journal; `0` none) |
| `workstation_earlyoom_prefer_regex` | browsers and their helper processes |
| `workstation_earlyoom_avoid_regex` | agent sessions, terminals, the desktop session, media and streaming services |
| `workstation_browser_memory_cap_enabled` | `false` |
| `workstation_browser_memory_cap_slice` | `app-browser.slice` |
| `workstation_browser_memory_cap_browsers` | Brave, `MemoryHigh` 16G, `MemoryMax` 24G |

earlyoom acts only when both available memory and free swap are below their
levels; it then picks a browser before a session, a terminal or a live call.
A changed earlyoom setting restarts `earlyoom.service` only.
`workstation_browser_memory_cap_enabled` gives each `workstation_dev_users` account a
`~/.local/bin/<name>-capped` launcher (a systemd user scope with
`MemoryHigh`/`MemoryMax`) and a desktop entry override that starts it;
browsers routed by the [PIA tunnel](pia-tunnel.md) keep the tunnel's own cap
(`workstation_pia_tunnel_app_definitions`). [Memory resilience](memory-resilience.md) has
the reasoning, every regex name and how to check a host.

## /tmp hygiene

`workstation_tmp_hygiene_enabled` (default `false`, because it deletes files) gives `/tmp`
an age-based cleanup through a `/etc/tmpfiles.d` drop-in that the native
`systemd-tmpfiles-clean.timer` already runs daily, plus an hourly
`curiosity-tmp-pressure` timer that runs the same cleanup early when the
tmpfs holding `/tmp` is nearly full. Variables:

| Variable | Default |
| --- | --- |
| `workstation_tmp_hygiene_enabled` | `false` |
| `workstation_tmp_hygiene_max_age` | `3d` |
| `workstation_tmp_hygiene_pressure_enabled` | `true` |
| `workstation_tmp_hygiene_pressure_threshold` | `85` |
| `workstation_tmp_hygiene_pressure_user_enabled` / `workstation_tmp_hygiene_pressure_user_threshold` / `workstation_tmp_hygiene_user_quota_percent` | `true` / `85` / `80` (on a `usrquota` tmpfs, also act when one user has used 85% of its quota of 80% of the tmpfs) |
| `workstation_tmp_hygiene_pressure_age` | `1d` (empty: warn only, no second pass) |
| `workstation_tmp_hygiene_pressure_interval` | `1h` |
| `workstation_tmp_hygiene_exclusions` / `workstation_tmp_hygiene_extra_exclusions` | live-session paths / `[]` |
| `workstation_tmp_hygiene_short_age_paths` / `workstation_tmp_hygiene_short_age` | `[/tmp/scoped_dir*]` / `6h` (hourly short-age pass for Chromium's leaked extension unpack folders) |

It is skipped on the `workspace` profile and in containers. See
[`docs/tmp-hygiene.md`](tmp-hygiene.md) for the design, safety properties, and
how to retire a hand-installed cleaner.

## Agent CPU policy

`workstation_agent_cpu_policy_enabled` (default `false`) bounds the aggregate CPU of coding
agents and IDE processes with a systemd user slice (`curiosity-agents.slice`,
`CPUQuota` plus a lowered `CPUWeight`) and a launcher, `curiosity-agent-run`, so
concurrent sessions cannot starve DNS, networking and the desktop. The quota is
derived from the CPU count (`workstation_agent_cpu_policy_quota: auto`) or set explicitly.
Variables: `workstation_agent_cpu_policy_quota`, `workstation_agent_cpu_policy_share_percent` (`75`),
`workstation_agent_cpu_policy_reserve_cpus` (`1`), `workstation_agent_cpu_policy_split_across_users`
(`true`), `workstation_agent_cpu_policy_min_quota_percent` (`50`), `workstation_agent_cpu_policy_weight`
(`50`), `workstation_agent_cpu_policy_wrapped_commands` (`[claude]`). It is skipped on the
`workspace` profile and in containers, and `false` removes everything it
installed. See [`docs/agent-cpu-policy.md`](agent-cpu-policy.md) for sizing,
escape hatches, failure modes, safe disable and the before/after measurement.

## hhtest test-bed account

A hardware profile with `hhtest_host` creates an unprivileged, resource-capped
test-bed account on that one host. See [`docs/hhtest.md`](hhtest.md).

## Free Ubuntu-Pro equivalents (pro-mimic)

The `pro-mimic` plane (tags `pro-mimic, security`, `tasks/pro-mimic.yml`)
converges free Pro-equivalent posture on every pull without attaching
machines to Ubuntu Pro (`workstation_ubuntu_pro_token` stays empty). It is report-only
by default: automatic reboots stay disabled, CIS content stays
scan/report-only (`workstation_pro_mimic_cis_remediate: false`), and no livepatch DIY is
attempted — pending reboots surface via MOTD and
`/var/lib/curiosity/ansible-pull-status.json` instead.

```yaml
---
# Fleet laptop posture: GUI starts only on explicit request.
workstation_display_manager_mode: ondemand
# Restart services automatically after library upgrades (default true).
workstation_pro_mimic_needrestart_auto: true
# Never auto-restart these services, e.g. ['^docker$', '^libvirtd$'].
workstation_pro_mimic_needrestart_blacklist: []
# Allow password SSH logins (default false keeps key-only hardening).
workstation_pro_mimic_ssh_password_auth: false
```

Per-host values like `workstation_display_manager_mode` belong in the machine-local
`/etc/ansible/local-vars.yml` (or host/group vars), never in the role
defaults. Run a focused convergence with
`ansible-playbook playbooks/site.yml --tags pro-mimic`.

## User dotfiles

`workstation_user_dotfiles_repo` (default empty) makes chezmoi own the user's `$HOME`
files. `workstation_user_dotfiles_apply` (catalog#151) says how:

| Value | What the role runs |
| --- | --- |
| `force` (default) | `chezmoi init --apply --force` once, then `chezmoi update --force` and `chezmoi apply --force` every run: the repo wins over every local edit. |
| `review` | `chezmoi init` (no apply) when the source is missing, then `workstation_user_dotfiles_review_argv` as the user. The repo's own gate pulls, applies what cannot overwrite an owner edit and reports the rest; the role never runs chezmoi `--force` and leaves `.profile` to the gate. |

`workstation_user_dotfiles_review_argv` is an argv list starting with an absolute path,
for example `["{{ workstation_dev_user_home }}/.local/bin/dotfiles-review", "sync"]`. The gate owns its
own locking and reporting.

When the user already has a chezmoi source (`~/.local/share/chezmoi/.git`),
with or without `workstation_user_dotfiles_repo`, the role skips the shell RC fallback
(`.bashrc`, `.zshrc`, `.bash_aliases`) and the hyper-workspace `.tmux.conf`
block, so those files stay as the user's source renders them.
