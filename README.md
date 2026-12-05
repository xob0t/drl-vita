# jhc-vita

A PS Vita port of [**Jupiter Hell Classic**](https://store.steampowered.com/app/3126530/Jupiter_Hell_Classic/), built on ChaosForge's open-source [DRL](https://github.com/chaosforgeorg/drl) engine and [fpcvalkyrie](https://github.com/chaosforgeorg/fpcvalkyrie). It is cross-compiled with Free Pascal 3.2.4 (`arm-embedded`) and runs on vitaGL, SDL3, SDL3_mixer and Lua 5.1.5.

> [!IMPORTANT]
> **No game assets are included.** Supply `core.wad`, `jhc.wad`, `config.lua` and `font.dat` from your own Steam install of **Jupiter Hell Classic** (supports both the full release `0.14c` and Steam Demo `0.14D`, DRL `0.10.12c`).

## Status

- Runs at a locked **60 FPS** on a real PS Vita and in Vita3K: title screen, menus, Callisto L1 exploration, combat and inventory.
- Cold boot to the title screen takes about 23–33 s. A custom loading screen shows while the game data loads.
- Map tiles are scaled 2× by default. Pinch the front touchscreen with two fingers, or press `L + R + D-Up/D-Down`, to step between 1×, 1.5×, 2× and 3× during play. The choice is saved, and **Settings → Display → Tile size multiplier** offers the same sizes and 4×.
- Fire, lava, plasma and lights get a soft bloom glow (**Settings → Display → Bloom**, on by default).
- The camera keeps a Right Stick pan when you move, nudging only to keep you 2.5 tiles from the screen edges (**Settings → Display → Relative camera**, on by default). `L + R + Cross` re-centers it.
- Text entry uses the Vita on-screen keyboard (IME). Audio and saves work.
- 41 local PS Vita trophies (1 Platinum plus the 40 Steam achievements). On retail firmware they need the NoTrpDrm plugin; without it the game runs without trophies. See [`docs/TROPHIES.md`](docs/TROPHIES.md).

## Install

1. Use a PS Vita or PS TV with HENkaku/VitaShell and install `ur0:data/libshacccg.suprx`, which you can get with ShaRKBR33D.
2. Download `jhcvita.vpk` from [Releases](../../releases) and install it with VitaShell (TITLE_ID `JHCV00001`).
3. Copy `core.wad`, `jhc.wad`, `config.lua` and `font.dat` from your Steam install of Jupiter Hell Classic into `ux0:data/jhc/`.

Saves go to `ux0:data/jhc/user/`. Each launch writes a log to `ux0:data/jhc/jhc.log`, and the previous launch's log moves to `jhc.old.log`. The log covers boot, trophies, engine and Lua messages and per-level performance. Attach both files to [bug reports](../../issues/new/choose). In Vita3K, put the same four files in `ux0/data/jhc/`.

## Controls

| Input | Gameplay | Menus |
| --- | --- | --- |
| **Left Stick** + **Cross** | Move in the stick direction (Cross alone waits a turn) | Navigate / Confirm |
| **Circle** | Use / pick up / take stairs | Cancel |
| **Square** | Fire | Swap item |
| **Triangle** | Reload | Drop item |
| **Right Stick** | Pan the camera | Navigate |
| **D-pad** | Move the targeting cursor | Navigate |
| **Front touch** (two-finger pinch) | Zoom tiles in/out | – |
| **L** | Run / quickslot modifier | Quickslot modifier |
| **R** | Alternate-action modifier (alt fire, alt reload, alt pickup) | Alternate action |
| **Start** / **Select** | Player screen / in-game menu | Close / back |

**Chords:** `L + D-pad` uses quickslots 1–4 (in the inventory it assigns them), `L + Triangle` swaps weapons, `L + Circle` uses the active skill, `L + Square` unloads, and `R + D-Left/Right` cycles targets. `L + R + D-Up/D-Down` zooms the tiles in/out and `L + R + Cross` re-centers the camera; neither takes a turn. In the inventory, `R + Cross` inspects an item and `R + Triangle` unloads and drops it. While you hold `L` or `R` in a game, a bar above the HUD lists these chords; **Settings → Gameplay → Hide hints** turns it off.

## Building from Source

The only thing you need is Docker:

```sh
./build.sh
```

That is the same as running these two commands, which also work in Windows PowerShell:

```sh
docker build -t fpc-vita fpc-toolchain
docker run --rm -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh
```

The first build sets up the FPC 3.2.4 cross-compiler image. It then fetches and patches DRL and fpcvalkyrie, builds Lua 5.1.5 and SDL3_mixer into `.build/`, and generates the LiveArea art from public Steam store images. The result is `vita/out/jhcvita.vpk`. Pushing a `v*` tag makes GitHub Actions build and publish a release.

[`docs/BUILDING.md`](docs/BUILDING.md) covers the build options and [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) explains how the port works.

## Layout

| Path | Contents |
| --- | --- |
| `fpc-toolchain/` | Dockerfile and patch for the FPC 3.2.4 `arm-embedded` cross-compiler |
| `vita/` | Build script, Pascal/C runtime shims, boot screen, profiler, LiveArea and trophy generators, and patches for DRL, fpcvalkyrie and Lua |
| `hello/` | Standalone FPC runtime and file I/O self-test VPK |
| `native/` | Native Linux DRL build for checking engine/data compatibility |

## License & Credits

This repository is licensed under [GPL-2.0](LICENSE), the same license as DRL. Patches to fpcvalkyrie stay available under its MIT license.

Thanks to Kornel Kisielewicz / ChaosForge for DRL, fpcvalkyrie and Jupiter Hell Classic, and to the Free Pascal team, the VitaSDK contributors, Rinnegatamante (vitaGL, vitaShaRK), the SDL contributors and PUC-Rio (Lua).
