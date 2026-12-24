# Changelog

All notable changes to **drl-vita** (DRL + Jupiter Hell Classic for PS Vita) are documented here.
Each `## [vX.Y.Z]` section is automatically included in the corresponding GitHub Release notes.

## [v1.2.0] - 2026-12-24

### Added
- **DRL `0.10.13` & Jupiter Hell Classic `0.15` support**: rebased the engine and `fpcvalkyrie` onto upstream `0_10_13` (note: matching `0.10.13` `core.wad` + `jhc.wad` / `drl.wad` are required; users on `0.10.12c` / JHC `0.14c` / Demo `0.14D` WADs should stay on `v1.1.0`).
- **Temporal dithering & smooth visual presentation**: ported upstream's `TDRLVisualMap`, smooth lighting fades, `TDecalStore`, and 8×8 ordered temporal dithering to Vita Cg shaders (float-math Bayer without bitwise ops, zero extra vertex interpolators) integrated with the Vita terrain quad cache.
- **Positional audio (`Spatial` / `Stereo` / `Off`)**: wired `MIX_SetTrack3DPosition` and `MIX_SetTrackStereo` directly in `vitalibs.c` for upstream's new **Settings → Audio → Sound positioning** option.
- **Stick menu navigation**: enabled upstream's **Settings → Input → Stick menu navigation** option on PS Vita.
- **Startup trophy reconciliation**: implemented `TVitaStore.DoReconcileAchievements` so previously earned badges reconcile against local PS Vita trophies on load.

### Changed
- Adopted upstream's `TGLConsoleRenderer.FitScale` font clamping, `AllowWindowed = False` fullscreen lock, `TIORL.CreateTerminalDriver`/`CreateTerminalRenderer` (`vnullio` on Vita), SDL3 built-in PNG loading (`SDL_LoadPNG`), and `vluatools` zero-allocation optimizations (dropping superseded port workarounds).
- Kept SDL3_mixer as the audio backend on Vita even after upstream `0.10.13` changed default `SoundEngine` to FMOD on non-Windows.

### Fixed
- Fixed `TAnsiStringArray` type shadowing under FPC 3.2.4 (`SysUtils.TAnsiStringArray`) in `vutil.pas`.
- Added missing `Result := 0` return to the new `lua_being_animate_transition` Lua callback for Vita 32-bit pointer safety.

## [v1.1.0] - 2026-12-06

### Added
- Reframed the repository as **drl-vita** covering both **DRL `0.10.12c`** and **Jupiter Hell Classic** in a single VPK (keeping `JHCV00001`, JHC LiveArea artwork, `ux0:data/jhc/`, and all 41 local PS Vita trophies for seamless upgrades).
- **DRL `0.10.12c` compatibility** (standalone or alongside Jupiter Hell Classic via the launch-time module selector and **Settings → Default module**).
- Enabled bundled `dr_mp3` (`SDLMIXER_MP3_DRMP3=ON`) in `SDL3_mixer` so `data/drlhq/` MP3 music tracks play natively on PS Vita.

### Fixed
- Fixed `TDRLGFXIO.ReadDefaultFont` loading `font.dat` relative to `app0:` instead of `Paths.DataPath` (`ux0:data/jhc/`), which prevented the multi-module choice screen from opening on PS Vita.
- Clamped `FFontMult` in `RecalculateScaling` to fit the `1280×720` logical viewport (and initialized `RunLauncherLayer`'s `80×25` / `10×19` dimensions beforehand), fixing menu overflow in DRL's `10×19` font when sharing `settings.lua` (`font_multiplier = 2`) with JHC's `8×12` font.

## [v1.0.2] - 2026-12-05

### Fixed
- Fixed a hard crash (`TPlayer.LevelEnter` null parent dereference) on floor transitions into mirrored architectural levels (such as CRI Lab / Io floors using `generator.mirror_horizontally()`).
- Added missing `Result := 0` returns to four DRL Lua callbacks (`lua_level_copy_lflags`, `lua_level_fix_rotation`, `lua_being_set_marker`, and `lua_being_animate_bump`). On PS Vita, uninitialized stack values with bit 31 set were interpreted by Lua 5.1.5 as a coroutine yield (`PCRYIELD`), silently aborting level generation before placing the player.

## [v1.0.1] - 2026-12-05

### Performance
- Sped up the `fpcvalkyrie` Lua coordinate, area, and object bridge on PS Vita (zero-allocation key dispatch, cached metatables and registry refs, direct iterator upvalue pointers, and single-lookup position resolution).
- Nearly doubled the speed of heavy Lua level-tick scripts such as Europa acid/lava flood ticks (`~106 ms` → `~56 ms`), reducing per-turn stutter on flood levels.

## [v1.0.0] - 2026-12-05

### Added
- **Full Steam release support** (`EA version 0.14c` / DRL `0.10.12c`), while remaining compatible with the **Steam Demo** (`EA DEMO 0.14D`) in a single VPK.
- **Local PS Vita trophies** (`JHCV00001_00/TROPHY.TRP`, 40 mapped trophies, requires NoTrpDrm on retail firmware) and tag-derived `APP_VER`.
- **PlayStation button glyphs** (2px-bold Cross, Circle, Square, Triangle, D-pad, triggers, and analog stick icons) and a Vita chord bar.
- **Pinch-to-zoom & `L+R` tile zoom**, relative camera mode, and `2x` default automatic tile size multiplier.
- **Rotating `ux0:data/jhc/jhc.log`** with lightweight always-on performance lines and a GitHub bug report template.

### Performance & UX
- Added a **per-layer static terrain quad cache**, branchless Cg sprite shader, automatic no-outline shader variant, and **quarter-res bloom**, bringing dense levels with Bloom enabled up to 60 FPS on hardware.
- Trimmed the Settings menu to Vita-relevant options with instant Settings exit (avoiding unnecessary texture reloads).

### Fixed
- Fixed the Circle glyph bottom-row pixel typo.

## [v0.1.0] - 2026-12-04

### Added
- Initial public PS Vita port of Jupiter Hell Classic (**Steam Demo** `EA DEMO 0.14D` / DRL `0.10.12`).
- Native ARMv7-A hard-float FPC 3.2.4 + vitaGL + SDL3 + SDL3_mixer + patched Lua 5.1.5 build, LiveArea artwork packaging, custom boot loading screen, and one-command Docker build + GitHub Actions release workflow.
