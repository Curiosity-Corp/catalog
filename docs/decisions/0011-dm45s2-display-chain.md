# 0011: The dm45s2 8K display chain: one design, its weak link and its staged remedy

- Status: proposed
- Superseded in part by: [0012](0012-dm45s2-8k-low-refresh.md) (decision 1,
  refresh only: 7680x4320 at 30 Hz CVT-RB1, RGB 8 bpc, no DSC)
- Date: 2026-12-01
- Deciders: catalog maintainers (Claude, as owner of the collection's design)
- Affects: the `dm45s2` host profile; `curiosity-display-chain` collector,
  `curiosity-display-guard`, the carried i915 PCON patch, monitor sleep.
  No default changes for any other machine.
- Issues: catalog#196 (milestone "dm45s2 display chain: zero flicker, zero dark
  at 8K"), catalog#194, catalog#195, FocusApiary/devices/overview#87

## Context

The 8K TV desktop on dm45s2 dropped, flickered and went dark for days, and
guard patches only recovered from drops. One mode change (8K30, catalog!299)
took the picture away. The chain is: Deskmeet B760, kernel 7.0 with the
catalog's patched i915, Arc A380 DDI C (DP-4), a Synaptics VMM7100 DP-to-HDMI
2.1 converter built into the cable (OUI 90cc24, id SYNAq, HW 1.0, FW 7.1),
the cable's HDMI leg, and a Samsung QN55QN700B 8K TV.

Measured by the root-run collector (catalog!304, !306; every 10 minutes and
at every DRM hotplug, `/var/lib/curiosity-display-chain/history.jsonl`):

| Link | Measured | Margin |
| --- | --- | --- |
| DP (A380 to PCON) | HBR3 x4, FEC on, all lanes locked, 0 symbol errors at steady state | DSC 10.0 bpp x 2376 MHz uses 94 % of HBR3 x4; signal clean |
| DSC | DSC 1.1, RGB 12 bpc in, 10.0 bpp, 8 slices, bigjoiner A+B | within the TV's DSC 1.2a limits |
| PCON | FW 7.1 reports its HDMI port as type DP with no FRL caps, no DSC encoder, no SCDC | the driver cannot choose the HDMI rate |
| HDMI FRL (PCON to TV) | the PCON trains FRL 40G (4 x 10 Gbps) on its own | ~60 % of bandwidth, but above the TV's declared DSC_Max_FRL_Rate of 24G: **no declared margin** |
| Cable HDMI leg | rating not readable from software | unknown; 40G needs an Ultra High Speed leg |

## Decision

1. **The configuration is 8K60, RGB 12 bpc into DSC at 10 bpp, HBR3 x4 with
   FEC.** No mode on this converter may run uncompressed below 8 bpc: stock
   i915 picks RGB 6 bpc for 8K30 without DSC, HDMI has no 6 bpc, and Synaptics
   PCONs emit corrupted FRL timings for it (the 8K30 black screen of !299).
2. **The weak link is the HDMI FRL leg**: FRL 40G carrying DSC to a TV that
   declares DSC only up to FRL 24G, trained autonomously by a PCON whose
   firmware hides its FRL caps.
3. **Any mode, format or rate change ships only with a link-training proof**
   from the collector: DP lanes locked and aligned, and DPCD 0x3036 showing FRL
   trained, read after the change on the host.
4. **Remedy, staged by evidence.** While the collector records no HDMI-leg
   drop (an HPD pair with the DP side locked while the TV is on and DPMS is
   on), the measured configuration stands. On the first such record, the
   prepared fix is a carried i915 patch, upstream-shaped after the PCON
   DSC/FRL rework on dri-devel, that drives this PCON's FRL in source-control
   mode capped at 24G (DPCD 0x305A/0x305B), proven by a training read and
   booted on a slot planned on devices/overview#87. If the PCON refuses
   source control, the part that software cannot fix is the converter: a PCON
   on firmware 7.2 or later that reports its FRL caps, or a native HDMI 2.1
   source, named on the issue. The fleet buys nothing.
5. **What counts as a dark event.** Planned monitor sleep (DPMS off after the
   profile's idle period) and the HPD toggling a Samsung TV does while it goes
   to standby or off are not faults; the guard already ignores sink edges
   while the TV is not on. The zero-event proof counts guard modesets, hotplug
   pairs and link retrains only while the TV is on and DPMS is on.

## Safety impact

None for other machines: everything here is scoped to the dm45s2 profile.
The collector is read-only (DPCD reads, debugfs). The staged kernel patch
changes nothing until it is merged with its training proof and a planned boot.

## Alternatives considered

- *8K30 or a lower mode*: does not train with DSC off on this PCON (!299).
- *YCbCr 4:2:0 at 8K60*: the PCON has no 4:2:0 conversion, and i915 already
  fits the stream in HBR3 with DSC; it does not change the HDMI rate the PCON
  picks, so it does not touch the weak link.
- *Capping FRL with `pcon_max_frl_gbps`*: has no effect, because i915 drives
  FRL only when the PCON reports FRL caps and FW 7.1 reports none.
- *Flashing the PCON to FW 7.2*: no flash tool enumerates this device
  (fwupd synaptics_mst does not), and no vendor image is known.
- *More guard logic*: recovers from drops instead of removing their cause.

## Consequences

The collector stays deployed as the chain's evidence source. The working-day
proof is read from its history and the guard journal and posted on
catalog#196 and devices/overview#87. A recorded HDMI-leg drop moves step 4 to
the kernel patch; zero drops over a full viewing day closes the milestone with
this configuration.
