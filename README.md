<p align="center">
  <img src="docs/assets/banner.png" alt="Homecoming: console GPU code, back on native silicon. Linux, AMD, RDNA 3.5. 651 of 2,682 compute programs run native; the rest translated, as in VIctory xmem" width="100%">
</p>

# Homecoming

> **Coming: a macOS build for Apple Silicon.** It is planned and starts in a private
> repository; this one stays Linux and AMD.

**Homecoming runs an Xbox Series title on Linux with an AMD GPU, tuned for RDNA 3.5
(Ryzen AI).** Its main idea: the console's GPU is RDNA 2, so part of the title's own GPU
code can run natively instead of being translated. Today 651 of its 2,682 compute
programs are rewritten for RDNA 3.5 and run as the console's own code; the rest are
translated, as in VIctory xmem. As far as we know, no other build does this.

Nothing from the game ships: the native programs are made on your PC from your own copy,
with one command (`tools/native/make-programs.sh`, offered by `install.sh`). The native
path is optional, and recommended on RDNA 3.5.

> **Homecoming is built on [VIctory](https://github.com/Marvisak/VIctory) and
> [VIctory xmem](https://github.com/lobomfz/VIctory-xmem).** VIctory, by Marvisak
> and its contributors, made the game run on a PC. VIctory xmem, by lobomfz and
> its contributors, brought it to Linux and AMD GPUs, with a patched RADV (Mesa's
> AMD Vulkan driver) that hands the GPU the game's memory the way the console shares
> it. Almost all of the code in this repository is theirs, and their history and
> authorship are kept here in full. Homecoming is a fork of VIctory xmem. See
> [CREDITS.md](CREDITS.md) for everyone whose work this is.

**Try it,** in one command (it asks before it installs anything, and never downloads the game):

```sh
curl -fsSL https://raw.githubusercontent.com/ChainedTears/homecoming/main/get.sh | bash
```

It installs a `homecoming` command and, on desktops with GTK 4, the launcher: play, settings,
the PortWatch Lab benchmark and updates in one window (`homecoming gui`).

<p align="center">
  <img src="docs/assets/launcher.png" alt="The Homecoming launcher: the Play page, with the game folder, preset, native compute and output, a Play button, and the strip of compute programs that run native" width="85%">
</p>

Step by step, and how to send a PortWatch Lab report: [docs/QUICKSTART.md](docs/QUICKSTART.md).
**Every measurement:** [docs/LEDGER.md](docs/LEDGER.md).

**Gameplay clip:** _link to come_ (game footage is never committed to this repository).

| GPU | Status |
|---|---|
| Radeon 8060S / 8050S (Ryzen AI Max, "Strix Halo", RDNA 3.5) | Measured on a Ryzen AI Max+ 395; `strix` and `strix-1440` presets; native compute |
| Radeon 890M / 880M / 860M / 840M (Ryzen AI, RDNA 3.5) | The generation Homecoming targets; not measured yet |
| Other AMD RDNA 2, 3 and 4 (Radeon RX 6000, 7000, 9000; Steam Deck; 780M) | Runs as in VIctory xmem, translated only; not measured by Homecoming |
| RDNA 1 and older, NVIDIA, Intel | Not supported |

On the Radeon 8060S (details below):

- PortWatch Lab settings (rendered at 1440p, upscaled to 4K with FSR 4 Quality, ray tracing
  on, no frame generation), in the game world: 20.7 fps average, 12.2 fps 1 % low. Upstream
  VIctory xmem on the same PC and settings: 15.1 fps average, 8.6 fps 1 % low.
- Opening cutscene: 26.8 to 27.0 fps with the game's own 30 fps cap, 31.0 fps without it.
- The native programs add 3.5 % (32.1 fps without the cap; measured with 578 of them).
- The `strix` preset (the Series S picture): about 37.7 fps, measured before the cap was kept.

## How it works

The title is a GDK title built for the Xbox Series. VIctory loads its executable on a PC
and stands in for the console-only system libraries it calls, including D3D12.X, the
console's Direct3D 12, whose calls become ordinary D3D12. On Linux, Proton runs it and
vkd3d-proton turns the D3D12 into Vulkan for RADV.

The title ships its shaders already compiled to RDNA 2 machine code. VIctory translates
that code to DXIL, vkd3d-proton turns the DXIL into SPIR-V, and RADV compiles it again
for the PC's GPU. The translation is faithful, but it comes out four to six times larger
than the console's code, and translated compute programs that spill over 1,000 registers run
a median 28 % slower ([docs/LEDGER.md](docs/LEDGER.md)).

The native path skips that chain for compute. It rewrites each program's RDNA 2
instructions for RDNA 3.5 (gfx1151), points its resource lookups at the PC's descriptors,
and the patched RADV loads the result in place of the translation. Each program is
qualified only after its output matched the translation's word for word on the GPU, run
by run (`VICTORY_NATIVE_CHECK`). Details: [docs/NATIVE-CS.md](docs/NATIVE-CS.md).

Tests: over 1,200 unit tests (`cargo test`), the shader translator's among them;
`cargo xtask policy`, which keeps anything from the game out of the repository; and a GPU
test that runs a console-style compute program through the rewriter and the patched RADV
(262,144 threads, 0 wrong).

## Why RDNA 3.5

Homecoming is about bringing that code home: running the console's own GPU code on the
AMD GPUs that speak nearly the same language. The first target is RDNA 3.5, the Ryzen AI
APUs (Radeon 8060S/8050S "Strix Halo", 890M/880M "Strix Point", 860M/840M "Krackan
Point"), where the game is GPU-bound and every shader instruction counts.

This repository contains source code only. Use only a lawfully obtained copy of the game;
the project does not help obtain it and does not support unlawfully obtained copies.

## Where it stands

| | |
|---|---|
| **Runs the game** | Yes, as VIctory xmem does, on Linux with an AMD GPU. |
| **Tuned for Ryzen AI Max (Strix Halo)** | `strix` and `strix-1440` presets, a RADV fix for APUs with a small VRAM carve-out, and measurements of what helps on this hardware: [docs/STRIX-HALO.md](docs/STRIX-HALO.md). |
| **Console compute code run natively** | Optional, recommended on RDNA 3.5 (`VICTORY_NATIVE_CS_DIR`): 651 compute programs run as the console's own code, rewritten from your game files and checked against the translation on the GPU, +3.5 % uncapped: [docs/NATIVE-CS.md](docs/NATIVE-CS.md). |

## Performance on Ryzen AI Max+ 395 (Radeon 8060S)

### PortWatch Lab settings

The settings PortWatch's Lab ranks builds at: Series X profile, 2560x1440 rendered to a
3840x2160 output, FSR 4 Quality, ray tracing on, no frame generation (`./run.sh play
VICTORY_BENCH=rt`, [docs/QUICKSTART.md](docs/QUICKSTART.md)). 3 minutes per run, self-reported.

| | avg fps | 1 % low | p50 frame | p99 frame |
|---|---|---|---|---|
| in the world (the first stretch with the HUD, on the boat), 2026-12-06 | 20.7 | 12.2 | 48.2 ms | 82 ms |
| same, native compute on | 20.8 | 11.1 | 48.0 ms | 90 ms |
| opening cutscene, 2026-12-05 | 17.0 | 8.1 | 57.0 ms | 124 ms |

At 4K most of the frame is pixel work, so native compute changes little there (one run each).

### Cutscene benchmark, 1706x960 to 1440p

Measured with the cutscene benchmark (`tools/strix/bench.sh`), Series X profile, ray tracing
on, the translator options of the `strix` presets, December 2026. The title asks for a frame
every 33.3 ms there, so the average cannot pass 30 fps; Homecoming keeps that cap.

| | avg fps | 1 % low | p50 frame | p99 frame |
|---|---|---|---|---|
| capped (default) | 26.8 to 27.0 | 12.1 to 12.3 | 34.4 ms | 81 to 82 ms |
| capped, 338 compute programs native | 26.9 to 27.2 | 12.2 to 13.1 | 34.0 to 34.3 ms | 76.5 to 82 ms |
| uncapped (`VICTORY_FRAME_INTERVAL_MS=0`), 2026-12-06 | 30.6 to 31.6 (31.0) | 13.4 to 13.6 | 31.1 to 31.8 ms | 73 to 75 ms |
| uncapped, 578 compute programs native, 2026-12-06 | 31.9 to 32.5 (32.1) | 13.7 to 14.3 | 29.9 to 30.6 ms | 70 to 73 ms |

- Faster presets: `strix` (Series S profile) ~37.7 fps and `strix-1440` (render scale 0.5)
  ~34.8 fps, measured before the cap was kept; see [docs/STRIX-HALO.md](docs/STRIX-HALO.md).
- Uncapped, frame times spread more (standard deviation 11.4 ms against 10.0 ms capped):
  light scenes run faster while the heavy ones stay as slow, which on a fixed 60 Hz display
  can look less even than a steady 30.
- The GPU is the limit: busy ~99 % at ~2.75 GHz, 77 to 80 °C, ~129 W, with no throttling
  difference between runs.
- Where the frame goes, per frame (xmem's own timestamps, serialized): compute ~38 ms in
  ~2,300 dispatches, mesh draws ~15 ms in ~2,200 (they drive the dips), other draws ~6 ms,
  xmem's own GPU work ~1.3 ms.
- The uncapped rows are 3 alternating pairs of runs (translated, native); the capped rows are
  from 2026-12-05, before the alias copies were removed.
- What still costs, and every measured improvement: [docs/LEDGER.md](docs/LEDGER.md).

## Quick start

```sh
./setup.sh
./install.sh
./run.sh shaders
./run.sh play
```

- **`install.sh`:** checks your PC, asks for your game folder and picks a preset.
  Step by step: [docs/QUICKSTART.md](docs/QUICKSTART.md).
- **First `play`:** it prepares the game's pipelines (several minutes, once).
- **On a Ryzen AI Max:** choose the `strix` preset in the `F1` menu.

Requirements, settings, presets, controls, the benchmark and troubleshooting
are in [docs/RUNNING.md](docs/RUNNING.md).

## Documentation

| | |
|---|---|
| [docs/QUICKSTART.md](docs/QUICKSTART.md) | From a release or the source to in the game; sending a PortWatch Lab report |
| [docs/RUNNING.md](docs/RUNNING.md) | Requirements, building, running, configuration, presets, controls, benchmark |
| [docs/STRIX-HALO.md](docs/STRIX-HALO.md) | Ryzen AI Max: presets, measurements, what mattered |
| [docs/OVERNIGHT.md](docs/OVERNIGHT.md) | The full tuning log behind those findings, run by run |
| [docs/LEDGER.md](docs/LEDGER.md) | The goal (only the hardware between the game and the hardware), the overheads left, and every measured improvement |
| [docs/NATIVE-CS.md](docs/NATIVE-CS.md) | Running the console's compute programs as native RDNA 3.5 code |
| [docs/SETTINGS.md](docs/SETTINGS.md) | Every setting |
| [docs/BUILD.md](docs/BUILD.md) | Build details and versions |
| [docs/CONTROLS.md](docs/CONTROLS.md) | Keyboard, mouse and controllers |
| [docs/DIAGNOSTICS.md](docs/DIAGNOSTICS.md) | Diagnostics build, captures, profiling |

## Patches

The changes to Mesa, vkd3d-proton and Wine are in `patches/`.

- Edit under `deps/<name>`, rebuild with `./setup.sh <name>`, and save with
  `tools/patch.sh <name>`.
- `patches/mesa.patch` includes the experimental native compute path. It does
  nothing unless `RADV_NATIVE_DIR` is set.

## Repacks and third-party distributions

This project does not collaborate with, endorse or support repacks that include
proprietary code, assets, keys or cracks. Such a package is not this project,
and problems it causes are out of scope. Do not ask for, link to or distribute
them.

If you share a build, share this repository's source only and let each user
supply their own copy. Do not put proprietary files in a release archive.

## Credits

[VIctory](https://github.com/Marvisak/VIctory) by Marvisak and contributors.
[VIctory xmem](https://github.com/lobomfz/VIctory-xmem) by lobomfz and
contributors. The forks between them, and every author in this repository's
history, are listed in [CREDITS.md](CREDITS.md).

## License

GPL-3.0-or-later, as VIctory and VIctory xmem. See [LICENSE](LICENSE).
