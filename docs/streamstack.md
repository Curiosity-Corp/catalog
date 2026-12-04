# StreamStack: call and stream studio

StreamStack turns a desktop workstation into a repeatable studio for Microsoft
Teams, Zoom and streams. It sets up a DSLR, an HDMI capture card and a
USB microphone the same way on every machine, and gives you one command to check
picture and sound before you go live.

```text
Canon EOS (USB live view) --streamstack-canon--> /dev/video42  "Canon EOS 50D"
Elgato Cam Link 4K (HDMI) ---------------------> /dev/streamstack/camlink
     both --> native video engine (grade, LUT, framing, blur on the GPU) --> /dev/video43 "StreamStack Camera"
Elgato Wave / any mic --> PipeWire voice chain (gate, denoise, EQ, limiter) --> "StreamStack Mic"
```

In Teams and Zoom, pick **StreamStack Camera** and **StreamStack Mic** (the role
also makes StreamStack Mic the default microphone of the studio account, so an
app that records from "default" gets the processed voice). There is no OBS
Studio and no Easy Effects: StreamStack makes both itself.

## Where it lives

The application (the `streamstack` command, the Console, the panel menu, auto mode, the
voice presets, native video engine and voice chain) is its own project, StreamStack, with its own
tests and releases. This role vendors a release tag at
[`roles/developer_workstation/files/streamstack`](../roles/developer_workstation/files/streamstack/README.md)
as a squashed `git subtree` and wires it into the host:

| The role does | The app does |
| --- | --- |
| apt packages, the v4l2loopback module and its two nodes, udev access, `/etc/streamstack/streamstack.env` from role variables, the install under `/usr/local`, user units (the headless Console, lights, auto mode), autostart entries, per-user seeding, removal of OBS Studio and Easy Effects | everything a user runs: the Console, doctor, studio, previews, voice presets, auto mode, the panel menu |

To move to a newer StreamStack release:

```bash
git subtree pull --prefix roles/developer_workstation/files/streamstack \
  <streamstack repository> vX.Y.Z --squash
```

The vendored copy is held at 0.0.32, the last release with the Python app and
the `packaging/bin` launchers this install runs. 0.0.33 and later are Rust-only
and come through the signed apt repository instead (`workstation_streamstack_source: apt`,
catalog#183). This hold expires on 2027-02-28 or when catalog#183 retires the
vendored install, whichever comes first.

## Enable it

`deskmeet-b760` opts in through its hardware profile. Any other desktop opts in
with a host-local variable in `/etc/ansible/local-vars.yml`:

```yaml
workstation_streamstack_enabled: true
```

The next `ansible-pull` run (or `ansible-playbook --tags streamstack`)
installs:

| Piece | Purpose |
| --- | --- |
| `zam-plugins` | the voice chain's gate, de-esser, compressor and limiter |
| qpwgraph, pavucontrol | see and patch PipeWire routing; per-app levels |
| v4l-utils, qv4l2, guvcview | camera formats and UVC controls (exposure, white balance) |
| gphoto2, ffmpeg | Canon live view bridge, `ffplay` previews |
| StreamStack | `/usr/local/lib/streamstack`, with `streamstack`, `streamstack-auto`, `streamstack-console` and `streamstack-tray` in `/usr/local/bin` |
| `streamstack-console.service` | a user service that runs the Console without a window for the accounts in `workstation_streamstack_console_users` (default `[mrh]`): it hosts the native video engine, the only writer of `/dev/video43`, and starts the voice chain, so both exist at login |
| `streamstack-camera-publish.service` | a one-shot user service after the Console: `streamstack camera-publish` restarts WirePlumber once so PipeWire (Firefox, the camera portal) lists StreamStack Camera, which WirePlumber probed at boot before anything fed it; it never runs while an app holds the camera or captures audio |
| `curiosity-streamstack-console-restart` | the call-safe Console restart (catalog#137). When a catalog run replaces the StreamStack package it restarts `streamstack-console.service` at once if no call is on. A call is on when a call app (Teams, Zoom, Edge, Chrome, Brave, Firefox and the rest StreamStack's `callstate` knows) holds the camera or captures the microphone, or when that cannot be read. During a call the run defers instead: it writes `$XDG_RUNTIME_DIR/streamstack/console-restart-pending`, starts the user timer `curiosity-streamstack-console-restart.timer`, and reports the deferral. Once a minute the timer checks again, restarts the Console once two looks a few seconds apart find no call, then removes the marker and stops itself. Read the decisions with `journalctl --user -t curiosity-streamstack-console-restart`. A new login starts the new Console anyway. |

A host that still has OBS Studio, Easy Effects or the obs-backgroundremoval
plugin from an earlier role release gets them removed (`workstation_streamstack_retired_packages`,
packages only: users' own settings stay in their homes) and the Easy Effects
autostart entry deleted; the role stops a running Easy Effects only after the
Console has started the voice chain. Run it between calls: the program camera
and the microphone are re-created.
Two v4l2loopback devices are created with `exclusive_caps=1` (brought up
by `/usr/local/sbin/curiosity-streamstack-loopback`, at boot through
`curiosity-streamstack-loopback.service`); Chromium-based
browsers (Teams on the web, the Teams PWA) list a loopback camera only with
that flag and only while something is feeding it.

### Renaming the raw camera (StreamStack #198)

The raw camera node (`video42`, the Canon bridge's output and the engine's input) used to be called "Canon EOS 50D", and
Firefox and Chromium listed it next to StreamStack Camera. Firefox and Chromium list any fed capture node whatever its
name, so the role names it for what it is: `workstation_streamstack_camera_card_label` (default `StreamStack RAW - not for calls`,
31 characters at most) goes into `/etc/modprobe.d/curiosity-streamstack-v4l2loopback.conf`. `workstation_streamstack_camera_label`
(`Canon EOS 50D`) stays the camera's name inside StreamStack.

A card name only changes when v4l2loopback reloads, and **the role never reloads it**. A catalog run calls the bring-up
with `--no-reload`: it writes the options file, loads an absent module, adds missing nodes, and prints `pending` for a
node whose live name differs from the file ("takes effect at the next planned reload"; `streamstack doctor` shows the same
as `hw-loopback-pending`). Only boot (no flag, nothing open) loads the new names by itself. To apply it earlier, a person
runs this in a planned window:

1. No call is active: `streamstack doctor` shows no app on StreamStack Camera or the mic and none on the raw camera, and
   `fuser -v /dev/video42 /dev/video43` prints nothing.
2. Stop the Console and the Canon bridge: `systemctl --user stop streamstack-console.service streamstack-canon.service`.
3. `sudo modprobe -r v4l2loopback && sudo modprobe v4l2loopback` (if the module is in use, go back to step 1; never force it).
4. `systemctl --user start streamstack-canon.service streamstack-console.service`.
5. Verify: `cat /sys/class/video4linux/video42/name` prints `StreamStack RAW - not for calls`, `video43/name` prints
   `StreamStack Camera`, `streamstack doctor` has no `hw-loopback-pending`, and the raw feed reads
   `StreamStack RAW - not for calls` in a browser's camera menu.

The same steps, with the evidence for what hides a node, are in StreamStack's `docs/camera-delivery.md`.

Role variables map onto the app's settings file: `workstation_streamstack_microphone` is
`STREAMSTACK_MICROPHONE`, `workstation_streamstack_auto_backend` is
`STREAMSTACK_AUTO_BACKEND`, and so on (see the app README's Configuration
table). Users can override any of them in
`~/.config/streamstack/streamstack.env`.

## Install from the apt repository

By default the role installs the vendored release above (`workstation_streamstack_source: vendored`), and
a host that sets nothing else is converged exactly as before. A host can instead take the native
StreamStack build from StreamStack's signed apt repository (catalog#183): one `host_vars` line,
`workstation_streamstack_source: apt`, plus the GitLab host that serves the repository.

```yaml
workstation_streamstack_source: apt
workstation_streamstack_apt_gitlab_host: <gitlab host>
# workstation_streamstack_apt_release: "0.0.33"   # the default; the package is pinned to it
```

The repository is a flat apt repository in the StreamStack project's GitLab Generic Package
Registry (`workstation_streamstack_apt_project_id`, default `2122`; `workstation_streamstack_apt_repo_url` builds the URL),
readable only with a read-only deploy token (`read_package_registry`). Give each host the token
once, before its first apt run, as an operator logged in to Azure:

```bash
scripts/bootstrap-streamstack-apt.sh --host <gitlab host> --vault <key vault> \
    --secret streamstack-apt-pull-deploy-token
```

It reads the Key Vault secret (value `<username>:<token>`) through a pipe and writes one
`machine` entry scoped to the project's registry path to `/etc/apt/auth.conf.d/streamstack.conf`,
root:root 0600, atomically. It never prints the token, and running it again rewrites the same file
(a rotated token replaces the old one). The role never creates or reads that file: the run stops
with a pointer to the script while it is missing, not owned by root or not 0600.

On an apt host the role:

| Step | What |
| --- | --- |
| signing key | copies `files/streamstack-apt-public.gpg` to `/etc/apt/keyrings/streamstack.gpg` (`workstation_streamstack_apt_keyring`); `tests/test_streamstack_apt.py` proves it is StreamStack's `packaging/apt-public.asc`, one primary key, fingerprint `F3AA4E82E815D695089DB4D2456BDF83CAB0C1E8` (`packaging/apt-public.fingerprint`) |
| source | `/etc/apt/sources.list.d/streamstack.list`, `deb [signed-by=/etc/apt/keyrings/streamstack.gpg] <repository> ./` |
| package | `apt install streamstack=<workstation_streamstack_apt_release>` (downgrades allowed, so the pin wins); the cache is refreshed only when the version is unknown or the source or key changed |
| vendored install | removes `/usr/local/lib/streamstack`, every `/usr/local/bin/streamstack*` launcher and the vendored icons |
| package files | installs no udev rule, modules-load file, WirePlumber drop-in, packaged user unit (audio chain, auto, lights, Canon), icon, menu or panel entry of its own: the package ships them. The role removes the copies the vendored release left in `/etc/systemd/user` and the vendored WirePlumber drop-ins (once, before the package first installs, so dpkg puts its own conffile in place), and masks the package's `/usr/lib/modprobe.d/streamstack-v4l2loopback.conf` with an empty file of the same name in `/etc/modprobe.d` so the role's loopback options stay the only ones |
| kept | the loopback nodes and options, udev access, `/etc/streamstack/streamstack.env`, the Console, camera publish and deck user units (pointing at `/usr/bin/streamstack`), the Canon bridge, auto mode and lights links (now to `/usr/lib/systemd/user`), the panel icon autostart (a link to the package's entry) and per-user seeding |
| restart | once, when this run installed or changed the package, the call-safe Console restart below |

The call-safe restart keeps its decisions (catalog#137) but asks the running Console whether a
call is on: the native build has no Python package to import. It reads the port and token of the
Console's local API from `$XDG_RUNTIME_DIR/streamstack-console.json` and asks `GET /api/state` on
127.0.0.1 for its `call` section, StreamStack's own call detection. Anything but a clear "no call"
(the Console not answering, no call watch yet, the audio server or `/proc` unreadable) defers, as a
call does. The vendored Console serves the same section, so the first restart after the switch is
call-safe too.

Moving a host back to `vendored` reinstalls the vendored release, but the package stays installed
until it is removed (`apt remove streamstack`) and `/usr/bin` comes first on `PATH`; remove the
package and the files above first.

## Daily use

### The Console

**StreamStack** in the application menu (`streamstack-console`) opens the
Console: a visual control surface with the live picture, faders, meters, scene
and preset pads, and pages for Camera, Audio, Auto and System. Its **Compact
window** action (`streamstack-console --mini`) is a small strip to keep beside
a call. It opens as a Chrome or Edge app window, falling back to the default
browser, and listens only on `127.0.0.1` with a per-launch token. See the app
README for the pages and shortcuts.

### From the panel

The entry's **Panel menu** action (`streamstack-tray --menu`) opens the older
studio menu at the pointer: what calls receive right now, Start/Stop studio,
voice presets and effect bypass, mic check, previews of every live camera in
every mode it offers, shortcuts to qpwgraph, pavucontrol and
qv4l2, the doctor and the Teams/Zoom settings.

For a panel button, show `streamstack status --icon` and open the Console on
click (the menu on a right click). It prints a camera icon (red dot: graded camera live, green: raw camera,
amber: needs attention, grey: off) and the details for the tooltip;
`streamstack status --short` gives the same as text. In tint2:

```ini
# add one more E to panel_items
execp = new
execp_command = streamstack status --icon
execp_interval = 3
execp_has_icon = 1
execp_icon_w = 22
execp_icon_h = 22
execp_lclick_command = streamstack-console
execp_rclick_command = streamstack-tray --menu
execp_mclick_command = streamstack preview canon
```

`workstation_streamstack_tray_autostart: true` also starts it as a system tray icon (red:
graded camera live, green: raw camera, amber: needs attention). It is off by
default because some tint2 builds crash when a GTK status icon docks.

### From a terminal

```bash
streamstack studio          # voice chain + Canon bridge (the Console runs the video engine)
streamstack doctor          # every device, its format, and what to pick in the call app
streamstack preview canon   # raw Canon feed (also: camlink, program); --grid for thirds
streamstack cameras         # every live camera and every mode it offers
streamstack preview /dev/video0 --mode '1920x1080@30 MJPG'
streamstack stop            # stop the Canon bridge: calls use the raw camera
streamstack mic-check --raw # hear the raw mic, then the processed voice
streamstack voice           # list voice presets; `streamstack voice "StreamStack Voice Warm"`
streamstack call-settings   # the Teams and Zoom toggles that match this rig
```

### Voice presets

All presets share one chain, so bass, treble and pitch are always one slider
away on the Console's Audio page (EQ band 0 is bass, band 3 is air).

| Preset | Character |
| --- | --- |
| StreamStack Voice | default broadcast voice |
| StreamStack Voice Warm | more low end for thin rooms or mics |
| StreamStack Voice Bright | more presence and air for dark mics |
| StreamStack Voice Deep | pitch down 2 semitones, extra body |
| StreamStack Voice Minimal | only high-pass, gentle compression and the limiter |

Set the preset every session starts with through `workstation_streamstack_voice_preset`.
Your own tweaks are never overwritten by the role; the first `streamstack setup`
imports an Easy Effects voice preset you had saved, and `streamstack setup --force`
restores the shipped defaults.

### Lighting and colour

The native engine grades the camera on the GPU (brightness, contrast,
saturation, gamma, warmth, sharpening, a LUT) and optionally blurs the
background through OpenVINO; the Console's Camera page drives it live. Grade
there, not in the call app, so Teams and Zoom both receive the same picture.

Get it right in camera first:

- Expose for the face: in live view keep skin just below clipping; lock
  exposure (M mode, fixed ISO) so the image does not breathe between shots.
- Set a fixed white balance (Kelvin) that matches your lights; auto white
  balance drifts as you move.
- Key light 30–45° off-axis and slightly above eye level, fill on the other
  side at about half power, and a separation light behind you.
- Frame on the thirds (`streamstack preview canon --grid`), eyes on the upper
  line, a little headroom.

## Auto mode: auto-cinematographer and auto-audio

Auto mode keeps the picture and the voice right while a call or stream runs.
It is off until each person turns it on, from the panel menu
(**Auto-cinematographer and auto-audio (Claude)**) or a terminal:

```bash
streamstack auto check      # Claude and microphone ready?
streamstack auto on         # start it (the streamstack-auto user service)
streamstack auto once --dry-run   # what Claude would change, nothing applied
streamstack auto status     # on/off and the recent changes
streamstack auto reset      # undo its changes to the look, mic gain and voice preset
streamstack auto off
```

A local loop keeps exposure (metering the face once Claude has found it) and
microphone gain right every `workstation_streamstack_auto_interval` seconds; every
`workstation_streamstack_auto_ai_interval` seconds one still of the graded camera (never
audio) and the measured statistics go to Claude, whose bounded,
schema-validated proposal is ramped in. The default `claude-cli` backend runs
the signed-in Claude Code CLI restricted to reading that one still, so passes
use the person's Claude subscription; `api` uses `ANTHROPIC_API_KEY` from a
mode-600 `~/.config/streamstack/auto.env`; `local` never calls Claude.
`workstation_streamstack_auto_autostart: true` starts it at every login.

The limits, what leaves the host and the backends are documented in the app's
[docs/auto-mode.md](../roles/developer_workstation/files/streamstack/docs/auto-mode.md).

## Lights: camera follow and the daylight schedule

`streamstack-lights.service` (a user service in `/etc/systemd/user`) switches
the Litra lights on while any app uses the camera, off after a grace period,
and sets brightness and colour temperature by time of day. It starts at every
desktop login while `workstation_streamstack_lights_autostart` is true (the default); each
person tunes it on the Console's Lighting page, and only the person at the
active seat can reach the light. See the app's
[docs/lighting.md](../roles/developer_workstation/files/streamstack/docs/lighting.md).

The schedule follows the sun at the property. Without coordinates it takes the
city of the system time zone, so set `workstation_timezone` per host (the
properties run on `America/New_York`); a host left on UTC schedules the lights
for Greenwich. For the exact sunrise and sunset, also set where the property is
(host_vars or a host-local override):

```yaml
workstation_streamstack_property: "Main office"
workstation_streamstack_latitude: "40.7128"    # decimal degrees, north positive
workstation_streamstack_longitude: "-74.0060"  # decimal degrees, east positive
```

## Laptops: graded or raw

The graded **StreamStack Camera** is the native engine's picture: it grades on
the GPU, then copies every frame back to the CPU for the virtual camera, while
the browser encodes the call. On a dual-core laptop without a discrete GPU that
can make the fan, the call and the picture stutter under load.

- For everyday calls on a laptop, stop the studio and pick the raw camera
  (for example **Canon EOS 50D Webcam**). Grade in camera instead: Picture
  Style, Kelvin white balance and fixed exposure cost nothing.
- Keep the studio for calls that need a LUT, framing or background blur.
- Match the engine's canvas to the camera instead of upscaling, for example
  `workstation_streamstack_width: 1280`, `workstation_streamstack_height: 720`, `workstation_streamstack_fps: 20`
  for a 720p20 PTP feed.
- Each stage is also one more thing that can stop mid-call: if the Console
  exits, the StreamStack Camera disappears from Teams (the user service restarts it). The raw camera has fewer moving
  parts.

### HDMI capture instead of USB live view

The Cam Link 4K delivers uncompressed frames from the camera's HDMI output, so
there is no decode or scale on the CPU (the USB live-view bridge decodes
MJPEG). The call app reads the Cam Link directly. The camera needs a clean
HDMI output (no overlays) and mains power for long calls. Through a USB 2 port
or hub the Cam Link cannot carry 1080p.

## Teams and Zoom

The Console service runs from login, so the virtual camera and microphone
exist before the browser enumerates devices. On a host without it, start
`streamstack console` (and `streamstack studio`) **before** joining.

**Teams**: Settings → Devices: camera StreamStack Camera, microphone StreamStack
Mic, speaker your headphones, noise suppression Low. Do not use Teams
background effects; the picture is already graded.

**Zoom**: Video: camera StreamStack Camera, HD on, Adjust for low light and Touch up
off. Audio: microphone StreamStack Mic, Automatically adjust microphone volume
off, background noise suppression Low (or Original sound for musicians).

Use headphones to stop echo, and make a test call (Teams "Make a test call",
zoom.us/test) before anything important.

## Canon bridge

`workstation_streamstack_canon_bridge: gphoto2` (default) streams live view through
`gphoto2 --capture-movie | ffmpeg`, cropped to 16:9 at the configured size and
frame rate. Set `workstation_streamstack_canon_bridge: command` and
`workstation_streamstack_canon_bridge_command` to use another tool (for example a PTP tool
that also controls exposure); it runs with `STREAMSTACK_CAMERA_DEVICE` set.
`workstation_streamstack_canon_bridge: none` is for HDMI-only cameras through the Cam
Link.

### A camera another tool already owns

Some hosts already have a service that owns the Canon (its own
`/etc/modprobe.d` v4l2loopback options and a PTP or HDMI bridge feeding the
node). Adopt that camera instead of replacing it:

```yaml
workstation_streamstack_enabled: true
workstation_streamstack_camera_external: true
workstation_streamstack_camera_video_nr: 10              # the node that tool feeds
workstation_streamstack_camera_label: Canon EOS 50D Webcam
```

StreamStack then writes no module options (and removes its own), never
reloads the module, runs no Canon bridge, and only adds its program node
(`video43`) next to the existing one at run time and at boot. The native engine
reads the adopted node like any other camera.

The bridge is the `streamstack-canon` user service. `streamstack studio`
starts it; set `workstation_streamstack_canon_bridge_autostart: true` to start it at
login.

## AI helper dependencies

StreamStack's auto-framing, background blur (the OpenVINO runtime) and DeepFilterNet voice option need packages it never installs
itself. The role installs them as two optional groups; without them StreamStack
works as before and says what is missing (`streamstack doctor`, the Console
System page).

| Group | Variable (default) | Tag | What it installs |
|---|---|---|---|
| Auto-framing and blur | `workstation_streamstack_framing_enabled` (`true`) | `streamstack-framing` | `python3-numpy`, `python3-opencv`, `python3-packaging`, `python3-pip`; the OpenVINO runtime and `openvino-telemetry` from pinned, checksummed wheels installed with `pip --target /usr/local/lib/streamstack` (the one directory the isolated `python3 -I` launcher adds; Ubuntu has no OpenVINO package and PEP 668 blocks system pip); and, per user in `workstation_dev_users`, the YuNet face model in `~/.local/share/streamstack/models/` (commit-pinned URL, sha256 checked, the same file `streamstack framing --fetch` verifies). |
| Noise remover | `workstation_streamstack_deepfilter_enabled` (`true`) | `streamstack-deepfilter` | `libdeep_filter_ladspa.so` from [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet) (MIT or Apache-2.0), the upstream x86_64 release asset pinned by version and sha256 (`streamstack_deepfilter_*`), installed to `/usr/local/lib/ladspa/`, one of the directories the voice chain searches; Ubuntu does not ship it. The release is recorded in `/usr/local/share/streamstack/libdeep_filter_ladspa.release`; a newer or unrecorded library is left alone. Nothing is restarted: the voice chain loads the library when it starts. |

The Intel GPU compute runtime (`intel-opencl-icd`, `libze-intel-gpu1`,
`libze1`, `libigdgmm12`, `ocl-icd-libopencl1`) is installed, and the desktop
users join the `render` group, only when an Intel GPU is present
(`/sys/class/drm/card*/device/vendor` is `0x8086`). Other hosts run face
detection on the CPU (2 to 5 ms per frame); OpenVINO picks `GPU.0` itself where
it exists. The OpenVINO wheel matches the system Python (`cp314`, x86_64); on
another interpreter the role prints a notice and skips it, and StreamStack
falls back to OpenCV's DNN on the CPU until `streamstack_openvino_*` is bumped.

Nothing is restarted: a new `render`
group applies at the next login. To check a host (read-only):

```
cat /usr/local/share/streamstack/libdeep_filter_ladspa.release; nm -D /usr/local/lib/ladspa/libdeep_filter_ladspa.so | grep ladspa_descriptor
/usr/bin/python3 -I -c "import sys; sys.path.insert(0,'/usr/local/lib/streamstack'); import openvino, numpy, cv2; print(openvino.Core().available_devices)"
streamstack doctor
```

To bump a pinned artifact, change its version, URL and sha256 together
(`streamstack_openvino_*`, `streamstack_deepfilter_*`); the role
re-downloads, verifies the checksum, and replaces the old version.

## Low latency

`workstation_streamstack_low_latency` (default `true` on StreamStack hosts) applies
`tasks/streamstack-low-latency.yml`. Every rule matches by USB id, PipeWire
node name or detected GPU, so a property with a Focusrite Scarlett 2i2 instead
of the Wave XLR, or without the Arc card, gets only what applies and nothing
fails when a device is absent. Nothing is restarted by the role: PipeWire and
WirePlumber pick the files up the next time they start (log out and in, or
`systemctl --user restart pipewire wireplumber pipewire-pulse` between calls).

Apply only this part: `ansible-playbook playbooks/site.yml --tags streamstack-low-latency`
(with the host's usual `-e workstation_profile=desktop -e workstation_hardware_profile=...`).

### Audio clock and interface

| Setting | Value | Why |
| --- | --- | --- |
| `default.clock.rate` / `allowed-rates` | 48000 | every StreamStack device runs 48 kHz natively, so there is never a resample |
| `default.clock.quantum` | 256 (5.3 ms, was 1024 = 21 ms) | USB audio moves in 1 ms (full-speed) or 125 us (high-speed) packets and the two-period ALSA buffer needs a few packets of slack to stay free of xruns; Easy Effects' RNNoise works on 10 ms (480 sample) frames and buffers internally below that size whatever the quantum |
| `default.clock.min-quantum` | 128 (2.7 ms) | a client may ask for it with `PIPEWIRE_QUANTUM=128/48000` |
| `default.clock.max-quantum` | 1024 (was 2048) | one greedy client can no longer drag the graph back to 43 ms |
| `pulse.default.req` / `pulse.min.req` | 256/48000, 128/48000 | the browser, Teams and Zoom speak the PulseAudio protocol |
| `api.alsa.period-size` / `api.alsa.headroom` | 128 / 64 frames | pinned on the audio interface only (Focusrite and Elgato Wave XLR nodes) |
| `session.suspend-timeout-seconds`, `node.pause-on-idle` | 0, false | the interface never suspends when idle, so a call never starts with a wake-up dropout |

Files: `/etc/pipewire/pipewire.conf.d/50-curiosity-streamstack-low-latency.conf`,
`/etc/pipewire/pipewire-pulse.conf.d/50-...conf` and
`/etc/wireplumber/wireplumber.conf.d/50-curiosity-streamstack-alsa.conf`.
Override with `workstation_streamstack_audio_rate`, `_quantum`, `_min_quantum`,
`_max_quantum`, `_period_size`, `_headroom` and `_node_patterns` (anchored
regexes on the node name), or with a later-sorting drop-in of your own. If a
property hears crackles, raise `workstation_streamstack_audio_headroom` first, then the
quantum; verify with `pw-top` (ERR column) or `pw-metadata -n settings`.

### One WirePlumber per studio card

Every logged-in user runs their own PipeWire and WirePlumber. When two of them
see the same USB audio card (the Wave XLR, a Focusrite, the Cam Link's audio),
both probe it at once, and the ACP duplex probe can fail: the card then comes
up with output profiles only and a call has no microphone (dm313red,
2026-10-27, after boot and after a replug, with `mrh` on the seat and
`seantech` in a seatless manager session). A WirePlumber restart while nobody
else holds the card brings the duplex profile back, but only until the next
boot or replug.

WirePlumber 0.5 has no seat or logind switch for the ALSA monitor (only the
bluez monitor has `monitor.bluez.seat-monitoring`; checked in
`/usr/share/wireplumber/wireplumber.conf`), so the role switches the device
monitors off for the other users instead (StreamStack #127, ADR 0007; owner
decision 2026-11-01). Every `workstation_dev_users` account that is not in
`workstation_streamstack_audio_owner_users` (default `mrh`) gets
`~/.config/wireplumber/wireplumber.conf.d/90-streamstack-seat-guest.conf`
(`workstation_streamstack_seat_guest_dropin`), which sets `hardware.audio`,
`hardware.video-capture`, `monitor.alsa`, `monitor.alsa-midi`, `monitor.v4l2`
and `monitor.libcamera` to `disabled` in the `main` profile. That user's
PipeWire and WirePlumber keep running (filter-chains, anything not on hardware)
but never open or reserve a sound card or a camera, including gear added later.
The owner's session and the system-wide tuning above are unchanged. The text is
the one `streamstack seat-policy script` prints, so the two converge.
Checked on WirePlumber 0.5.13 in a sandbox with no sound or video nodes: the
control config loaded `monitors/alsa.lua`, `alsa-midi.lua`, `v4l2/*` and
`libcamera/*`; with the drop-in only the bluez monitors loaded.

For each such user the role also writes a root-owned marker
`/etc/streamstack/seat-guarded.d/<user>` (`workstation_streamstack_seat_marker_dir`) with
the drop-in's name and checksum. `streamstack doctor` cannot read another
user's home, so it reads the marker to report the policy as satisfied, and
compares the marker's mtime with that user's WirePlumber start time to say
whether the WirePlumber still has to be restarted.

- `workstation_streamstack_audio_exclusive: false` removes the drop-ins and markers again.
- The retired per-card rule `50-curiosity-streamstack-exclusive-audio.conf` is
  removed from every account on each run.
- Accounts that are not on the host are skipped, and nothing is applied when no
  owner exists on the host, so a wrong owner name cannot silence every user.
- Takes effect at the excluded user's next WirePlumber start; the role restarts
  nothing, because a restart drops that user's streams and a call may be
  running. Restart it between calls: `sudo systemctl --user -M USER@ restart
  wireplumber`. The owner needs no restart.
- Verify: `fuser -v /dev/snd/controlC*` lists only the owner's processes, and
  `sudo ls -l /proc/$(pgrep -u USER wireplumber)/fd` shows no `/dev/snd/*` or
  `/dev/video*` for the other user's WirePlumber or PipeWire.

### WirePlumber drop-ins must be valid SPA-JSON

A backslash escape such as `\.` inside a WirePlumber string is a parse error,
and WirePlumber then ignores the whole file ("section 'monitor.alsa.rules' has
no value"): the period and keep-awake rules in
`50-curiosity-streamstack-alsa.conf` were silently not applied from at least
2026-10-24 to 2026-10-27. Write a literal dot as `[.]` in
`workstation_streamstack_audio_node_patterns`; the
role refuses patterns with a backslash or quote, and
`tests/test_streamstack_low_latency.py` renders both drop-ins and validates them
(with `spa-json-dump` from PipeWire when it is installed). Check a live host
with `journalctl --user -u wireplumber | grep wp-conf`, or
`spa-json-dump /etc/wireplumber/wireplumber.conf.d/50-curiosity-streamstack-alsa.conf`.

### Canon bridge restart policy

A user's `canonctl-ptp-webcam.service` (the Canon PTP bridge, shipped by the
canonctl repo) that failed three times inside its 120 s start limit just after
boot stayed dead for 2.5 days, so calls only saw the Cam Link. For every user
who has that unit, the role writes
`~/.config/systemd/user/canonctl-ptp-webcam.service.d/10-curiosity-resilience.conf`:
`StartLimitIntervalSec=0` plus `RestartSec=5`, `RestartSteps=5`,
`RestartMaxDelaySec=60`. `Restart=on-failure` is kept on purpose (not
`always`): a bridge stopped by hand or by SIGINT stays stopped, and an unplugged
camera costs at most one start attempt a minute. The running bridge is not
restarted; the drop-in applies at the next `systemctl --user daemon-reload` or
login. Switch off with `workstation_streamstack_canonctl_webcam_resilience: false`.

### Realtime

`rtkit` is installed and the `audio` group gets `rtprio 95`, `memlock
unlimited` and `nice -19` (`/etc/security/limits.d/95-curiosity-streamstack-realtime.conf`).
The `pipewire` package already ships the equivalent for the `pipewire` group.
Managed users (`workstation_dev_users`) that exist on the host join `audio`; the role never
creates an account. Group membership and limits apply at the next login.

### USB power

`/etc/udev/rules.d/60-curiosity-streamstack-usb-power.rules` writes
`power/control=on` (no autosuspend) for Focusrite `1235:*`, Elgato Wave XLR
`0fd9:007d`, Cam Link 4K `0fd9:0066` and Canon `04a9:*`, and the role writes
the same value to devices that are plugged in now. It replays no udev events,
so nothing rebinds or re-enumerates. Edit `workstation_streamstack_usb_no_autosuspend_ids`
to change the list.

### Intel Arc media stack

On a host with an Intel GPU the role keeps these current from the Ubuntu
archive (`workstation_streamstack_media_package_state: latest`; `present` stops upgrades):
`linux-firmware` (GuC/HuC), `intel-media-va-driver` (iHD), `libvpl2`,
`libmfx-gen1.2` (the oneVPL GPU runtime), `vainfo`, `intel-gpu-tools`,
`intel-opencl-icd` and `libze-intel-gpu1`. Set `workstation_streamstack_intel_media_non_free: true`
for `intel-media-va-driver-non-free` (HEVC encode, VC-1 decode; it replaces the
free build). Check with `vainfo` and `clinfo`. i915 stays the driver:
the `xe` module is installed on Ubuntu 26.04 but the Arc A380 is bound to
i915, and the role never switches, blacklists or force-probes either one
(switching also drops the patched-i915 PCON work). Intel ships newer media
and compute releases upstream than Ubuntu packages; the archive build is what
the role installs, and a newer one arrives with the next Ubuntu update.

### Scarlett, firmware and v4l2loopback

The Scarlett 2i2 mixer driver (`scarlett2`) is part of the kernel's
`snd-usb-audio`; the module exposes no Scarlett-specific option, so none is
set. `alsa-scarlett-gui` is installed by the hardware profile. Interface
firmware is deliberately not flashed by the role: use the *Firmware* section
of `alsa-scarlett-gui` (needs the Scarlett firmware files, which Ubuntu's
`linux-firmware` does not carry) at a time no call is planned.
v4l2loopback options (`devices=2 video_nr=42,43 exclusive_caps=1,1`) are owned
by `streamstack.yml` and untouched here; Ubuntu ships 0.15.3 (upstream tags
0.15.4).

### CPU and kernel

The desktop `performance_mode` hardware-profile flag already selects
power-profiles-daemon's `performance` profile (reversible with
`powerprofilesctl set balanced`); nothing more is added. The stock kernel is
`PREEMPT_DYNAMIC` with `PREEMPT_LAZY`, `HZ=1000` and `NO_HZ_FULL`, which is
already low latency. `workstation_streamstack_kernel_args: [threadirqs, preempt=full]`
opts in to extra arguments through
`/etc/default/grub.d/93-curiosity-streamstack.cfg` (appended to the existing
line, `update-grub` run, active after a reboot); an empty list removes the file.

Sources: PipeWire documentation (`pipewire.conf(5)`, `pipewire-pulse.conf(5)`,
`pipewire-props(7)`, the Config-ALSA and Performance-tuning wiki pages);
WirePlumber 0.5 `monitor.alsa.rules`; Intel `media-driver` (intel-media-26.3.5),
`compute-runtime` (26.35.39758.10) and `libvpl` (v2.17.0) releases; Geoffrey
Bennett's `alsa-scarlett-gui` (1.0beta9) and scarlett2 driver; the
v4l2loopback releases; Ubuntu 26.04 package archive.

## Removing the vendored subtree

The vendored StreamStack subtree at `roles/developer_workstation/files/streamstack` goes only when no host
installs from it. Its removal is one MR: the subtree, the readers listed below, and the `galaxy.yml`,
`THIRD_PARTY.md` and `REUSE.toml` lines for it, all in the same change. That MR also settles catalog#166
(the evidence screenshots) and catalog#170 (the demo cards): both files live in the subtree.

### The gate

Every host must be on apt before anything is deleted: `workstation_streamstack_source: apt` in its host
settings. The role default is `workstation_streamstack_source: vendored`, so a host that sets nothing still
fails the gate. Read each host back as catalog#210 did, from the host's own
`/etc/ansible/local-vars.yml` and the fleet inventory, and paste the output into the MR:

```bash
grep -n workstation_streamstack_source /etc/ansible/local-vars.yml   # host setting, if any
git grep -n workstation_streamstack_source origin/main -- inventory  # in the internal inventory repository
dpkg-query -W -f='${Version}\n' streamstack             # the apt build prints its version
ls /usr/local/lib/streamstack 2>/dev/null | head         # the vendored install prints nothing
```

The gate passes when every host reads `apt`, the package prints a version, and nothing is left under
`/usr/local/lib/streamstack`.

### Paths to delete

- `roles/developer_workstation/files/streamstack/`, the whole subtree.
- `roles/developer_workstation/files/streamstack-apt-public.gpg` stays. It sits outside the subtree and the
  apt path reads it.

### Readers to remove with it

Find them with `git grep -n -e 'files/streamstack' -e '"streamstack"' -- . ':!roles/developer_workstation/files/streamstack'`
and remove each one in the same MR:

- `roles/developer_workstation/tasks/streamstack-apt.yml`: the one-time task that removes the vendored
  WirePlumber drop-ins from `/etc/wireplumber`. The gate shows no host still has them, so the task goes.
- Every task in `roles/developer_workstation/tasks/streamstack.yml` that copies from the subtree, and the
  vendored clean-up that is dead once the gate passes.
- `.ansible-lint`: the exclude for the subtree path.
- `NOTICE`: the StreamStack attribution names the subtree path; point it at the StreamStack project.
- `ci/dependency-register.yml`: the StreamStack entry keeps its record, but its `source`, `licence_source`
  and evidence links point at the StreamStack project, not at the subtree README and LICENSE.

### Lines to remove

- `galaxy.yml`: the `build_ignore` line for `roles/developer_workstation/files/streamstack/docs/evidence`.
- `THIRD_PARTY.md`: the table rows for the subtree, its generated assets and its demo cards, and the bullet
  under "Left out of the built collection" that names `docs/evidence`.
- `REUSE.toml`: each `[[annotations]]` block whose path is under `roles/developer_workstation/files/streamstack/`
  (`git grep -n "files/streamstack/" -- REUSE.toml` lists them). Keep the block for `streamstack-apt-public.gpg`.

This page's "Where it lives" section and the vendored rows of its tables are rewritten in the same MR.

## Notes

- If `streamstack doctor` reports a loopback device with the wrong name,
  another `/etc/modprobe.d/*.conf` sets v4l2loopback options (the role warns
  about these). Remove that file and its service, then reboot.
- Only one account may feed `/dev/video43`. The Console service therefore runs
  for `workstation_streamstack_console_users` only (default `mrh`); a second logged-in
  account opens the raw camera or starts its own Console on demand.
- An open camera keeps the module loaded, so a changed device layout applies
  at the next reboot rather than in the middle of a call.
- Plug the Cam Link 4K straight into a USB 3 port; through a USB 2 hub it
  cannot carry 1080p.
