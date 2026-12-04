# 0012: dm45s2 runs 8K at 30 Hz, full colour, 8 bpc and no DSC (CVT-RB1)

- Status: proposed
- Date: 2026-12-04
- Deciders: catalog maintainers (Claude, as owner of the collection's design);
  the order is Atlas's (catalog#222 notes 659606 and 660833)
- Affects: the `deskmeet-b760` profile's `display_guard` (rate 30, new
  `modeline` key), `curiosity-display-setup`, `curiosity-display-guard`.
  No default changes for any other machine.
- Supersedes in part: [0011](0011-dm45s2-display-chain.md) decision 1, on
  refresh only. Resolution stays 7680x4320. 0011 decision 3 (no mode change
  ships without a link-training proof) still applies.
- Issues: catalog#222, catalog#194, catalog#196

## Context

0011 runs DP-4 at 8K60 with DSC (RGB 12 bpc compressed to 10 bpp), and that
puts DSC on an FRL 40G HDMI leg, above the TV's declared DSC_Max_FRL of 24G.
Atlas's order is 8K at 24 Hz or more with no DSC, full colour (RGB) at 8 bpc
first, and YCbCr 4:2:0 only if no RGB mode holds.

The chain is: Arc A380 DDI C (DP-4), then a Synaptics VMM7100 PCON (FW 7.1,
which reports no FRL caps), then HDMI to the Samsung QN55QN700B. The EDID on
card2-DP-4 lists VIC 194, 195 and 196 (8K 24, 25 and 30 Hz at 1188 MHz) in
its 4:2:0 capability map, and VIC 199 (8K60 at 2376 MHz). It declares max FRL
40G, DSC_Max_FRL 24G and max TMDS 600 MHz. The EDID lists no 8K mode below
60 Hz that fits HBR3 at 8 bpc RGB, so the RGB candidates are CVT
reduced-blanking timings.

Bandwidth at 8 bpc. The RGB rate is pclk x 24. The DP payload is HBR3 x4 =
8.1 x 4 x 0.8 = 25.92 Gbps. The FRL payload is about rate x 16/18, so 24G
carries 21.33 Gbps and 32G carries 28.44 Gbps.

| # | Candidate | pclk (MHz) | 8 bpc stream | DP HBR3 x4, no DSC | HDMI leg |
| --- | --- | --- | --- | --- | --- |
| - | CTA VIC 196 RGB (8K30) | 1188 | 28.51 Gbps | 110 %: does not fit; i915 sends it at 6 bpc (21.38 Gbps) | FRL 32G at 6 bpc; failed in catalog#194 |
| 1 | CVT-RB1 8K30 | 1030.25 | 24.73 Gbps | 95.4 % | FRL 32G |
| 2 | CVT-RB2 8K30 | 1019.896 | 24.48 Gbps | 94.4 % | FRL 32G |
| 3 | CVT-RB1 8K25 | 856.5 | 20.56 Gbps | 79.3 % | FRL 24G |
| 4 | CVT-RB1 8K24 | 822.0 | 19.73 Gbps | 76.1 % | FRL 24G |
| 5 | CTA VIC 196 YCbCr 4:2:0 | 1188 | 14.26 Gbps (12 bpp) | 55 % | TMDS 594 MHz, no FRL |

All of these are within the TV's max FRL of 40G. None uses DSC on either leg,
so the DSC_Max_FRL 24G limit does not apply to them. Candidates 3 and 4 also
fit FRL 24G. The highest clean refresh is 30 Hz (candidate 1).

Modelines (from `cvt -r`, and `cvt --reduced-blanking-v2` for RB2):

```text
1  7680x4320_30rb1 1030.25 7680 7728 7760 7840 4320 4323 4328 4381 +hsync -vsync
2  7680x4320_30rb2 1019.896 7680 7688 7720 7760 4320 4367 4375 4381 +hsync -vsync
3  7680x4320_25rb1 856.5 7680 7728 7760 7840 4320 4323 4328 4371 +hsync -vsync
4  7680x4320_24rb1 822 7680 7728 7760 7840 4320 4323 4328 4369 +hsync -vsync
```

i915 keeps 8 bpc only for the 30 Hz candidates. Kernel 7.0's
`intel_dp_compute_link_config_wide` walks bpp down from the connector's max.
For candidates 1 and 2, 10 bpc does not fit (30.9 and 30.6 Gbps), so i915
settles on 8 bpc with no DSC and no dithering, and never drops to 6 bpc. For
candidates 3 and 4, 10 bpc fits (25.7 and 24.7 Gbps), so i915 picks 10 bpc,
because `max bpc` defaults to 12. That needs FRL 32G. Testing them as 8 bpc
needs `xrandr --output DP-4 --set "max bpc" 8`, and pinning them needs a
`max bpc` key in a follow-up change.

The 4:2:0 path is not reachable today. On DP-4 the PCON reports its port as
type DP with a TMDS clock limit of 0, so i915 tries RGB first and sends VIC
196 as RGB 6 bpc, or uses DSC. The carried `i915-pcon-frl-444` patch only acts
when the PCON reports FRL caps (`pcon_max_frl_bw`) and source-control mode,
and this PCON reports neither. So `pcon_frl_444=0` or `1` changes nothing on
DP-4. The patch's 4:2:0 fallback text describes the VL605 on DP-3. Kernel 7.0
has no output-colour-format property, and debugfs `force_dsc_output_format`
applies to DSC only. If 4:2:0 were forced, i915 would choose 12 bpc unless
`max bpc` is 8. The collector shows `pcon_ycbcr420_conversion` False.

The two 8K30 histories do not conflict. The CHANGELOG entry that says the
stock 8K30 path "runs without drops" was DP-3 through the StarTech VL605. The
!299 black screen (catalog#194, 2026-11-30, reverted) was DP-4 through this
Synaptics PCON. Both ran VIC 196 as RGB 6 bpc with dithering.

## Decision

1. **Pin DP-4 at candidate 1, CVT-RB1 7680x4320 at 30 Hz, RGB 8 bpc, no DSC.**
   The profile sets `display_guard.rate: 30` and
   `display_guard.modeline: "7680x4320_30rb1 1030.25 7680 7728 7760 7840 4320 4323 4328 4381 +hsync -vsync"`.
   `curiosity-display-setup` adds the mode with `xrandr --newmode` and
   `--addmode` and applies it by name. The guard checks and re-applies it by
   name.
2. **The live test walks the candidates in the order 1 to 5.** It runs while
   the CEO is away from the desk, with the guard stopped for that window.
   For each candidate, it applies the mode, then reads the collector to prove
   that the DP lanes are locked and FRL is trained (0011 decision 3), then
   watches the TV. The guard pins the first candidate that holds. Candidate 5
   (4:2:0 VIC 196) needs a patch change and a planned boot, so it comes last.
   It halves the chroma resolution, so coloured text gets softer.
3. **Stop rule.** If the TV shows "mode not supported" for candidate 1 on
   DP-4, stop the walk, because candidates 2 to 4 are non-CTA in the same way.
   Report the part finding to Atlas as one yes or no: this HDMI 2.1 input only
   takes CTA 8K timings. Any other failure moves to the next candidate: no
   training, hotplug drops, or no picture without that message.
4. **Rollback.** Remove `modeline` and set `rate: 60`, which brings back the
   0011 configuration (VIC 199, 8K60 DSC). On the host, the immediate
   rollback is `xrandr --output DP-4 --mode 7680x4320 --rate 60`.

## Safety impact

Only `deskmeet-b760` changes. A profile without `modeline` behaves exactly as
before: the new key is optional, and both tools validate it. The resolution
must match `mode`, and the refresh must be within 0.5 Hz of `rate`. An
invalid modeline stops the role run, the guard refuses to start, and the
helper ignores it. Nothing applies until the profile is pulled.

Known risks:

- The TV may refuse non-CTA 8K timings (CHANGELOG, console-video entry;
  `docs/console-tuning.md`). That is the stop rule.
- The catalog#194 failure was never diagnosed. Its VIC 196 stream at 6 bpc
  (21.38 Gbps) likely needed FRL 32G, the same tier candidate 1 needs. That is
  uncertain, because the PCON trains FRL on its own, and the collector saw
  40G. 0011 put the failure down to 6 bpc, which Synaptics PCONs turn into
  corrupted FRL timings. Candidate 1 avoids 6 bpc.
- The console stays at `DP-4:7680x4320@60` (VIC 199), because the kernel
  `video=` argument takes only EDID modes. A VT switch into or out of X is now
  a modeset.

## Alternatives considered

- *CTA VIC 196 RGB (8K30)*: 28.51 Gbps does not fit HBR3 at 8 bpc, so i915
  drops it to 6 bpc, and on DP-4 that failed (catalog#194).
- *YCbCr 4:2:0 VIC 196 first*: it fits every leg and is a CTA timing. But it
  halves chroma, and i915 cannot select it on DP-4 without a patch and a boot.
  Atlas ranked full colour first (note 660833), so it is candidate 5.
- *4K*: withdrawn by Atlas (note 659606).
- *Keep 8K60 DSC (0011)*: this is the rollback, not the order.

## Consequences

`tests/test_display_guard.py` pins the profile, the modeline (its refresh,
and its 8 bpc fit within the DP payload), the helper's `--newmode`/`--addmode`
path and the guard's by-name checks. It also requires this record to carry
the modeline. The MR stays a draft until the live test's training proof is
posted on catalog#222. If the walk settles on candidate 3 or 4, a follow-up
adds the `max bpc` pin. If the stop rule fires, Atlas's answer decides
between candidate 5 and the rollback.
