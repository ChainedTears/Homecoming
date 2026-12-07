# Quick start

[Back to README](../README.md)

From download to in the game, then how to send a PortWatch Lab report. Most of the time
goes into a one-time preparation of the game's shaders and pipelines.

## What you need

| | |
|---|---|
| **GPU** | AMD, RDNA 2 or newer. Homecoming is tuned and measured on RDNA 3.5 (Radeon 8060S). Other AMD GPUs run as in VIctory xmem. RDNA 1 and older are not supported. NVIDIA and Intel GPUs are not supported. |
| **RAM** | 16 GB at least (tight: see [RUNNING.md](RUNNING.md#16-gb-of-ram)); 32 GB or more is easier |
| **System** | Linux on x86_64, a recent kernel (we use 7.2; not tried below 6.14), systemd, the Vulkan loader |
| **Proton** | Proton Experimental from Steam (Library, Tools, Proton Experimental, Install), or GE-Proton |
| **Disk** | About 15 GiB free for caches and the Wine prefix |
| **The game** | Your own, lawfully obtained copy: the folder with `game_scarlett_master.exe` and `shaders.rpf`. Homecoming does not include, download or help obtain any game files. |

## 1. Get Homecoming

**One command (recommended):**

```sh
curl -fsSL https://raw.githubusercontent.com/ChainedTears/homecoming/main/get.sh | bash
```

It downloads the newest release from GitHub, checks its SHA-256, puts it in
`~/.local/share/homecoming` (it asks), and runs `install.sh` (step 2), which checks your PC
and asks for your game folder. Then it offers a `homecoming` command and to prepare the
shaders. Run it again, or `homecoming update`, to update: your settings, Wine prefix,
caches and saves are kept.

The `homecoming` command, once added:

| | |
|---|---|
| `homecoming` | a menu of everything below |
| `homecoming play` | play (`homecoming play KEY=VALUE` sets something for one run) |
| `homecoming settings` | change settings: the same list as the in-game menu (F1) |
| `homecoming bench` | a PortWatch Lab benchmark run |
| `homecoming native` | make the native compute programs (RDNA 3.5) |
| `homecoming update` / `check` / `logs` / `uninstall` | the rest |
| `homecoming gui` | the launcher window (GTK 4): the same in one window; `homecoming desktop` adds it to your applications menu |

**Release by hand:** download `homecoming-<version>-linux-x86_64.tar.xz`
and its `.sha256` from the [Releases page](https://github.com/ChainedTears/homecoming/releases),
then:

```sh
sha256sum -c homecoming-*-linux-x86_64.tar.xz.sha256
tar -xf homecoming-*-linux-x86_64.tar.xz
cd homecoming-*/
```

A release holds Homecoming built, its patched RADV driver (Mesa) and its patched
vkd3d-proton. It needs glibc 2.38 or newer (`install.sh` checks).

**From source:** this builds Mesa, vkd3d-proton and Homecoming, which takes a while:

```sh
git clone https://github.com/ChainedTears/Homecoming
cd Homecoming
./setup.sh          # names any missing packages; see docs/BUILD.md
./setup.sh fsr4
```

## 2. Install

```sh
./install.sh
```

It checks your GPU, RAM, kernel, Proton and disk space, asks for your game folder and
writes `run.conf` with a preset for your GPU (`strix` on RDNA 3.5). In a release it then
downloads DXC, DXVK's `dxgi.dll`, `d3dcompiler_47.dll` and the FSR 4 DLLs from their makers
(each checked against a SHA-256 sum) and makes the Wine prefix. `./install.sh --check` only
checks.

On RDNA 3.5 it then offers the native compute programs (recommended: +3.5 % on the 8060S): the
console's own compute programs, rewritten for your GPU from your game files and run in place of
their translations.
`tools/native/make-programs.sh` makes them at any time (about 3 minutes; it needs LLVM 21 or
newer, e.g. the `llvm-21` package, or ROCm) and turns them on in `run.conf`
(`VICTORY_NATIVE_CS_DIR`; `0` turns them off). They are never in a release: they are made from
your copy of the game. Details: [NATIVE-CS.md](NATIVE-CS.md).

## 3. Play

```sh
./run.sh shaders    # once: translates the game's shaders
./run.sh play
```

- The first `play` opens the game, presses Enter by itself, closes, prepares every
  pipeline and opens again. Leave it alone until then: several minutes and about 8 GiB of
  cache, once.
- `F1` opens the settings menu (presets, ray tracing, output size). `F10` in it saves and
  restarts. `F3` hides the panel, `Shift+F3` steps through its sizes.
- Controllers work. Keyboard: W/A/S/D and I/J/K/L for the sticks, Enter/Backspace/X/Y for
  A/B/X/Y; `VICTORY_KBM_PC=1` gives a PC-style layout ([CONTROLS.md](CONTROLS.md)).
- Something wrong? [RUNNING.md](RUNNING.md) has the troubleshooting, and the log of the
  last run is `local/run/last.log`.

## How to submit a PortWatch Lab report

[PortWatch Lab](https://portwatch-vi.xyz/lab/) compares builds by reports from players.
Homecoming is nominated in
[4lwayz/portwatch-vi#454](https://github.com/4lwayz/portwatch-vi/issues/454).

### The Lab's rules

- Render 2560x1440, output 3840x2160.
- Upscaler on Quality (FSR or DLSS on Quality).
- No frame generation of any kind: DLSS FG, FSR FG, AFMF, Smooth Motion and Lossless
  Scaling (lsfg-vk) are not allowed.
- No driver upscaling: RSR and NIS are not allowed.
- A few minutes of normal play in the world.
- A 3840x2160 screenshot in the world with the fps overlay showing, posted in `#evidence` on
  PortWatch's Fluxer server: https://fluxer.gg/OnlxqoHf
- The form asks for average, lowest and highest frame rate, time played, crashes, memory
  used, and how the picture compares with the Series X.

### 1. Run the Lab benchmark

```sh
./run.sh play VICTORY_BENCH=rt VICTORY_BENCH_MINUTES=10
```

(`VICTORY_BENCH=nort` for ray tracing off.) For this run only, it sets the Lab's
settings over yours: the Series X profile, FSR on Quality to a 3840x2160 output (2560x1440
rendered; FSR 4, or FSR 3.1 where it falls back, and the panel names which), no frame generation, the intro movies skipped and the full panel showing. Your
preset does not change it. The game draws its own 3840x2160 image whatever your screen's
size, so no gamescope or VSR is needed.

- For the first minute the game presses Enter once a second to get through the start
  screens. Then **play normally in the world** until the time is up. The figures
  leave out that first minute; loading screens or menus after it are counted, so stay in the
  world.
- If the game has no save yet (you have never started it), the benchmark first goes through
  its first-start screens by itself (the notices, and the two boxes to tick before Confirm),
  then times the story's opening from when it appears. For figures others can compare, play
  until the game has saved, then run the benchmark again.
- When the time is up the game saves a screenshot of the last frame, panel included, and
  closes. It then starts again with your own settings; close it if you are done.
- Leave native compute off (the default) unless you mean to test it; if it is on, say so in
  your notes.
- Make sure nothing outside the game adds frame generation or upscaling: no lsfg-vk profile,
  no gamescope upscaling, no AFMF.

Everything is in `local/benchmark/<date>-rt/`:

| File | What it is |
|---|---|
| `screenshot.png` | 3840x2160, in the world, with the panel |
| `bench_results.txt` | The form's answers, field by field, and the questions only you can answer |
| `bench_stats.txt` | The raw figures |

### 2. Post the screenshot

Post `screenshot.png` in `#evidence` on [PortWatch's Fluxer](https://fluxer.gg/OnlxqoHf). The
bot reacts to a 4K image. Right-click your message, choose *Copy message link*.

### 3. Fill in the form

Open https://portwatch-vi.xyz/lab/#report, tick that you followed the rules for the whole
test, and copy from `bench_results.txt`:

| Form field | What to enter |
|---|---|
| Build | Homecoming. If it is not in the list yet, it is still waiting for endorsements: do not pick another build; file your figures with our [Report your run](https://github.com/ChainedTears/Homecoming/issues/new?template=test-report.yml) form instead, so they are ready when it opens |
| Version | The `Version` line (a commit, or the release's name) |
| My PC | Graphics card, processor and RAM from the `PC` lines; System: Linux |
| Upscaler | FSR, Quality |
| Ray tracing | On for `VICTORY_BENCH=rt`, Off for `nort` |
| Time played, Crashes | The `Time played` and `Crashes` lines |
| Average, Lowest, Highest | The `Average`, `Lowest` (slowest whole second) and `Highest` (quickest whole second) lines |
| Frame-time log | Leave empty: this benchmark does not record one |
| Video memory used, RAM used by the game | The `Memory` lines (peaks of the game's own process) |
| Ran out of memory, RAM full | Your own answer: heavy stutter, missing textures, a warning, the PC paging to disk |
| Compared with the Series X | Your own judgement, part by part |
| Screenshot link from #evidence | The message link from step 2 |
| Notes | The `Notes` line, plus your distribution, kernel and Proton version |

### Reading the panel

The panel at the top of the screen is the fps overlay the Lab asks for. Its first line is the
current FPS and frame time, then `VIctory <build> | <profile> | <render size> -> <output
size> [<upscaler>] | <frame generation>`: in a Lab run it should read `2560x1440 -> 3840x2160`
with FSR and no frame generation. Below that: the CPU, GPU and RAM, a frame-time graph,
`1% low` and hitches, video memory used against the budget (`VRAM`) and the game's
`Working set` (its RAM). The benchmark's own figures, in `bench_results.txt`, are what go into
the form.

## More

- [RUNNING.md](RUNNING.md): settings, presets, controls, the benchmark, troubleshooting
- [STRIX-HALO.md](STRIX-HALO.md): the Ryzen AI Max presets and what mattered
- [LEDGER.md](LEDGER.md): what still costs, and every measured gain
- [NATIVE-CS.md](NATIVE-CS.md): the console's compute programs run natively (experimental)
