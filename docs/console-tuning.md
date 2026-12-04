# Console tuning for large and mixed-size displays

This opt-in task group (tags `console, display`, `tasks/console-tuning.yml`)
makes the Linux text console usable on a large or HiDPI monitor:

- the console fills the whole screen instead of one corner;
- the console uses a readable bitmap font;
- the default text colour can be softened.

It is **off by default** (`workstation_console_tuning_enabled: false`), so unrelated
machines are unchanged. It never edits the bootloader or kernel command line,
installs a kernel, or restarts the machine. (The separate `workstation_console_video` GRUB
drop-in for DeskMeet 8K is described below.)

## The problem

A 3840x2160 monitor is connected, but the text console only draws in the
top-left 1920x1080 area; the remaining three quarters of the screen are black.
Graphical sessions (X11/Wayland) are unaffected.

## Root cause

The kernel's DRM framebuffer-console emulation (`drm_fb_helper`, used by i915,
amdgpu, and others) allocates one framebuffer big enough for the **largest**
active display, but reports a *visible* size equal to the **smallest** enabled
output. The Linux console sizes its character grid from the visible size.

So a laptop with its lid closed but its internal 1920x1080 panel still lit,
plus an external 3840x2160 monitor, gives a console grid for 1920x1080 inside a
3840x2160 framebuffer. The monitor link itself is fine; it scans out the whole
framebuffer, and the console simply never draws outside its small grid.

You can see this with `FBIOGET_VSCREENINFO` on `/dev/fb0`: `xres` is smaller
than `xres_virtual`. The helper does exactly this check for you.

## What the role installs

When enabled on a Debian-family desktop or thin-client host (not in a
container, not on workspace/kiosk profiles):

| Item | Purpose |
| --- | --- |
| `/usr/local/sbin/curiosity-console-tuning` | Root-owned Python 3 helper (standard library only, no `fbset` needed) |
| `/usr/local/bin/curiosity-console-status` | Read-only diagnostics wrapper |
| `/etc/curiosity/console-tuning.conf` | Rendered configuration |
| `curiosity-console-tuning.service` | systemd oneshot, ordered after `console-setup` |
| `/etc/udev/rules.d/90-curiosity-console-tuning.rules` | Re-run when the KMS framebuffer appears and on display hotplug |

The helper grows `xres`/`yres` to the virtual size with `FBIOPUT_VSCREENINFO`
(the same effect as `fbset -fb /dev/fb0 -xres W -yres H`), loads the font on
each configured VT with `setfont -C /dev/ttyN`, and writes palette escapes
(`ESC ] P <index> <rrggbb>`) to each VT.

It exits 0 with one clear journal line, and changes nothing, when `/dev/fb0` is
absent, the system is a container, the framebuffer is not a DRM fbdev
emulation, the console is already full size, or a graphical session owns the
active VT. Early in boot the framebuffer is the firmware one, which the KMS
driver later replaces, so the service waits (bounded by
`workstation_console_tuning_wait_seconds`) and udev re-runs it when the real `fb0` appears.

## Variables

```yaml
---
workstation_console_tuning_enabled: true
# Optional: a PSF font file from /usr/share/consolefonts (or an absolute path).
workstation_console_tuning_font: Uni3-Terminus20x10.psf.gz
# Optional: soften the default foreground (7) and bright white (15).
workstation_console_tuning_palette:
  7: "857f7a"
  15: "b4afaa"
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `workstation_console_tuning_enabled` | `false` | Master switch |
| `workstation_console_tuning_fill_framebuffer` | `true` | Grow the visible size to the virtual size |
| `workstation_console_tuning_font` | `""` | PSF font file name or absolute path; empty leaves the font alone |
| `workstation_console_tuning_palette` | `{}` | Index 0-15 to `rrggbb`; empty leaves colours alone |
| `workstation_console_tuning_ttys` | `[1, 2, 3, 4, 5, 6]` | VTs that receive the font and palette |
| `workstation_console_tuning_wait_seconds` | `15` | Upper bound for the early-framebuffer wait |
| `workstation_console_tuning_settle_seconds` | `2` | Short delay before reading `fb0` |
| `workstation_console_tuning_manage_console_setup` | `false` | Also write `FONT=` to `/etc/default/console-setup` |
| `workstation_console_tuning_install_packages` | `true` | Install `kbd`, `console-setup`, `python3` |
| `workstation_console_tuning_extra_packages` | `[]` | For example `[fonts-spleen]` |
| `workstation_console_tuning_apply_now` | `true` | Run the helper when its files change |

### Choosing a font

The kernel accepts only PSF bitmap fonts with exactly 256 or 512 glyphs, and
glyph `0x20` must be blank. The cell size changes the console grid
(3840x2160 with 10x20 cells gives 384x108 characters).

- Outline fonts rasterized to one bit (for example JetBrains Mono at 12x24)
  look uneven on a text console. Prefer true bitmap fonts.
- `Uni3-Terminus20x10.psf.gz` (10x20) ships with `console-setup`; a good middle
  size for a very large 4K display where 8x16 is too small and 12x24 slightly
  too big.
- `Uni3-Terminus32x16.psf.gz` (16x32) suits smaller 4K screens or poor eyesight.
- Spleen (`workstation_console_tuning_extra_packages: [fonts-spleen]`) provides clean
  `spleen-5x8`, `6x12`, `8x16`, `12x24`, `16x32`, and `32x64` fonts as
  `spleen-12x24.psfu.gz` and so on.

`workstation_console_tuning_font` is a *file name with its extension* because
`setupcon(1)` (console-setup) looks `FONT=` up as a file and does not accept a
bare `setfont` id. `setfont` accepts the same value, so one setting serves both.

### Persisting through console-setup

With `workstation_console_tuning_manage_console_setup: true` and a font set, the role writes
`FONT="..."` to `/etc/default/console-setup` and runs `setupcon --save-only`,
which copies the font where early boot can find it and changes nothing on
screen. The oneshot still runs afterwards, because the framebuffer fix and the
palette are not something console-setup can do.

### Palette notes

The palette is per VT and lost on reboot, which is why the same oneshot applies
it. Index 7 is the default foreground and 15 is bright/bold white. Quote the
values in YAML so all-digit colours such as `001100` stay strings. Leave
`workstation_console_tuning_palette` empty to keep stock colours.

## How to verify

```sh
sudo curiosity-console-status
```

It prints the framebuffer name, `xres`/`yres` against the virtual size,
DRM connector status and first mode, the active VT's mode, character grid and
font cell size, the configured values, and a final `verdict:` line:

- `verdict: console is using only a crop of the framebuffer` means the problem
  is present (the visible size is smaller than the virtual size);
- `verdict: OK, ...` means the console covers the whole framebuffer;
- a graphical session owning the active VT makes `fb0` values unrepresentative,
  so run it from a text console (Ctrl+Alt+F3).

To preview what the service would change without changing anything:

```sh
sudo /usr/local/sbin/curiosity-console-tuning --dry-run
```

Service logs: `journalctl -u curiosity-console-tuning`.

Exit status: every deliberate skip exits 0, including deferring to a graphical
session that owns the VT ("a graphical session owns the active VT; deferring")
and a start that follows another apply within 10 seconds (udev hotplug and
vtconsole events arrive in bursts). The unit has no systemd start limit
(`StartLimitIntervalSec=0`): the earlier limit of 3 starts a minute turned such
a burst into `start-limit-hit` and a failed unit on deskmeet1 (2026-11-03).

### Limitations

- The runtime fix is lost if the DRM driver reloads, and a graphical session
  that owns a VT can read back the smaller size. The helper skips the
  framebuffer step while a graphical session is on the active VT; run
  `sudo systemctl start curiosity-console-tuning` from a text console
  afterwards (hotplug and `fb0` creation re-run it automatically).
- With a graphical splash (for example Plymouth) or a display manager on the
  first VT, the active VT is in graphics mode and the framebuffer step is
  deferred; the unit is ordered after `plymouth-quit-wait.service`, but on a
  machine that boots straight into a display manager the step stays deferred
  until a display hotplug or a manual `systemctl start` from a text console.
  The font and palette are still applied.
- console-setup reloads its own font when fbcon binds a VT. The helper's
  settle delay orders it afterwards; set `workstation_console_tuning_manage_console_setup:
  true` so both load the same font.
- It does not create one console per monitor and does not change X11/Wayland.
- Removal: set `workstation_console_tuning_enabled: false` (the role then no longer manages
  the files), then `systemctl disable --now curiosity-console-tuning` and delete
  the files in the table above.

## DeskMeet 8K: every VT at the TV's own mode

The `deskmeet-b760` hardware profile (Arc A380 -> DP-to-HDMI 2.1 cable ->
Samsung 8K TV) uses two opt-in pieces so the boot console, every fbcon VT and X
all run the same 8K mode and a VT switch causes no modeset. Without them fbcon
came up at 3840x2160@60 while X ran 8K. Since 2026-10-27 the primary path is
the A380's DP-4 at 7680x4320@60 with DSC (RGB 4:4:4); the StarTech/VL605 PCON
cable on DP-3 (8K30 only) is the fallback.

**Kernel mode (`workstation_console_video`, `tasks/console-video.yml`).** The profile key
`console_video: "DP-4:7680x4320@60"` (derived variable `workstation_console_video`,
empty by default) installs `/etc/default/grub.d/92-curiosity-console-video.cfg`:

```sh
GRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT:+$GRUB_CMDLINE_LINUX_DEFAULT }video=DP-4:7680x4320@60"
```

It appends to whatever earlier files set and never edits `/etc/default/grub`.
GRUB is regenerated (`update-grub`, else `grub-mkconfig`) only when the drop-in
changed. When `workstation_console_video` is empty the role removes the drop-in and
regenerates GRUB. The value must match `connector:WxH@Hz`; anything else (a
trailing `R`, spaces, extra flags) fails the run. `DP-4` is the kernel connector
name (`curiosity-console-status` lists them); the kernel matches the argument
against the probed EDID modes (CTA VIC 199, 7680x4320@60, 2376 MHz; the DP-3
fallback cable only offers VIC 194-196, 8K24-30 at 1188 MHz).

**Never use non-CTA timings.** Use only a mode the EDID advertises. Reduced
blanking (`R`) or custom timings make this TV show "mode not supported" at 8K.

Since [decision 0012](decisions/0012-dm45s2-8k-low-refresh.md), X on DP-4 runs
an 8K30 CVT-RB1 modeline (RGB 8 bpc, no DSC). The console stays at the CTA 8K60
mode, so a VT switch into or out of X is a modeset. Whether the TV accepts
that non-CTA timing at all is what the decision's live test checks first.

**Readable font.** The profile's `console_tuning` mapping turns on this task
group with `Uni3-Terminus32x16.psf.gz` (16x32 cells, 512 glyphs, 480x135
characters at 8K) on VT 1-9, and persists it through console-setup
(`workstation_console_tuning_manage_console_setup`). The framebuffer-fill step is a no-op
when fbcon already starts at the full size.

A reboot applies the new command line. To roll back:

```sh
sudo rm /etc/default/grub.d/92-curiosity-console-video.cfg && sudo update-grub && reboot
```

(The role would reinstall the drop-in on its next run while the profile key is
set; remove `console_video` from the profile or override it with `""` to make the
removal permanent.)

## Documented only: the kernel command-line option

The stronger fix is to stop the kernel from lighting the small panel at all, so
fbdev is created at the monitor's size from the start. Add a
`video=<connector>:d` argument for the internal panel, for example
`video=eDP-1:d`, to the kernel command line. List connector names with
`curiosity-console-status`.

**The console tuning task group never edits GRUB or any bootloader file.** If you choose this, do
it by hand and understand the risks:

- With the panel disabled and the external monitor absent at boot there is no
  display output at all.
- Many systems hide the GRUB menu; recovery means holding Shift (BIOS) or
  tapping Esc (UEFI) at boot to edit the entry and remove the argument.
- Keep a way to reach the machine remotely before trying it.
- At runtime a disabled connector can be re-detected with
  `echo detect > /sys/class/drm/<card>-<connector>/status` as root.

## Safety summary

- Default off; no existing default changes.
- Skipped in containers, on workspace and kiosk profiles, on non-Linux hosts,
  and (by the helper) wherever there is no `/dev/fb0`.
- No bootloader, kernel, or reboot actions. Packages come from the distribution.
- The service always exits 0 so it cannot block boot or fail a pull.
