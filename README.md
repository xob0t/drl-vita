# jhc-vita

A PlayStation Vita port of **Jupiter Hell Classic** powered by the open-source **DRL** engine ([chaosforgeorg/drl](https://github.com/chaosforgeorg/drl), Free Pascal) and [fpcvalkyrie](https://github.com/chaosforgeorg/fpcvalkyrie), cross-compiled with **Free Pascal 3.2.4 (`arm-embedded`)** and running on **vitaGL** (native Cg shaders), **SDL3**, **SDL3_mixer**, and **Lua 5.1.5**.

> **Important — No Game Assets Included**
>
> This repository contains **zero copyrighted game assets**. You must supply your own `core.wad`, `jhc.wad`, `config.lua`, and `font.dat` from your Steam installation of **Jupiter Hell Classic**.
>
> The current port targets **DRL engine `0.10.12`** (matching Jupiter Hell Classic **EA DEMO `0.14D`**). Because DRL's Lua API evolves between releases, the compiled engine tag (`0_10_12`) must match the engine version of your game data (see `version.txt` in your game directory).

---

## Status

| Target | Result | Measured Performance & Memory |
| --- | --- | --- |
| **Real PS Vita hardware** | **Verified** — Boots cleanly into title screen, menus, native Vita IME, Callisto L1 gameplay, audio, and saves with zero crashes | Locked **60 FPS** on the title screen, main menu, Callisto L1 exploration, combat, and inventory at `444/222/222/166 MHz`; **~23–33 s** cold boot to title (was ~57 s); **~22.5 MB** newlib heap used (`70.6 MB` free), `31 MB` user / `8 MB` CDRAM / `8 MB` PHYCONT OS headroom |
| **Vita3K** | **Verified** — Full playthrough of title screen, class/difficulty selection, IME, Callisto L1 combat, inventory/equipment, audio, and Save & Quit | Locked **60 FPS**, 100% `runtime.log` parity with native Linux build, zero errors/warnings |

---

## Installing on PS Vita

### Prerequisites

1. A PS Vita / PS TV running custom firmware (HENkaku / VitaShell).
2. **`ur0:data/libshacccg.suprx`** installed on your Vita (required by vitaGL to compile the native Cg shaders at runtime). Install it using **ShaRKBR33D** or by extracting it from PlayStation Mobile Runtime.
3. Your own copy of **Jupiter Hell Classic** (Steam, engine version `0.10.12` / `EA DEMO 0.14D`).

### Setup Steps

1. Copy the following four files from your Steam installation of Jupiter Hell Classic into `ux0:data/jhc/` on your PS Vita:
   - `core.wad`
   - `jhc.wad`
   - `config.lua`
   - `font.dat`
2. Transfer and install `jhcvita.vpk` (TITLE_ID **`JHCV00001`**) via VitaShell.
3. Launch **Jupiter Hell Classic** from the LiveArea.

While the game data loads, the port shows its own loading screen (the LiveArea `pic0.png` with a "LOADING..." bar) instead of vitaGL's stock splash.

Saves and logs are written under `ux0:data/jhc/` (saves in `ux0:data/jhc/user/jhc/save`, engine logs in `ux0:data/jhc/runtime.log` and `ux0:data/jhc/stdout.log`).

> **Note for Vita3K users:** Install `jhcvita.vpk` and place the same four files in Vita3K's `ux0/data/jhc/` directory.

### Tile Size

The map uses **1.5× tiles** by default on Vita (the `Automatic` setting). Change it in the in-game settings under **Tile size multiplier** (`Automatic`, `x1`, `x1.5`, `x2`, `x3`, `x4`).

---

## PS Vita Controls

The port displays PlayStation button prompts (`X`, `O`, `Sq`, `Tr`, `L`, `R`, `Sel`, `Start`) and maps `L` / `R` to DRL's `RUN` / `ALT` modifiers by default so every action is reachable without L2/R2 or clickable sticks.

### Primary Controls

| Input | Gameplay | Menus & Overlays |
| --- | --- | --- |
| **Cross (`X`)** | Move in Left Stick direction / Wait in place | Confirm / Select |
| **Circle (`O`)** | Action / Use / Pickup / Enter stairs (`R + Circle`: Alt-Pickup) | Cancel / Back |
| **Square (`Sq`)** | Fire (`R + Square`: Alt-Fire) | Swap item (Inventory/Equipment) |
| **Triangle (`Tr`)** | Reload (`R + Triangle`: Alt-Reload) | Drop item (Inventory/Equipment) |
| **Left Stick** | Choose movement / aim direction (`L + Stick`: Run) | Navigate |
| **Right Stick** | Move targeting / look cursor | — |
| **D-pad** | Move targeting cursor (`L + D-pad`: Use Quickslots 1–4) | Navigate |
| **L** | Run & Quickslot modifier (`RUN`) | Quickslot modifier |
| **R** | Aim & Alternate modifier (`ALT`) | Alternate action modifier |
| **Start** | Open Player screen (Inventory, Equipment, Traits, Character) | Close Player screen |
| **Select** | Open In-Game Menu / Pause | Back / Pause |

### PS Vita Handheld Modifier Chords

Because the PS Vita lacks L2/R2 and clickable L3/R3 buttons, five dedicated gameplay chords are built in:

| Chord | Action |
| --- | --- |
| **`L + Triangle`** | Swap equipped weapon |
| **`L + Circle`** | Use active skill |
| **`L + Square`** | Unload weapon |
| **`R + D-Left`** | Select previous target |
| **`R + D-Right`** | Select next target |

### Inventory & Equipment Chords

| Chord | Action |
| --- | --- |
| **`L + D-pad`** | Assign / mark Quickslot (1–4) |
| **`R + Cross`** | Inspect item ("more" details) |
| **`R + Triangle`** | Unload and drop item |

---

## Repository Layout

| Directory | Purpose |
| --- | --- |
| [`fpc-toolchain/`](fpc-toolchain/) | `Dockerfile`, `dockerignore`, and `fpc-vita.patch` to build the Free Pascal 3.2.4 `arm-embedded` cross-compiler Docker image on top of VitaSDK |
| [`vita/`](vita/) | PS Vita build scripts, LiveArea art generator (`livearea.py` / `template.xml`), static symbol-table generator (`gen_symtab.py` / `vitalibs.c`), Pascal/C runtime shims (`vitart.pas`, `vitaos.pas`, `vitafs.c`, `main.c`), boot loading screen (`vitaboot.c`), opt-in profiler (`vitaprof.c` / `vitaprof.h` / `vitaprof.pas`), and patches (`drl-vita.patch`, `fpcvalkyrie-vita.patch`, `lua51-64bit-chunk.patch`) |
| [`hello/`](hello/) | Standalone 38-test Free Pascal RTL, hard-float ABI, and Vita file I/O verification VPK (`FPCV00001`) |
| [`native/`](native/) | Native Linux x86_64 DRL build container, WAD inspector (`vdfls.py`), and GDB helper (`err.gdb`) for verifying engine/data compatibility |
| [`docs/`](docs/) | Step-by-step build instructions ([`BUILDING.md`](docs/BUILDING.md)) and deep technical architecture notes ([`ARCHITECTURE.md`](docs/ARCHITECTURE.md)) |

---

## Building from Source

The entire build runs reproducibly inside Docker with no host toolchain setup required. At a high level:

1. Clone `fpcsrc` (`release_3_2_4`), `drl` (`0_10_12`), `fpcvalkyrie` (`0_10_12`), `SDL_mixer` (`516f7ebd`), and Lua `5.1.5` into a workspace alongside this repository.
2. Apply `fpc-toolchain/fpc-vita.patch` and build the `fpc-vita` Docker image.
3. Cross-compile patched Lua 5.1.5 (`vita/build-lua51.sh`) and `libSDL3_mixer.a` (`vita/build-sdl3mixer.sh`).
4. *(Optional)* Run `python3 vita/livearea.py` (requires Pillow) to download public Steam store art for AppID `3126530` into gitignored `vita/livearea/` and generate the 8-bit indexed LiveArea PNGs (`icon0.png`, `bg0.png`, `gate.png`, `pic0.png`).
5. Apply `vita/fpcvalkyrie-vita.patch` and `vita/drl-vita.patch`, then run `vita/build.sh` inside `fpc-vita` to produce `vita/out/jhcvita.vpk` (automatically packing LiveArea artwork if present).

See **[`docs/BUILDING.md`](docs/BUILDING.md)** for the complete, copy-pasteable build walkthrough (including headless builds, regenerating `vitalibs.c`, and running the `hello/` self-test suite).

---

## Technical Highlights

- **Free Pascal 3.2.4 `arm-embedded` on PS Vita**: Custom patches for Thumb/ARM interworking (`tf_needs_symbol_type`), strict 8-byte AAPCS stack alignment for real Cortex-A9 NEON instructions, generic `rtl/embedded` OS hooks, and a malloc-backed runtime shim (`vitart.pas` / `vitaos.pas` / `vitafs.c`).
- **64-bit Lua 5.1 bytecode on 32-bit ARM**: Patched PUC Lua 5.1.5 (`lundump.c`) reads 64-bit `size_t` headers and string lengths directly from the PC WADs without re-packaging game data.
- **Zero-`dlopen` Static Symbol Tables**: `vita/gen_symtab.py` generates sorted O(log N) binary-search tables in `vita/vitalibs.c` for SDL3 (`274/274`), SDL3_image (`15/15`), SDL3_mixer (`84/84`), and vitaGL (`168` direct + shims).
- **Native Cg vitaGL Renderer**: All 14 shaders compiled directly as Cg via `GL_CG_VERTEX_SHADER_EXT` / `GL_CG_FRAGMENT_SHADER_EXT`, replacing OpenGL 3.3 features absent from vitaGL (`usamplerBuffer` → 2D RGBA8 3-band console texture, `sampler3D` → 256×16 2D strip trilinear LUT, MRT → single-pass sprites, `GL_INT` → `GL_FLOAT` conversion).
- **60 FPS on Real Hardware**: Native 960×544 rendering straight to the default framebuffer (1280×720 logical layout), console quads batched for non-empty cells and rebuilt only when cells change, `SpriteMap` viewport culling with a cached light map, early `discard` in the sprite shaders, `Sleep(0)` frame pacing on VSync, and 64 KiB buffered WAD reads for faster boot. A `PROFILE=1` build adds an on-device microsecond profiler (`ux0:data/jhc/perf.log`).
- **Custom Boot Screen**: `vita/vitaboot.c` replaces vitaGL's built-in splash with `pic0.png` plus a "LOADING..." bar (or a generated title card when the VPK has no LiveArea art) for the whole boot.
- **Zero-Idle-RAM OGG Streaming & Real-Hardware Fixes**: Pure-C 16 KiB buffered WAD slice streaming (`vita_sdl_io_from_file_slice`) keeps SDL3's audio thread out of Pascal TLS, and unpacked particle/sound records prevent Cortex-A9 VFP `vldr` alignment faults.

For full implementation details, see **[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)**.

---

## Known Limitations & Roadmap

- **Engine / Data Version Matching**: This build targets DRL `0_10_12` (Jupiter Hell Classic `EA DEMO 0.14D`). Future JHC updates that bump the engine version will require rebasing `vita/drl-vita.patch` and `vita/fpcvalkyrie-vita.patch` onto the corresponding upstream tags.
- **Single-Pass Rendering (No Bloom)**: Emissive glow/bloom (`FGlow`) is disabled by default because vitaGL does not support MRT (`glDrawBuffers`). An optional two-pass bloom mode may be explored later.
- **LiveArea Artwork**: No copyrighted artwork is committed to this repository. Run `python3 vita/livearea.py` before `vita/build.sh` to fetch public Steam store art (AppID `3126530`) into gitignored `vita/livearea/` and pack `icon0.png`, `bg0.png`, `gate.png`, `pic0.png`, and `template.xml` into `jhcvita.vpk`. Without it the VPK installs with a default bubble and the boot screen falls back to a generated title card.

---

## License & Credits

- **DRL** is licensed under **GPL-2.0** — Copyright © Kornel Kisielewicz / [ChaosForge](https://github.com/chaosforgeorg/drl).
- **fpcvalkyrie** is licensed under the **MIT License** — [chaosforgeorg/fpcvalkyrie](https://github.com/chaosforgeorg/fpcvalkyrie).
- Port glue, patches, and build scripts in this repository are provided under the terms of the respective upstream projects (GPL-2.0 for DRL patches/port code; MIT where derived from fpcvalkyrie).

### Thanks & Upstream Projects

- **ChaosForge / Kornel Kisielewicz** for open-sourcing DRL and fpcvalkyrie, and for creating Jupiter Hell Classic.
- **Free Pascal** team for the FPC compiler and `arm-embedded` target.
- **VitaSDK** contributors for the PS Vita toolchain and libraries.
- **Rinnegatamante** and contributors for **vitaGL** and **vitaShaRK**.
- **Sam Lantinga & SDL contributors** for **SDL3**, **SDL3_image**, and **SDL3_mixer**.
- **PUC-Rio** for **Lua 5.1.5**.
