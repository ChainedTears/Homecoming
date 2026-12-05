# Homecoming on an AMD Ryzen AI Max (Radeon 8060S, "Strix Halo")

[Back to README](../README.md)

Notes from tuning this project (on its former `strix-halo` branch) on one Ryzen AI Max+ 395 with
128 GB of unified memory. The full log, with every run, is
[OVERNIGHT.md](OVERNIGHT.md).

## Quick answer

In the F1 menu (or `run.conf`), choose a preset:

| Preset | What it is | Measured (cutscene benchmark) |
|---|---|---|
| `strix` | Series S profile (1280x720 rendered, 1920x1080 output), ray tracing on, three translator options | 37.3 / 38.3 fps cutscene, 37.7 gameplay (Series X default: 25.1) |
| `strix-1440` | Series X profile at half render scale (1280x720 rendered, 2560x1440 output), ray tracing on, the same translator options | 34.8 fps cutscene |

The first start after choosing one prepares every pipeline again (about
five minutes, once).

For a steadier picture rather than a higher average, add
`VICTORY_FRAME_INTERVAL_MS=33.333` (a 30 fps cap): with the `strix` preset,
frames slower than twice the median fall from about 120 to 36 in the
3-minute benchmark. On a 3840x2160 screen the `strix` preset's 1920x1080
output scales exactly 2:1.

## What mattered on this machine

- **The GPU is the limit.** During a run it holds 2871 of 2900 MHz at
  98 % busy; the CPU waits on it for most of each frame. The SMU's DRAM
  counters suggest it is shader execution, not memory bandwidth, that limits.
- **Render size** is the biggest lever: Series S, or Series X at render scale
  0.5, are about +30-40 % over Series X's default.
- **Translator options** (`VICTORY_CLUSTER_GUEST_LOADS=1`,
  `VICTORY_RECORD_PLACES=1`, `VICTORY_RECORD_RANGES=1`): about +6.5 %
  together, the picture unchanged.
- **Ray tracing** costs about 18 % of the frame; the presets keep it on.
- **Stutter while playing** came mostly from pipelines met for the first time:
  the game knew 60,683 after the first run and 94,299 after an hour of play;
  each new one is compiled during play. They are prepared at the next start.
- Not helpful here: the APU memory type (`VICTORY_APU_WC`, an experiment),
  wave32 for compute, wave32 for pixels (slower), `VICTORY_BVH_LOOKAHEAD`.
  `VICTORY_UNIFORM_GUEST_LOADS=1` and `VICTORY_SHADER_OPT=191` hung the GPU.
- **GPU resets** happen now and then (about 1 run in 12 overnight, at
  different settings), always with the game's own context named innocent;
  see [OVERNIGHT.md](OVERNIGHT.md).

## Tools

- `./setup.sh proton-wineserver`: Proton Experimental's wineserver with memory
  views found by address (`patches/proton-wineserver.patch`, from SlaktarnVI);
  `env.sh` uses it while it matches the installed Proton. Here: no average
  gain, about 10 % fewer frames over 50 ms (3 runs each), but 2 of its 9 runs
  ended in a GPU reset against about 4 of 76 others: keep it opt-in until
  that is understood.
- `tools/strix/bench.sh <label> [rt|nort] [VAR=value ...]`: one unattended
  benchmark with this PC's settings: it loads the last save, waits for the
  world, records frame times and stutter figures, and closes. Results in
  `local/strix/results.tsv`. `tools/strix/queue.sh` runs a list of them.
  Before each run the saves are put back from
  `local/strix/save-backup/baseline.tar.gz` (`BENCH_SAVE=<name>`: from
  `<name>.tar.gz`); saves written since the last run, by playing in between,
  are first kept in `local/strix/save-backup/kept-<time>.tar.gz`. To
  benchmark a spot of your own: save there, then copy the newest
  `kept-*.tar.gz` (after the next run) or pack `local/data/7952987A/saves`
  and `storage` yourself into `save-backup/<name>.tar.gz`.
- In the game, `VICTORY_BENCH_WORLD=1`, `VICTORY_BENCH_SHOTS`,
  `VICTORY_BENCH_PAN`/`_WALK`, `VICTORY_BENCH_OWN=1`, `VICTORY_BENCH_ONCE=1`
  (see the commit messages) make the built-in benchmark usable unattended.
- `VICTORY_MESA=` and `VICTORY_PREFIX=` run one benchmark on another driver
  build or Wine prefix (for example vkd3d-proton built with
  `-Denable_profiling=true`, for `VKD3D_TIMESTAMP_PROFILE`).

No game files, screenshots or captures are in this repository.
