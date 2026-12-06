# Building drl-vita from Source

Everything builds inside Docker, so the host only needs Docker and Git. You don't need Free Pascal, VitaSDK or Python installed locally. Plan for about 4 GB of disk space for the image, the dependencies and the build output.

To test or play the VPK you also need game data from either the free **DRL `0.10.12c`** release (`core.wad`, `drl.wad`, `config.lua`, `font.dat`, `data/drlhq/`) or **Jupiter Hell Classic** (`EA version 0.14c` / Demo `0.14D`: `core.wad`, `jhc.wad`, `config.lua`, `font.dat`).

---

## Quick Start

```sh
git clone https://github.com/xob0t/drl-vita.git
cd drl-vita
./build.sh
```

`./build.sh` builds the `fpc-vita` Docker image on first use and then runs `vita/build.sh` inside it. If you aren't using a POSIX shell (for example on Windows PowerShell), run the two steps yourself from the repository root:

```sh
docker build -t fpc-vita fpc-toolchain
docker run --rm -v "${PWD}:/w" -w /w/vita fpc-vita sh build.sh
```

The output lands in `vita/out/`: `jhcvita.vpk` (about 4.8 MB, `TITLE_ID=JHCV00001`) and `drl.elf` (about 8.6 MB).

---

## What the Build Does

### 1. Toolchain image (`fpc-toolchain/Dockerfile`)

The image starts from `vitasdk/vitasdk`. It installs a bootstrap `fpc` along with `git`, `curl`, `patch`, `cmake`, `python3` and `python3-pil`. Then it clones Free Pascal `release_3_2_4` into `/build/fpcsrc`, applies `fpc-toolchain/fpc-vita.patch` and cross-builds the compiler and RTL with:

- `OS_TARGET=embedded`, `CPU_TARGET=arm`, `SUBARCH=armv7a`
- `CROSSOPT="-CpARMV7A -CfVFPV3 -CaEABIHF -OoFASTMATH"`
- `BINUTILSPREFIX=arm-vita-eabi-`

The patch adds Thumb/ARM interworking symbol types, 8-byte AAPCS stack alignment and generic `rtl/embedded` OS hooks. The compiler is installed at `/opt/fpc-vita/lib/fpc/3.2.4/ppcrossarm` and the RTL units at `/opt/fpc-vita/lib/fpc/3.2.4/units/arm-embedded/`. The patched FPC package sources stay in `/build/fpcsrc/packages/`.

To rebuild the image after changing `fpc-vita.patch`, run `REBUILD_TOOLCHAIN=1 ./build.sh` or repeat the `docker build` command.

### 2. Dependencies (`vita/build.sh` prepares them in `.build/`)

| Dependency | Source | Rebuilt when |
| --- | --- | --- |
| `.build/drl-jhc` | [chaosforgeorg/drl](https://github.com/chaosforgeorg/drl) tag `0_10_12c` with `vita/drl-vita.patch` applied | `drl-vita.patch` changes |
| `.build/fpcvalkyrie-jhc` | [chaosforgeorg/fpcvalkyrie](https://github.com/chaosforgeorg/fpcvalkyrie) tag `0_10_12` with `vita/fpcvalkyrie-vita.patch` applied | `fpcvalkyrie-vita.patch` changes |
| `.build/lua-vita/liblua5.1.a` | PUC Lua 5.1.5 with `vita/lua51-64bit-chunk.patch`, built by `vita/build-lua51.sh` | the patch or `build-lua51.sh` changes |
| `.build/sdl3mixer-vita/libSDL3_mixer.a` | SDL_mixer `516f7ebd` (WAV, bundled `stb_vorbis`, and `dr_mp3`), built by `vita/build-sdl3mixer.sh` | `build-sdl3mixer.sh` changes |

The build tracks these with SHA-256 stamps, so editing a patch or a build script is enough to trigger a refresh on the next build. Don't keep local edits in `.build/`, because a refresh resets the trees there.

The Lua patch is needed because the game's WADs contain 64-bit precompiled Lua 5.1 chunks, which a stock 32-bit Lua rejects. The patch lets 32-bit Lua load them. VitaSDK ships SDL3, SDL3_image and vitaGL but not SDL3_mixer, which is why the build makes that library itself.

**Using your own trees instead:** if `drl-jhc/`, `fpcvalkyrie-jhc/`, `lua-vita/liblua5.1.a` or `sdl3mixer-vita/libSDL3_mixer.a` exist in the repository root, the build uses them as they are and skips the matching `.build/` entry. This is useful when you're working on the DRL or fpcvalkyrie sources directly. You can then regenerate a patch with `git -C drl-jhc diff > vita/drl-vita.patch`.

### 3. LiveArea art (`vita/livearea.py`)

Unless you set `SKIP_LIVEAREA=1`, the build runs `python3 livearea.py` in the container. The script downloads the public Steam store art for AppID `3126530` into `vita/livearea/store/`, once and without needing a login. From that art it writes 8-bit indexed PNGs into `vita/livearea/`:

- `icon0.png` (128×128): the Home Screen bubble
- `bg0.png` (840×500): the LiveArea background
- `gate.png` (280×158, one transparent palette entry): the start gate
- `pic0.png` (960×544): the launch splash, which `vita/vitaboot.c` also uses as the loading screen background

The script skips regeneration when `vita/livearea/stamp.txt` matches its inputs. Pass `--force` to regenerate anyway. Nothing in `vita/livearea/` is committed. If the download fails, for example because the machine is offline, the build prints a warning and packs the VPK without the art. In that case the boot screen falls back to a generated title card. With `REQUIRE_LIVEAREA=1` the build fails instead.

### 4. Trophy pack (`vita/trophies.py`)

Unless you set `SKIP_TROPHIES=1`, the build runs `python3 trophies.py build`. It downloads the names, descriptions, unlock percentages and icons of the 40 Steam achievements into `vita/trophies/cache/` (once; later builds reuse the cache while its SHA-256 stamp matches) and writes `vita/trophies/TROPHY.TRP` and `vita/trophies/trophies.tsv`. Trophy IDs come from the committed `vita/trophies.lock`. When Steam can't be reached the script reuses the cache, or draws placeholder icons if there is none, so offline builds still get a working trophy pack. Nothing in `vita/trophies/` is committed. See [`TROPHIES.md`](TROPHIES.md) for the runtime side and the `verify` and `dump` commands.

### 5. Compile, link and package

The build compiles DRL, fpcvalkyrie and the needed FCL packages with `ppcrossarm -Cn`, and the C shims (`main.c`, `vitafs.c`, `vitalibs.c`, `vitaboot.c`, `vitatrophy.c`, plus `vitaprof.c` when `PROFILE=1`) with `arm-vita-eabi-gcc`. It links `drl.elf` with `--defsym=__sce_headroom=0x10000`, writes `param.sfo` (`APP_VER`, `VERSION=01.00`) and packs the VPK, including `vita/template.xml`, the LiveArea PNGs and the trophy pack when they exist.

`APP_VER` comes from the latest `vX.Y.Z` release tag, via `vita/app_ver.sh`: the major digit becomes `0M` and the minor and patch digits become `mp`, so `v0.1.0` gives `00.10`, `v0.2.0` gives `00.20` and `v1.2.1` gives `01.21` (`vX.Y` gives `0X.Y0`). Without a matching tag, or when a part is above 9, it is `01.00`. The script runs `git` with `safe.directory` set, so it also works on a bind-mounted workspace owned by another user. A source tree without `.git` (or a clone without tags) gets `01.00`.

---

## Build Options

Set these as environment variables for `./build.sh`, or pass them with `-e` to `docker run`:

| Variable | Default | Effect |
| --- | --- | --- |
| `MODE` | `gfx` | `headless` builds without SDL3 or vitaGL (`-dVITA_HEADLESS`). The ELF is about 3.8 MB and is meant for checking that the engine boots. |
| `USE_SDL3_MIXER` | `1` | `0` leaves out SDL3_mixer, and with it audio. |
| `PROFILE` | `0` | `1` links the microsecond profiler (`vitaprof.c`), which writes per-stage timings and boot marks to `ux0:data/jhc/perf.log`. Release builds contain no `vita_prof` symbols; the lighter `[LEVELPERF]`/`[SLOWFRAME]`/`[SLOW]` lines in `jhc.log` (`vitaperf.c`) are in every build. |
| `APP_VER` | from the latest tag | `param.sfo` app version, `XX.YY`. By default it is derived from the latest `vX.Y.Z` tag (`v0.1.0` → `00.10`), or `01.00` without one. |
| `SKIP_LIVEAREA` | `0` | `1` skips running `livearea.py`. Art that was already generated is still packed. |
| `REQUIRE_LIVEAREA` | `0` | `1` fails the build if LiveArea art can't be generated or packed. The release workflow sets this. |
| `SKIP_TROPHIES` | `0` | `1` builds the VPK without trophies: `trophies.py` doesn't run and no trophy pack is packed. |
| `REQUIRE_TROPHIES` | `0` | `1` fails the build if the trophy pack can't be generated or packed. The release workflow sets this. |
| `EXTRA_DEFS` | empty | Extra flags for `ppcrossarm`. |
| `REBUILD_TOOLCHAIN` | `0` | `./build.sh` only: rebuild the `fpc-vita` image. |

```sh
PROFILE=1 ./build.sh
MODE=headless ./build.sh
docker run --rm -e USE_SDL3_MIXER=0 -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh
```

---

## Releases (GitHub Actions)

`.github/workflows/release.yml` runs whenever a `v*` tag is pushed, and you can also start it manually with **Run workflow**. Each run:

1. builds the `fpc-vita` image, caching its layers in the GitHub Actions cache
2. restores `.build/lua-vita` and `.build/sdl3mixer-vita` from the cache
3. checks out the full history so tags are available, and runs `vita/build.sh` with `REQUIRE_LIVEAREA=1`, `REQUIRE_TROPHIES=1` and `PROFILE=0`, taking `APP_VER` from the latest tag (`v0.2.0` becomes `00.20`)
4. checks that the VPK contains `eboot.bin`, `param.sfo`, `icon0.png`, `pic0.png`, the LiveArea `bg0.png`, `gate.png` and `template.xml`, `sce_sys/trophy/JHCV00001_00/TROPHY.TRP` and `trophies.tsv`, that the trophy pack passes `trophies.py verify`, and that `drl.elf` has no profiler symbols
5. uploads `jhcvita.vpk` and `jhcvita.vpk.sha256` as a workflow artifact and, for tag runs, attaches them to a GitHub Release

```sh
git tag v0.2.0
git push origin v0.2.0
```

---

## Regenerating `vita/vitalibs.c`

`vita/vitalibs.c` is committed. You only need to regenerate it after updating `fpcvalkyrie` `libs/`, VitaSDK's SDL3, SDL3_image or vitaGL, or SDL3_mixer:

```sh
docker run --rm -v "$PWD:/w" -w /w/vita fpc-vita python3 gen_symtab.py \
  --valkyrie-libs /w/.build/fpcvalkyrie-jhc/libs \
  --vitasdk-lib /usr/local/vitasdk/arm-vita-eabi/lib \
  --mixer-lib /w/.build/sdl3mixer-vita/libSDL3_mixer.a \
  --output /w/vita/vitalibs.c
```

Expected coverage: SDL3 `274/274`, SDL3_image `15/15`, SDL3_mixer `84/84`, and vitaGL `168/346` direct plus shims and no-op stubs. The generated `vita_gl_init` / `vita_gl_swap` call into the hand-written `vita/vitaboot.c`, so regenerating doesn't touch the boot screen.

---

## Optional: `hello/` Self-Test VPK

`hello/` builds a standalone VPK (`TITLE_ID=FPCV00001`) that runs 38 tests covering the FPC runtime, the hard-float ABI, exceptions, strings, timers and Vita file I/O:

```sh
docker run --rm -v "$PWD/hello:/src" fpc-vita sh build.sh
```

---

## Optional: Native Linux Build (`native/`)

A native x86_64 build is a quick way to check engine/data compatibility and to look at Lua errors under GDB. A Lua error that crosses a Pascal C-callback frame can hang on the Vita; see [ARCHITECTURE.md](ARCHITECTURE.md#2-64-bit-precompiled-lua-51-bytecode-on-32-bit-arm). Run a Vita build first so that `.build/drl-jhc` and `.build/fpcvalkyrie-jhc` exist:

```sh
docker build -t drl-native native/
docker run --rm -v "$PWD:/w" -w /w/.build/drl-jhc drl-native sh /w/native/build.sh
```

Then put `core.wad`, `jhc.wad`, `config.lua`, `font.dat` and the built `.build/drl-jhc/bin/drl` in a run directory such as `jhc-run/`:

```sh
docker run --rm -v "$PWD/jhc-run:/r" -v "$PWD/native:/s" -w /r drl-native \
  sh /s/run.sh 30 --graphics --no-sound
```

Other tools:

- `python3 native/vdfls.py path/to/jhc.wad` lists the contents of a VDF/WAD archive.
- `gdb -x /s/err.gdb ./drl` breaks on `luaD_throw` and prints the Lua error.
- To symbolicate a Vita crash address, run:
  ```sh
  docker run --rm -v "$PWD:/w" fpc-vita arm-vita-eabi-addr2line -f -e /w/vita/out/drl.elf 0x81XXXXXX
  ```
