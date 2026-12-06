# PS Vita Trophies

drl-vita ships a local PS Vita trophy set, `JHCV00001_00`: 41 trophies, made of 1 Platinum plus the 40 Steam achievements of Jupiter Hell Classic (Steam AppID `3126530`, including the 5 `drl_legacy_*` achievements shared with DRL). `vita/trophies.py` builds the pack and `vita/vitatrophy.c` drives it at runtime.

## Requirements

- **Retail firmware (HENkaku / Ensō):** install the [NoTrpDrm](https://github.com/Rinnegatamante/NoTrpDrm) taiHEN plugin under `*main` in `ur0:tai/config.txt`, then reboot. It turns off the firmware's signature checks for the NP communication ID and `TROPHY.TRP`, so unsigned homebrew trophy packs load. NoNpDrm doesn't do this and is not a substitute.
- **Without NoTrpDrm** the trophy setup fails with `0x8055160c` or `0x80551617`. The game logs one `[trophies] disabled: ... (install NoTrpDrm under *main for retail firmware)` line and runs normally without trophies.
- **Vita3K** accepts unsigned trophy packs, so trophies work there with no plugin.
- **PSN caution:** homebrew trophy sets aren't registered with Sony. Treat them as local only, and don't sync a console that has homebrew trophies to a PlayStation Network account.

## The Trophy Set

| IDs | Steam achievements |
| --- | --- |
| 1–10 | `jhc_marine_training_1..5` (badges), `jhc_marine_level_1..5` (career ranks) |
| 11–20 | `jhc_scout_training_1..5`, `jhc_scout_level_1..5` |
| 21–30 | `jhc_technician_training_1..5`, `jhc_technician_level_1..5` |
| 31–35 | `jhc_career_1..5` (skill ranks) |
| 36–40 | `drl_legacy_1..5` (hidden on Steam, hidden here too) |
| 0 | *Jupiter Hell Classic Platinum*, which the firmware unlocks once 1–40 are unlocked |

- **Grades:** `trophies.py` fits grades to Sony's `large` budget (950–1,050 points) from Steam's global unlock percentages, giving the rarest achievements Gold. With current Steam data that comes to 3 Gold + 13 Silver + 24 Bronze = 1,020 points.
- **`vita/trophies.lock`** fixes which ID each achievement key gets. The PS Vita trophy database stores unlocks by ID, so never renumber an ID that has shipped. Add new achievements at the end.
- **Names, descriptions and icons** are downloaded from public Steam endpoints at build time into `vita/trophies/cache/` and are not committed. `ICON0.PNG` is cut from the cached Steam capsule art (or `vita/livearea/pic0.png`), and the Platinum icon is drawn by the script. Offline builds with no cache use drawn placeholder icons and the lock keys as names.

## How It Works

1. **Build:** `vita/build.sh` runs `python3 trophies.py build`, which writes `vita/trophies/TROPHY.TRP` (an unencrypted v2 pack) and `vita/trophies/trophies.tsv` (the key-to-ID map). It packs them as `sce_sys/trophy/JHCV00001_00/TROPHY.TRP` and `trophies.tsv`. `param.sfo` has no `NP_COMMUNICATION_ID`: the firmware finds the pack from the communication ID passed to `sceNpTrophyCreateContext`.
2. **Startup:** `vita_gl_init` calls `vita_trophies_init()` right after vitaGL starts and before the loading screen is drawn. It reads `app0:trophies.tsv`, loads the NP and NP Trophy modules, creates the trophy context and runs `SceNpTrophySetupDialog`. It then reads which trophies are already unlocked and starts one worker thread that sends unlocks through a 128-slot queue, so a frame never waits on the trophy service.
3. **Unlocks:** on the Vita, fpcvalkyrie's `TStoreInterface.CreateDefault` returns `TVitaStore`, whose `SetAchievement` calls `vita_trophies_unlock(key)`. DRL's existing achievement calls (badges in Lua, ranks in `THOF.HandleAchievements`) reach the Vita trophies with no other changes. Steam-only features stay off because `IsSteam` is still false.
4. **Earlier progress:** after each finished run, `THOF.RankCheck` sends every rank the player already holds again. Ranks earned before trophies were installed, or in an imported PC save, unlock their trophies then. Already-unlocked trophies are skipped without calling the trophy service, so no notification repeats. Badges unlock when they are earned.

Trophies are on by default. Build with `SKIP_TROPHIES=1` to leave them out of the VPK.

## Checking a Build

```sh
python3 vita/trophies.py build                        # fetch Steam data (cached) and build the pack
python3 vita/trophies.py verify vita/trophies/TROPHY.TRP
python3 vita/trophies.py dump vita/trophies/TROPHY.TRP --extract /tmp/trp
```

`verify` checks the TRP header and SHA-1, the XML in `TROPCONF.SFM` and `TROP.SFM`, that IDs are contiguous with exactly one Platinum, the point budget, and that every PNG is RGBA at the right size (`ICON0.PNG` 320×176, `TROP000`–`TROP040` 240×240).

On a console or in Vita3K the game log should show:

```
[trophies] setup started (JHCV00001_00, 40 mapped)
[trophies] ready (JHCV00001_00, <N>/40 already unlocked)
[trophies] unlocked #031 (jhc_career_1)
```

In Vita3K the installed pack appears under `ux0/user/00/trophy/conf/JHCV00001_00/`, and unlock state is stored in `ux0/user/00/trophy/data/JHCV00001_00/TROPUSR.DAT`.
