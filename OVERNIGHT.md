# strix-halo: tuning VIctory-xmem for an AMD Ryzen AI Max+ 395 (Radeon 8060S)

A running log of an unattended optimisation run (night of 2026-12-03/04), kept
by Claude Code. Newest entries at the bottom of the log. Numbers are from this
machine only.

**No game files, game code, screenshots, captures or game-derived data are in
this repository.** Benchmark screenshots and logs stay on the local machine.

## The machine

| Part | |
|---|---|
| CPU | AMD Ryzen AI Max+ 395, 16 Zen 5 cores / 32 threads, two 8-core CCDs (2 x 32 MB L3) |
| GPU | Radeon 8060S (RDNA 3.5, gfx1151), integrated: CPU and GPU share memory |
| Memory | 128 GB unified; 0.5 GB BIOS VRAM carve-out; GPU GTT limit 94 GiB |
| OS | Debian-based (AMD Ryzen AI Developer Platform), kernel 7.2.7, GNOME on Wayland |
| Driver | this repo's RADV (Mesa 26.3.1 + `patches/mesa.patch`), libdrm 2.4.133 built locally |
| Proton | Proton Experimental `experimental-11.0-20261123b` |
| Power | CPU governor `performance`, platform profile `performance`, THP `always` |

## Starting point (by hand, before the run)

Played by hand at the default settings (Series X profile, 1706x960 rendered to
2560x1440, ray tracing on): 10-20 fps on foot in a rainy tropical area, 20-30 fps
driving a boat, frequent stutters; cutscenes near 30 fps. Menus a steady 60.

## Rules for this run

- Work on the `strix-halo` branch only; nothing is sent upstream (no pull
  requests, issues or comments).
- Every change is benchmarked against a baseline, with repeated runs; a change
  is kept only if it helps beyond run-to-run noise.
- No `sudo` and no system changes; such ideas are listed as recommendations.

## Plan

1. Unattended benchmarking: xmem's own benchmark mode (`VICTORY_BENCH`), made to
   keep this PC's settings, wait until the world is loaded, record frame times
   and stutter figures, and close without restarting; scripted pad input for a
   repeatable camera/walk route.
2. Baselines: ray tracing on and off, Series X and Series S.
3. Diagnosis: GPU- or CPU-bound, and where stutters come from.
4. Optimisation, roughly by expected payoff: xmem settings for an APU, a
   patched wineserver under Proton, CPU placement across the two CCDs,
   RADV/vkd3d-proton options, xmem's APU memory path, ray-tracing cost.
5. Repeat: re-profile, take the next biggest cost.

## Log

### 23:00 – 23:40: a benchmark that runs by itself

- The benchmark mode xmem already had (`VICTORY_BENCH`) now keeps this PC's
  settings, waits until the world is on screen, records every frame time and
  stutter figures, saves periodic looks, and closes without restarting
  (commits `70b2f97`, `8e29341`). `tools/strix/queue.sh` runs a queue of them.
- Booting the save plays the same story cutscene every time, so a run sees the
  same frames each time: a repeatable A/B benchmark. The saves are restored
  from a backup before every run, so a run never moves the story on.
- **Why playing by hand stuttered so much:** the game knew 60,683 pipelines
  after the first run; after the hand-played session it knew 94,299. Every one
  of those ~33,600 new pipelines was compiled *during play*, which shows as a
  stutter. They are now all prepared ahead of time, so the same places should
  stutter far less the second time.
- First runs (cutscene, Series X profile, ray tracing on, 1706x960 to
  2560x1440): about **28 fps**, 1% low about 11 fps. The CPU waits about 22-27
  ms a frame for the GPU, out of 35-40 ms: **the GPU is the main limit**.
- Built a wineserver for this exact Proton (`experimental-wine-11.0-20261123b`)
  with the view-tree patch from SlaktarnVI (memory views found by address);
  under test now.
