# Homecoming

> **Homecoming is built on [VIctory](https://github.com/Marvisak/VIctory) and
> [VIctory xmem](https://github.com/lobomfz/VIctory-xmem).** VIctory, by Marvisak
> and its contributors, made the game run on a PC. VIctory xmem, by lobomfz and
> its contributors, brought it to Linux and AMD GPUs, with a patched RADV that
> hands the GPU the game's memory the way the console shares it. Almost all of
> the code in this repository is theirs, and their history and authorship are
> kept here in full. Homecoming is a fork of VIctory xmem. See
> [CREDITS.md](CREDITS.md) for everyone whose work this is.

The console's GPU is RDNA 2. Its shaders were compiled to RDNA 2 machine code,
and today that code reaches the PC's GPU the long way round: translated to
DXIL, then to SPIR-V, then compiled again by the driver. The translation is
faithful, but it comes out four to six times larger than the console's own
code.

Homecoming is about bringing that code home: running the console's own GPU
code on the AMD GPUs that speak nearly the same language. The first target is
RDNA 3.5 (the Ryzen AI APUs: Radeon 8060S/8050S "Strix Halo", 890M/880M "Strix
Point", 860M/840M "Krackan Point"), where the game is limited by the GPU and
every shader instruction counts.

This repository contains source code only. Use only a lawfully obtained copy of
the game; the project does not help obtain it and does not support unlawfully
obtained copies.

## Where it stands

| | |
|---|---|
| **Runs the game** | Yes, as VIctory xmem does, on Linux with an AMD GPU. |
| **Tuned for Ryzen AI Max (Strix Halo)** | `strix` and `strix-1440` presets, a fix for APUs with a small VRAM carve-out, and measurements of what helps on this hardware: [docs/STRIX-HALO.md](docs/STRIX-HALO.md). |
| **Console compute code run natively** | Experimental (`VICTORY_NATIVE_CS`): 583 of the title's compute programs run as the console's own code, rewritten for RDNA 3.5 and checked against the translation on the GPU, for about +2 % uncapped: [docs/NATIVE-CS.md](docs/NATIVE-CS.md). |

## Quick start

```sh
./setup.sh
./run.sh shaders
./run.sh play
```

- **First run:** it asks for your game folder.
- **First `play`:** it prepares the game's pipelines (several minutes, once).
- **On a Ryzen AI Max:** choose the `strix` preset in the `F1` menu.

Requirements, settings, presets, controls, the benchmark and troubleshooting
are in [docs/RUNNING.md](docs/RUNNING.md).

## Documentation

| | |
|---|---|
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
