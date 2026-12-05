# Tuning log: VIctory xmem on an AMD Ryzen AI Max+ 395 (Radeon 8060S)

[Back to README](../README.md) · [Strix Halo guide](STRIX-HALO.md)

A running log of an unattended optimisation run (night of 2026-12-03/04) and
the day that followed. Newest entries at the bottom of the log. Numbers are from this
machine only.

**No game files, game code, screenshots, captures or game-derived data are in
this repository.** Benchmark screenshots and logs stay on the local machine.

## Summary (for the morning)

**Where it ended up** (3-minute cutscene benchmark from your save, same frames
every run; gameplay = 3 minutes of the boat section that follows):

| Setting | avg fps | 1% low | frames > 50 ms (3 min) | Output |
|---|---|---|---|---|
| Series X default (what you played) | 26.1 (3 runs) | 11.6 | 387 | 2560x1440 |
| **`strix` preset** | **37.9** (4 runs) | 16.5 | 137 | 1920x1080 |
| **`strix-1440` preset** | **35.0** (2 runs) | 15.1 | 185 | 2560x1440 |
| `strix` preset, gameplay (boat) | 37.7 | 20.6 | 51 | 1920x1080 |

- **+45 % over what you played** (37.9 vs 26.1 fps), with ray tracing still on. Choose
  `strix` or `strix-1440` in the F1 menu (first start prepares pipelines for
  about five minutes, once).
- **Why it stuttered when you played:** about 33,600 pipelines were met for
  the first time during your session and compiled on the spot (up to half a
  second each). They are all prepared ahead of time now.
- What helped: the render size (Series S profile, or half render scale), and
  three translator options (+6.5 %, same picture). Lowering shadows,
  volumetrics, trees, grass or tessellation buys nothing here. What did not: CPU
  pinning, wave32, the APU memory type, five engine switches; the patched
  wineserver gives no average gain but ~10 % fewer frames over 50 ms. Two experimental translator options hang the
  GPU.
- **Biggest lead left:** xmem runs all GPU work on one queue; the console
  overlaps its compute queue with graphics. Details at "03:40" below.
- **To check:** about one run in twelve ended in a GPU reset. A kernel log
  would say which context hung: `sudo journalctl -k | grep -i amdgpu`.
- Everything is on https://github.com/ChainedTears/VIctory-xmem (branch
  `strix-halo`); `docs/STRIX-HALO.md` is the short version.

## Summary of the day session (2026-12-04, full quality only)

Series X profile, 2560x1440 output, default render scale, ray tracing on:

| | avg fps | |
|---|---|---|
| as shipped | 26.2 (4 runs) | |
| **+ the three translator switches** | **28.7** (9 runs) | +9.7 %; upstream PR lobomfz/VIctory-xmem#518 makes them the default |

- **Desktop crash fixed** (the 512 MB carve-out running out logged the
  session out): upstream PR lobomfz/VIctory-xmem#483.
- **Measured and within noise:** async compute (works, but the title's
  compute and graphics wait on each other ~13 times a frame), half the
  barriers (`VICTORY_TESTED_DEPTH_READ`), wide loads, NGG culling, the GUARDS
  clean-up pass (6 % fewer SPIR-V instructions, ACO already folded them),
  REUSE off, the driver's loop hoisting off.
- **What the GPU time is:** shader execution. A third of the translated
  compute and pixel programs run out of scalar registers; the costliest spend
  ~16 % of their instructions on spill traffic, holding descriptors, record
  lookups and title constants loaded far from their use. The most concrete
  lead left (14:30 below).
- **Slow scenes you saw (under 10 fps under the trees)** are not in the
  benchmark: the only save on disk is the mission start. Benchmark runs now
  keep any save made between runs (`save-backup/kept-*.tar.gz`);
  `BENCH_SAVE=<name>` benchmarks from it.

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

### 23:40 – 00:00: where the frame goes

- During a run the GPU sits at 2871 of 2900 MHz, about 136 W, 82 °C and
  98 % busy: no clock or power headroom; the win has to come from less work.
- vkd3d-proton's own GPU profiler (`VKD3D_TIMESTAMP_PROFILE`, built with
  `-Denable_profiling=true` into a copy of the prefix, `VICTORY_PREFIX`) times
  each pipeline: the compute work is spread over ~630 pipelines, the costliest
  3 %, the top 40 together 46 %. No single shader to fix.
- The translated shaders are very large (the costliest is ~50,000 SPIR-V
  instructions). A third of that is the console's "zero times anything is
  zero" multiply written out as compare-and-select; Mesa already folds that
  pattern back into the GPU's own instruction (`fmulz`), so it costs little.
- **The likely limit is memory bandwidth.** This GPU has Series X-class
  compute but ~256 GB/s of memory bandwidth shared with the CPU: close to a
  Series S (224 GB/s), far from a Series X (560 GB/s). The game runs its
  Series X profile by default. Testing the Series S profile next.
- Patched wineserver, first run: 26.3 vs 25.1 fps, frames over 50 ms 335 vs
  491 (one run each; repeats queued).

### 00:00: the Series S profile

| Run (3 min, same cutscene) | avg fps | 1% low | p50 ms | p95 ms | p99 ms | frames > 50 ms |
|---|---|---|---|---|---|---|
| Series X (default), run 1 | 25.1 | 10.7 | 38.4 | 64.0 | 93.2 | 491 |
| Series S, run 1 | 35.5 | 15.8 | 27.5 | 38.6 | 63.3 | 135 |
| Series S, run 2 | 35.4 | 16.2 | 27.7 | 39.1 | 61.6 | 156 |

- `CONSOLE=series-s` is **+41 % on average and halves the frame-time tail**.
  The two Series S runs agree within 0.3 %: the benchmark is repeatable.
- The cost: the Series S profile outputs 1920x1080 (rendering 1280x720 and
  upscaling), against Series X's 2560x1440 (rendering 1706x960). Next: Series
  X at a lower render scale (1280x720 rendered, 1440p output) to see how much
  of the gain is resolution and how much the profile's other settings.
- Bookkeeping: a first run that learns pipelines asks run.sh to restart the
  game; after a benchmark that restarted it in normal play and blocked the
  queue (fixed in `819242c`).

### 00:10 – 00:30: memory type on the APU, and render scale

- **Render scale:** Series X with `VICTORY_RENDER_SCALE=0.5` (1280x720
  rendered, upscaled to the full 2560x1440 output) runs at **32.9 fps**, within
  7 % of the Series S profile (35.4, 1080p output). Most of Series S's gain is
  the lower render size; Series X at half scale keeps the 1440p output and
  the Series X detail.
- **Memory type (APU):** on an integrated Radeon xmem keeps every title page
  in host-cached RAM, so each GPU access snoops the CPU caches; RADV also
  offers an uncached (USWC) device-local type of 63 GB here. Tried:
  - `VICTORY_APU_WC=1` (write-combined title memory in that type): 35.4 / 35.5
    fps vs 35.4. Only 144 MB moved: almost all title memory (7.9 GB) is in
    xmem's page pools, which the driver patch allocates as cached GTT.
  - The same with the driver patch creating an APU's "card" pages as USWC GTT
    (`deps/mesa-inst-apu`, `VICTORY_MESA=`): 35.6 vs 35.4. Same 144 MB.
  - Next: `VICTORY_APU_WC=2`, every pool uncached, to settle whether snooping
    costs the GPU anything at all.

### 00:35: the APU memory type is not the limit

- Every title pool uncached (`VICTORY_APU_WC=2`) crashed the game before the
  world (an access violation in the title): not viable. With the narrower
  variants changing nothing measurable, the GPU's snooping of host-cached
  memory is not what holds this machine back. The driver source change is
  reverted; the experimental build stays aside in `deps/mesa-inst-apu`.
- Series X on that experimental driver (`uswcX-1`, the first run on a cold
  driver cache): 26.4 fps vs 25.1, within what a cold cache and run order
  allow.
- Open lead: whether the game's render targets keep the GPU's colour
  compression (DCC) when xmem places them in title memory. On a
  bandwidth-limited GPU that matters; it needs a closer read of xmem's
  resource placement.
- Queued: wave32 for compute and pixel shaders (`RADV_PERFTEST`), a larger
  driver shader cache (it sits at its 1 GB default limit), and the cost of
  each quality setting at Series X / render scale 0.5.

### 00:45: what the save plays, and a GPU reset

- A 10-minute look (screenshots every 20 s): the save plays about five
  minutes of story cutscenes (police station, counselling, the boat trip),
  then gameplay starts: driving the boat ("Follow the plane"). The 3-minute
  A/B benchmark covers the first cutscenes.
- About a minute into that gameplay the GPU was reset ("device removed",
  0x887A0005; the kernel called this context innocent, so another context
  hung). Kernel logs need root here. Next: a gameplay benchmark that starts
  timing 310 s after the world appears, to see whether it repeats.
- `VICTORY_BENCH_WALK=<y>` added (left stick held), for gameplay runs.
- The SMU's own counters (`gpu_metrics` v3.0, read without root) during a
  run with the GPU 95-98 % busy: DRAM reads ~39,000 and writes ~25,000 per
  sample. If the unit is MB/s (as the APU firmware reports it), that is about
  64 GB/s of a theoretical 256 GB/s: **not bandwidth-starved after all**, but
  limited by shader execution. That puts the weight on how efficient the
  translated shaders are (wave size, the translator's clean-up passes, guest
  loads), all queued.

### 00:55: gameplay benchmark

- Timing from 310 s after the world (past the cutscenes), 3 minutes of boat
  gameplay, Series S: **35.2 fps, 1% low 19.8, p95 30.2 ms, p99 50.4 ms**,
  68 frames over 50 ms. Steadier than the cutscene benchmark. No GPU reset
  this time (the earlier one has not repeated).
- The scripted camera turn (`VICTORY_BENCH_PAN`) did not visibly turn the
  camera in this segment; to look at.

### 01:00 – 01:25: driver wave size and translator options (Series S, cutscene)

| Change | avg fps | 1% low | frames > 50 ms | vs Series S (35.4-35.5) |
|---|---|---|---|---|
| `RADV_PERFTEST=cswave32` (run 2, warm) | 35.6 | 15.8 | 144 | same |
| `RADV_PERFTEST=pswave32` (run 2, warm) | 34.2 | 15.6 | 145 | -3.5 %: worse |
| `VICTORY_UNIFORM_GUEST_LOADS=1` | - | - | - | **GPU hang** (device removed) |
| `VICTORY_CLUSTER_GUEST_LOADS=1` | 35.7 | 16.3 | 124 | +0.8 %, fewer long frames; repeat queued |

- A per-thread look during a run: the title's main thread ~83 % of a core,
  xmem's submit thread ~18 %, and while pipelines are made (a cold driver
  cache, as with a new wave size) four `victory-pipeline` workers at 99 %.
- Re-translating with an option is cheap: all 99,299 pipelines were made
  again in 64 s at start.

### 01:30: ray tracing's share, clustering confirmed, two more GPU hangs

| Change (Series S, cutscene) | avg fps | 1% low | frames > 50 ms |
|---|---|---|---|
| Series S, ray tracing on (reference, 2 runs) | 35.4 / 35.5 | 16.2 / 15.8 | 156 / 135 |
| `VICTORY_CLUSTER_GUEST_LOADS=1`, run 2 | 36.1 | 16.0 | 132 |
| ray tracing off (`nort`) | **43.3** | 19.4 | 92 |
| `VICTORY_SHADER_OPT=191` | - | - | **GPU hang** |

- Clustered guest loads: 35.7 and 36.1, about +1.3 % over Series S, no
  change to the picture. A third run queued.
- Ray tracing costs about 18 % of the frame (35.4 → 43.3 fps when off).
- Three GPU resets so far: the uniform-loads and extra-pass translations, and
  once in gameplay at default settings. Watching whether they recur.

### 01:50: confirmed so far, and presets

- **Clustered guest loads** (`VICTORY_CLUSTER_GUEST_LOADS=1`): 35.7, 36.1,
  36.2 fps against 35.4-35.6 for six Series S reference runs: **+1.4 %**,
  fewer frames over 50 ms (124-133 vs 126-156), no change to the picture.
- `VICTORY_BVH_LOOKAHEAD=1`: 35.5, no change. Series X at render scale 0.6:
  29.8 fps (0.5: 32.9).
- New presets (`presets/strix.conf`, `presets/strix-1440.conf`, listed in the
  F1 menu): **strix** = Series S profile + clustered loads; **strix-1440** =
  Series X at render scale 0.5 + clustered loads, for a 1440p output. Ray
  tracing on in both. Validation runs queued.
- `./setup.sh proton-wineserver` builds Proton's wineserver with memory views
  found by address for the installed Proton Experimental; env.sh uses it while
  its version matches. Repeats against stock Proton running now.

### 02:10: patched wineserver repeats, record places

| Run (Series S, cutscene) | avg fps | 1% low | frames > 50 ms |
|---|---|---|---|
| Series S, run 3 (reference) | 35.6 | 16.3 | 135 |
| patched wineserver, run 1 | 35.5 | 16.2 | 141 |
| patched wineserver, run 2 | 36.6 | 17.5 | 111 |
| clustered loads + `VICTORY_RECORD_PLACES=1` | **36.8** | 16.3 | 136 |

- The patched wineserver: 35.5 and 36.6 against 35.4-35.6. The second run is
  the best Series S run so far, the first is no different: not settled; a
  third run is queued. On this GPU-bound benchmark it is at most a small gain.
- `VICTORY_RECORD_PLACES=1` (shaders find a texture's view through its record
  instead of hashing its key in every wave) on top of clustered loads: 36.8,
  +2 % over clustered loads alone (36.0 mean) and +3.7 % over Series S. Its
  first start re-prepares every pipeline (325 s, once).

### 02:50: translator options combined; the strix preset

| Run (Series S, cutscene) | avg fps | 1% low | p50 ms | p95 ms | frames > 50 ms |
|---|---|---|---|---|---|
| Series S plain (mean of 3) | 35.5 | 16.1 | 27.6 | 38.8 | 142 |
| + clustered loads (mean of 3) | 36.0 | 16.3 | 27.0 | 38.3 | 130 |
| + record places (2 runs) | 36.8 / 36.1 | 16.3 / 16.5 | 26.4 / 27.0 | 37.8 / 38.4 | 136 / 136 |
| + record places `=2` (typed buffers too) | 35.7 | 16.3 | 27.2 | 38.6 | 141 |
| clustered + record ranges | 36.5 | 16.6 | 26.4 | 37.5 | 120 |
| **clustered + places + ranges** (2 runs) | **37.7 / 37.9** | 16.7 / 16.9 | 25.8 / 26.0 | 36.6 / 36.8 | 128 / 130 |
| `VICTORY_PRESET=strix` (the same, through the preset) | 37.3 | 15.8 | 26.1 | 37.7 | 144 |

- Together the three translator options are **+6.5 % over Series S**, with
  the same picture (final benchmark frames compared side by side).
- Both presets now carry them.

### 03:00: strix-1440 preset; wineserver, third run

- `VICTORY_PRESET=strix-1440` (Series X, render scale 0.5, the three
  translator options, 2560x1440 output): **34.8 fps**, against 32.9 at the
  same scale without the options and 25.1 for Series X's default: **+39 %**
  with the full 1440p output.
- Patched wineserver on Series S, three runs: 35.5, 36.6, 35.9 (mean 36.0)
  against 35.5, 35.4, 35.6: about +1.4 %, slightly fewer long frames. Being
  tried on top of the strix preset before it becomes a default.
- Gameplay benchmark (boat, from 310 s): `strix` preset **37.7 fps, 1% low
  20.6, p95 28.2 ms, p99 48.5 ms**, 51 frames over 50 ms; plain Series S 35.2 /
  19.8 / 30.2 / 50.4 / 68. **+7 % in gameplay**, steadier.

### 03:20: profile of the strix preset

- vkd3d-proton's GPU timestamp profile, Series S plain vs the strix preset:
  about the same compute total per frame window (profiling itself slows a
  run), spread over ~610 pipelines.
- **Small dispatches take a large share**: compute dispatches of at most 256
  threads are ~23 % of the compute time, at most 1,024 threads another ~14 %.
  A few run one workgroup for ~0.7 ms a frame (12 µs a thread). On a 40-CU GPU
  such dispatches leave most of it idle unless other work overlaps them.
  Whether they overlap here needs a GPU timeline trace (RGP/SQTT), not done:
  an open lead. (xmem's global UAV barrier before a dispatch applies only to
  ray-tracing shaders that read memory by raw address.)

### GPU resets (for the morning)

- 4 of 59 runs ended with "device removed" (0x887A0005): `explore-long`
  (defaults, a minute into gameplay), `uniformS-1`, `sopt191S-1` (two
  experimental translations) and `presetStrix-2` (28 s in; the same preset ran
  cleanly before and after). Each time the driver said the game's context was
  *innocent*, so another GPU context hung. A candidate is the context the
  driver patch makes for its own "kick" submissions (`radv_amdgpu_um_kick`),
  but that needs the kernel log (`journalctl -k`, root or the `adm` group) to
  confirm: look for `amdgpu` ring timeouts at those times.

### 03:40: the biggest structural lead: one host queue for everything

- xmem sends the work of **every title queue through one line, in the
  title's call order, onto one host DIRECT queue** (`queue/behind.rs`: "one
  line for all queues"; `host.rs` creates a single `ID3D12CommandQueue`). On
  the console the title's compute queue (`{COMPUTE, 0, pipe 1, queue 0}`) runs
  beside graphics; here its dispatches are interleaved into one stream, and
  every barrier or cross-queue fence wait in either stream holds up both.
- That fits the profile: about a third of the compute time is in dispatches of
  at most 1,024 threads, which leave most of a 40-CU GPU idle unless something
  runs beside them.
- Neither vkd3d-proton nor RADV adds a stall between the ~200 command lists a
  frame (RADV is exempt from vkd3d's per-submit host barrier), so the single
  queue, not the list count, is the structural limit.
- Not attempted overnight: xmem's own work in that line (uploads, copies back
  into title memory, recycled upload slots counted against one fence timeline)
  assumes a single GPU timeline, and splitting it unattended risks corruption
  that a frame-rate benchmark would not show. A design for later: a host
  COMPUTE queue for the title's compute queue, compute-type host lists for it,
  the title's cross-queue fence waits mapped to host queue waits, and xmem's
  own uploads and copies kept on the direct queue with an explicit wait before
  any compute list that reads them.

### 03:40: CPU pinning; Series X noise

- `strix` preset with the whole game pinned to one CCD (`CPUS=0-7,16-23`):
  37.3 and 38.6 fps, against 37.3 and 38.3 unpinned: no difference.
- Series X default, second run: 26.4 fps (first 25.1). Series X runs vary more
  than Series S runs (whose spread is about ±0.3), so the patched wineserver's
  26.3 on Series X was within noise.

### 03:55: engine switches on top of the strix preset

| Switch (with `VICTORY_PRESET=strix`) | avg fps | 1% low | frames > 50 ms |
|---|---|---|---|
| none (reference, 2 runs) | 37.3 / 38.3 | 15.8 / 16.6 | 144 / 141 |
| `VICTORY_LATE_FENCE=1` | 38.2 | 17.3 | 126 |
| `VICTORY_PARTS_ONE_CALL=1` | 38.2 | 17.2 | 121 |
| `VICTORY_KEEP_HOST_BUFFERS=1` | 37.8 | 16.4 | 145 |
| CPU pinned to one CCD (2 runs) | 37.3 / 38.6 | 16.5 / 17.3 | 142 / 111 |

All within the preset's own spread: none is worth a default here.

- `./setup.sh proton-wineserver` tested end to end in a scratch copy (Proton's
  version carries an `-x86_64` suffix that Valve's tag does not; fixed): it
  builds in about 25 s, and env.sh picks the server up (and drops it with
  `VICTORY_WINE_VIEW_TREE=0`).

### 04:20: patched wineserver on the strix preset

| | avg fps (3 runs) | mean frames > 50 ms |
|---|---|---|
| `strix` preset | 37.3 / 38.3 / 38.6 (38.1) | 140 |
| `strix` + patched wineserver | 37.5 / 38.0 / 37.4 (37.6) | 125 |

No gain on average; about 10 % fewer frames over 50 ms in all three runs. A
mild smoothness option, not a speed one, on this GPU-bound benchmark. The
setup step stays opt-in (`./setup.sh proton-wineserver`).

### 04:35: vkd3d-proton options and a 30 fps cap (strix preset)

| | avg fps | p50 ms | p95 ms | frames > 2x median | frames > 50 ms |
|---|---|---|---|---|---|
| `strix` preset (mean of 3) | 38.1 | 25.5 | 36.8 | ~120 | 140 |
| `VKD3D_CONFIG=recycle_command_pools` | 38.5 | 25.1 | 36.4 | 112 | 114 |
| `VKD3D_CONFIG=single_queue` | 34.9 | 27.6 | 40.9 | 70 | 109 |
| `VKD3D_CONFIG=memory_allocator_skip_clear` | 38.1 | 25.6 | 36.2 | 125 | 130 |
| `VICTORY_FRAME_INTERVAL_MS=33.333` (30 fps cap) | 29.5 | 33.4 | 35.9 | **36** | 90 |

- `single_queue` is 8 % slower: vkd3d-proton's extra Vulkan queues already
  help. `recycle_command_pools` might be a small gain; repeat queued.
- **The 30 fps cap** gives a much steadier picture: frames over twice the
  median fall from ~120 to 36. A choice for smoothness over average frame
  rate, since this cutscene swings between about 30 and 45 fps uncapped.
- The display here is 3840x2160: the `strix` preset's 1920x1080 output scales
  to it exactly 2:1.

### 05:25: quality settings at strix-1440 (Series X, render scale 0.5)

| Setting (with `VICTORY_PRESET=strix-1440`) | avg fps | 1% low | frames > 50 ms |
|---|---|---|---|
| none (reference, 2 runs) | 34.8 / 35.1 | 14.4 / 15.7 | 186 / 183 |
| `VICTORY_LOW_SHADOWS=1024` | 35.4 | 15.2 | 194 |
| `VICTORY_SHADOW_CASCADES=2` | 34.3 | 14.1 | 185 |
| `VICTORY_LOW_VOLUMETRIC=1` | 34.5 | 14.2 | 178 |
| `VICTORY_VOLUMETRIC_QUALITY=1` | 34.4 | 14.7 | 224 |
| `VICTORY_TREE_QUALITY=1` | 34.3 | 14.7 | 184 |
| `VICTORY_GRASS_SHADOWS=0` | 34.4 | 14.8 | 196 |
| `VICTORY_SHADOW_EXTRAS=0` | 34.5 | 15.1 | 193 |
| `VICTORY_TESS_LOW=1` | 34.5 | 14.8 | 183 |

None of them buys anything at half render scale on this GPU (all within
34.3-35.4 against 34.95): the cost is not in shadows, volumetrics,
vegetation or tessellation, so there is no reason to lower them. Most of the
frame scales with the render size, and the rest is fixed-size work (ray
tracing structures, culling, simulation passes).
- `strix` preset, fourth reference: 37.4 (four runs: 37.3, 38.3, 38.6, 37.4;
  mean 37.9).

### 05:40: last repeats; GPU resets and the patched wineserver

- Series S again 35.0, Series X at render scale 0.5 again 32.9; strix-1440 with
  ray tracing off 42.4 (+21 % over 35.0, the same share as on Series S).
- `wsrv-rt-2` ended in a GPU reset: **2 of the 9 runs with the patched
  wineserver reset, against about 4 of 76 without it.** Too few to be sure,
  but enough to keep `./setup.sh proton-wineserver` opt-in.

## Appendix: every run, grouped by configuration

From `tools/strix/summary.py` (cutscene benchmark unless the name says play/prof; "prof" runs carry GPU profiling overhead; first runs after a driver or translation change include compiling). Configurations ending in S are Series S, P... are on the `strix` preset, q-... on `strix-1440`.

| Configuration | runs | avg fps (mean ± spread) | 1% low | p95 ms | frames > 50 ms | failed |
|---|---|---|---|---|---|---|
| base-rt | 3 | 26.1 ± 0.7 | 11.6 | 58.3 | 387 |  |
| wsrv-rt | 2 | 26.4 ± 0.1 | 12.1 | 55.5 | 334 | 1 |
| seriess | 4 | 35.4 ± 0.2 | 16.0 | 39.2 | 145 |  |
| apuwcS | 2 | 35.5 ± 0.1 | 16.4 | 39.0 | 135 |  |
| xrs05 | 2 | 32.9 ± 0.0 | 14.3 | 45.0 | 205 |  |
| uswcS | 2 | 35.2 ± 0.4 | 15.8 | 39.3 | 149 |  |
| uswcX | 1 | 26.4 | 9.9 | 61.5 | 386 |  |
| playS | 1 | 35.2 | 19.8 | 30.2 | 68 |  |
| cs32S | 2 | 33.5 ± 2.2 | 15.8 | 39.4 | 146 |  |
| ps32S | 2 | 32.5 ± 1.7 | 15.4 | 40.5 | 154 |  |
| clusterS | 3 | 36.0 ± 0.2 | 16.3 | 38.2 | 130 |  |
| nortS | 1 | 43.3 | 19.4 | 31.2 | 92 |  |
| xrs06 | 1 | 29.8 | 13.2 | 49.5 | 253 |  |
| bvhlookS | 1 | 35.5 | 16.0 | 39.1 | 147 |  |
| wsrvS | 3 | 36.0 ± 0.5 | 16.7 | 38.3 | 130 |  |
| recplaces1 | 2 | 36.5 ± 0.3 | 16.4 | 38.1 | 136 |  |
| recplaces2 | 1 | 35.7 | 16.3 | 38.6 | 141 |  |
| recranges | 1 | 36.5 | 16.6 | 37.5 | 120 |  |
| combo | 2 | 37.8 ± 0.1 | 16.8 | 36.7 | 129 |  |
| presetStrix | 4 | 37.9 ± 0.6 | 16.5 | 36.9 | 137 | 1 |
| presetStrix1440 | 2 | 35.0 ± 0.2 | 15.1 | 42.3 | 184 |  |
| playStrix | 1 | 37.7 | 20.6 | 28.2 | 51 |  |
| profStrix | 1 | 22.9 | 9.6 | 66.1 | 1288 |  |
| profSeriesS | 1 | 22.0 | 9.3 | 68.1 | 1512 |  |
| PwsrvS | 3 | 37.6 ± 0.3 | 16.7 | 37.1 | 125 | 1 |
| Pccd0S | 2 | 38.0 ± 0.7 | 16.9 | 36.7 | 126 |  |
| PlatefenceS | 1 | 38.2 | 17.3 | 35.7 | 126 |  |
| PpartsoneS | 1 | 38.2 | 17.2 | 36.0 | 121 |  |
| PkeephostS | 1 | 37.8 | 16.4 | 36.3 | 145 |  |
| Ppages0S | 1 | 38.0 | 17.5 | 35.9 | 115 |  |
| PnativegfxS | 1 | 37.5 | 16.9 | 36.5 | 130 |  |
| PpaneloffS | 1 | 37.3 | 16.6 | 37.3 | 135 |  |
| PvkrecycleS | 2 | 38.0 ± 0.6 | 16.9 | 36.6 | 122 |  |
| PvksinglequeueS | 1 | 34.9 | 17.5 | 40.9 | 109 |  |
| PvkskipclearS | 1 | 38.1 | 17.0 | 36.2 | 130 |  |
| Pcap30S | 1 | 29.5 | 16.7 | 35.9 | 90 |  |
| q-shadow1024 | 1 | 35.4 | 15.2 | 42.5 | 194 |  |
| q-cascades2 | 1 | 34.3 | 14.1 | 43.2 | 185 |  |
| q-lowvol | 1 | 34.5 | 14.2 | 41.9 | 178 |  |
| q-volq1 | 1 | 34.4 | 14.7 | 44.0 | 224 |  |
| q-tree1 | 1 | 34.3 | 14.7 | 43.6 | 184 |  |
| q-grass0 | 1 | 34.4 | 14.8 | 42.9 | 196 |  |
| q-shextra0 | 1 | 34.5 | 15.1 | 42.3 | 193 |  |
| q-tesslow | 1 | 34.5 | 14.8 | 42.1 | 183 |  |
| q-nort | 1 | 42.4 | 17.7 | 33.5 | 113 |  |
| nort | 1 | 31.6 | 13.9 | 44.0 | 200 |  |
| playS-pan8 | 1 | 35.6 | 20.2 | 29.9 | 58 |  |
| uswc2S | 0 | - | - | - | - | 2 |
| explore-long | 0 | - | - | - | - | 1 |
| uniformS | 0 | - | - | - | - | 1 |
| sopt191S | 0 | - | - | - | - | 1 |

- The scripted camera turn (`VICTORY_BENCH_PAN`, tried at 0.3 and 0.8) did not move the camera in the boat section: unresolved.
- Last run ended 06:00. The saves were put back from the backup taken before the first run (`local/strix/save-backup/`), so the game resumes where it was left by hand.

## Day session (from 06:50): full quality only

From here every benchmark runs at the settings played by hand: Series X,
2560x1440 output, the default render scale, ray tracing on. Lowering the
render size is not counted as an optimisation.

### 06:55: honest baseline

| Series X, 1440p, full quality | avg fps | 1% low | frames > 50 ms |
|---|---|---|---|
| as shipped (3 runs) | 25.1 / 26.4 / 26.8 (26.1) | 11.6 | 387 |
| + the three translator options | 28.2 / 27.8 (28.0) | 12.1 | 294 |

The translator options are worth **+7 % at full quality**, the picture the
same. That, and the pipelines prepared ahead (stutter), is what made the
game itself faster overnight; the presets' larger gains came from rendering
fewer pixels.

### 07:07: the desktop crashed, and why

- GNOME Shell aborted at 07:07:04 with `amdgpu: The CS has been rejected
  (-12)`, taking the session (and the logged-in desktop) with it, while a
  benchmark ran.
- -12 is `ENOMEM`. This APU's BIOS carve-out ("VRAM") is **512 MB**, and the
  desktop alone holds ~316 MB of it. RADV placed every device-local
  allocation in VRAM first (spilling to GTT only when full), so the game kept
  the carve-out full: the compositor's buffers could not get in. The same
  squeeze is the likely cause of the night's "innocent" GPU resets.
- **Fixed in xmem's driver patch** (`1c4cb48`, `e45964a`): on a GPU without
  dedicated VRAM whose carve-out is under 2 GB, device-local memory types and
  RADV's own VRAM buffers take write-combined GTT (system memory, uncached for
  the GPU) instead. `RADV_APU_CARVEOUT=1` restores the old placement.
- Effect: the carve-out stays at the desktop's ~316-320 MB during a run (it
  reached 460+ MB before); speed unchanged (Series X 26.6, with the options
  28.1).
- `bench.sh` now takes the display from the user manager at each run: the
  queue that outlived the shell had an old X11 cookie.

### 08:00: what the GPU is asked to do per frame (Series X, 1440p)

- Dispatches: **636 on the title's graphics lists, 336 on its compute
  lists** (35 % of dispatches, 23 % of thread groups). All of it runs on one
  host queue.
- Barriers: the title itself asks for 4 a frame; xmem records ~416 barrier
  calls a frame: ~388 texture state transitions (its own state tracking, the
  console having none) and ~27 global UAV barriers.
- The transitions are real hazards, not redundant flips: write->read (UAV to
  shader resource) ~147, upload->read ~74, render target->read ~51,
  read->write ~48, copy source->write ~30 per frame. Read states are already
  combined (0xC0). RADV merges barrier calls with no work between them, so
  joining calls (an old opt-in, removed upstream) would not help here.
- So on one queue the frame is a long chain of short, dependent passes; the
  title's compute work cannot fill the gaps as it does on the console.
  Measuring that with the diagnostics build's GPU timeline next.

### 08:15: async compute, built (commit `6151c58`)

With the title's compute queue carrying a third of the dispatches, and a
frame made of hundreds of short dependent passes on one queue, the one
structural change left is to give that compute work a host queue of its
own, as the console has. `VICTORY_ASYNC_COMPUTE=1` (off by default):

- the title's compute lists record into compute-type host lists (their own
  pools of idle lists, replay lists and preludes; texture states trimmed to
  those a compute queue knows; the one draw xmem might add there, a depth
  plane pass, is left out);
- their submissions go to a host compute queue; both queues keep the one
  submission count, each signalling its own fence, and "what has run" is
  the least completed value of a queue with work outstanding (it can say
  less than has run, never more), so the landing of flights, the recycling
  of preludes and upload memory work as before;
- ordering: the submission lane records behind which host queue's work
  each title fence signal went; a title queue passing a wait on it from the
  other host queue makes its next submission wait for that work on the card.
  Memory-value waits wait for the other queue's last submission.

Also: with the translator options on the fixed driver, a full-quality run
measured 29.0 fps (28.1, 29.0 so far).

### 08:20 – 08:55: getting async compute to run

- First runs: the game's watchdog ended it ~52 s in. With the compute queue
  made but compute lists kept on the direct queue
  (`VICTORY_ASYNC_COMPUTE_LISTS=0`) it ran: the compute lists were the cause.
- xmem's stall watch had printed every thread's stack; symbolised against the
  build's PDB (`llvm-symbolizer`), every list-translating thread waited on
  a descriptor slot lock (`HostHeap::mirror`) held by two threads inside
  `image_fence::before`, which waited for the **direct** fence to reach a
  submission count a compute submission had taken. Fixed: it waits for what
  has run on both queues.
- Next: `a host command list did not reset (E_INVALIDARG)` 60 s in. xmem
  makes command allocators anew every minute, always of the direct type;
  a compute list cannot reset with one. Fixed: refreshed allocators keep
  their list's type.
- With both fixed, the compute queue carries work: about 8 compute and 10
  direct submissions a second during loading.
- Reference so far at full quality with the translator options and the fixed
  driver: 28.1, 29.0, 29.2 fps (cutscene); gameplay 30.1 vs 28.9 without the
  options.

### 09:10: async compute runs, picture correct

- Two more fixes: the completion wait returned at once for a count whose
  signal was still being sent (`image publication fence incomplete`; it also
  broke the default path for one build, caught by a reference run failing
  the same way), and memory-value waits no longer make the other queue's
  work wait on the card when the value is already met in memory (it is
  written there only after the work that wrote it landed).
- `asyncX-6`: a full 3-minute benchmark with the title's compute work on its
  own queue (about 9 compute and 9 direct submissions a frame): **28.6 fps**,
  against 28.1 / 29.0 / 29.2 on one queue: no gain yet. The final frame and
  the screenshots every 20 s match a one-queue run: no corruption.
- Measuring the refined waits now, against reference runs interleaved.

### 09:35: first upstream pull request

- The carve-out fix, alone, on a branch from upstream main:
  [lobomfz/VIctory-xmem#483](https://github.com/lobomfz/VIctory-xmem/pull/483)
  (`fix/apu-carveout-gtt`). For it the rule now covers carve-outs under 1 GB
  only, leaving a Steam Deck's 1 GB as it was (same behaviour here).
- Async compute, measured with the refined waits: 28.7 fps, the same as one
  queue (28.7). The title syncs its queues with ~26 memory-value waits a
  frame, 13 of them met by work still in flight; each now makes one queue
  wait for all of the other's earlier work. Next: wait only for the
  submission that writes the value.

### 09:50: precise async waits, read-only depth for tested depth

- Async compute with waits only for the flight that writes the awaited value
  (0ce797d): 28.9 fps vs 28.6 reference; one run before it ended in a GPU
  reset (device removed, 2 min in), the next ran clean. Card waits between
  the queues stay at ~13.5 a frame: only ~1 value wait a frame was met on the
  same queue. The title's graphics and compute depend on each other too often
  for the second queue to gain: parked.
- `VICTORY_TESTED_DEPTH_READ=1` (draws whose pipeline writes neither depth
  nor stencil keep a writable depth view in the depth read state): host
  barrier calls **1,397 -> 648 a frame**, transitions 1,368 -> 619, and
  28.7 fps vs 28.6. Halving the barriers is worth nothing measurable: the
  frame's GPU time is in the shaders themselves, not in drains between them.
  The barrier-grouping idea is dropped with it.

### 10:15: wide loads and NGG culling: nothing

- `VICTORY_SHADER_OPT=127` (one call for every four dwords of a console
  load): 28.1 (first run, compiling) and 28.6. Nothing, as on the RX 7900 XTX.
- `RADV_PERFTEST=nggc` (the driver's primitive culling, off by default on
  RDNA 3): 27.3 (compiling) and 28.7. Nothing: the frame is not
  geometry-bound.

### 10:15: guarded writes read through (GUARDS, opt in)

- The costliest translated compute programs (vkd3d's timestamp profile) are
  large: up to ~88k SPIR-V instructions, ~17 % of them selects. Most are the
  lowering's guarded writes, `r = select(g, new, old)`, read at once by the
  next instruction under the same guard, which writes `select(g, ..)` again.
- New clean-up pass `GUARDS` (`VICTORY_SHADER_OPT=319` = the usual 63 + 256):
  a value used only where `g` holds (as the new value of a `select(g, ..)` in
  its block, or by arithmetic of its block that is) reads `a` for its operand
  `select(g, a, b)`; the selects between become dead. Exact; the random
  program check runs it, plus two tests of its own.
- First run (all shaders compiled again): 27.9 fps, picture the same.

### 10:15: wide loads and NGG culling

- `VICTORY_SHADER_OPT=127` (console loads read four dwords a call): 28.1
  (first run, translating) and 28.6 vs 28.6 reference: nothing, as upstream
  found on an RX 7900 XTX.
- `RADV_PERFTEST=nggc` (RADV's NGG culling, off by default on RDNA 3):
  27.3 (first run, compiling) and 28.7: nothing.
- (The queue was paused 10:15-11:42 for other work on the machine.)

### 12:50: the GUARDS clean-up pass (opt in, `VICTORY_SHADER_OPT=319`)

- What it does: a value used only where a lane guard holds reads the written
  value of a guarded write under the same guard instead of the select
  between new and old (derivatives excluded, f2df349). Exact; unit tests and
  the random-program check pass.
- Effect on the code: over the 9,968 shaders of a 1-minute run, SPIR-V
  instructions 77.6 M -> 72.7 M (-6.3 %), selects 9.98 M -> 8.42 M (-15.6 %).
- Effect on the frame: 29.0 / 29.1 / 28.9 / 29.0 / 28.9 vs references
  28.0 / 28.7 / 28.6 / 29.0 / 28.8, about +1 % and within run-to-run noise;
  the same picture; one GPU reset in six runs (the base rate). The driver's
  compiler already folds most of what the pass removes. Left opt in.

### 13:20: what the driver makes of the translated shaders (RADV_DEBUG=shaderstats)

- One run with the driver's shader cache and vkd3d's off and
  `RADV_DEBUG=shaderstats` prints ACO's statistics for every pipeline
  (`tools/strix/shaderstats.py <run.log>` sums them up; the threads' output
  interleaves, so a few blocks parse wrong, the medians stand).
- **Scalar registers run out.** 921 of 2,512 compute shaders, 874 of 2,113
  pixel shaders and 221 of 1,722 mesh shaders use all 108 SGPRs and spill
  more into VGPR lanes. The costliest compute programs (~80k instructions,
  36k VALU, **24k SALU**) want ~318 SGPRs before scheduling and spill ~6,000
  times. Almost nothing spills to scratch; occupancy is 16 to 32 waves for
  most, 8 for the largest.
- The console program fit in 106 SGPRs, so the translation roughly triples
  the scalar demand. In the costliest program (vkd3d hash fa3977a04f9da3ce)
  the SPIR-V reads the descriptor heap at 183 different indices and the heap
  size 137 times (index clamps): host descriptors (4 or 8 dwords each) live
  beside the console's own descriptor dwords and the records' lookups.
- Not the REUSE pass (`VICTORY_SHADER_OPT=59`: the same ~6,000 spills, ~315
  SGPRs wanted). Where the scalar values come from, and whether host
  descriptors can be made closer to their use or the console's dwords dropped
  once the host one exists, is the next translator question; it is the most
  concrete lead left for full-quality frame rate.

### 14:30: where the scalar spills come from

- Not the driver's loop-invariant hoisting either: with `nir_opt_licm` off
  (a local switch, since reverted) the compute programs over 50k
  instructions spill as much (~4,300 SGPRs each, ~308 wanted before
  scheduling) and the frame rate is the same (29.1 vs 28.8 reference).
- In the costliest program (ACO dump, `RADV_DEBUG=cs,asm`), 12,771 of ~80k
  instructions are spill traffic (`v_writelane`/`v_readlane`). What the
  spilled values were made by: scalar loads of title data
  (`s_buffer_load_dword`, 774), host descriptors (`s_load_dwordx8`/`x4`,
  ~530 registers), and the records' arithmetic (`s_mul`/`s_xor`/`s_and`,
  the key hash of typed buffers among it, ~840); the rest are re-spills.
- So the values are held because the code uses them far from where they are
  made: NIR's CSE joins every identical descriptor or record load into one,
  and ACO does not rematerialize loads, so it spills. Ways out, none quick:
  ACO rematerializing scalar loads from read-only memory (descriptors,
  records) instead of spilling them; or the translator emitting the record
  lookups so that fewer of their results outlive their block. Upper bound
  for the costliest programs: ~16 % of their instructions.

### 15:10: gameplay, with and without the translator switches

- Boat gameplay, 3 runs each: defaults 28.9, 28.1, 29.0 (28.7); the three
  switches 30.1, 30.9, 31.2 (30.7): **+7 %**, 1 % low 16.3 -> 17.3. PR
  lobomfz/VIctory-xmem#518 updated with them.
