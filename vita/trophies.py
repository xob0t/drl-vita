#!/usr/bin/env python3
"""PS Vita trophy pack (TROPHY.TRP v2) builder for Jupiter Hell Classic (jhc-vita).

    python3 trophies.py fetch [--force]
    python3 trophies.py build [--out DIR] [--offline] [--force]
    python3 trophies.py verify [TROPHY.TRP]
    python3 trophies.py dump TROPHY.TRP [--extract DIR]

Achievement names, descriptions, hidden flags, global unlock percentages and icons come from public,
keyless Steam endpoints for Jupiter Hell Classic (app 3126530). They are fetched at build time into
vita/trophies/cache/ and never committed. Stable integer IDs (1..40) live in the committed trophies.lock,
so shipped PS Vita trophy databases never shift. Offline with no cache, the build falls back to generated
placeholder icons and the trophies.lock keys instead of failing.

Outputs (vita/trophies/, gitignored):
    TROPHY.TRP    unencrypted v2 pack -> sce_sys/trophy/JHCV00001_00/TROPHY.TRP in the VPK
    trophies.tsv  runtime key map read by vitatrophy.c ("np_comm_id\\tJHCV00001_00", then "<id>\\t<key>")
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import json
import math
import os
import re
import struct
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Callable, Optional, Sequence

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover
    sys.exit("trophies.py needs Pillow (python3-pil in the fpc-vita image, or pip install pillow)")

VITA_DIR = Path(__file__).resolve().parent

NP_COMM_ID = "JHCV00001_00"
STEAM_APP_ID = "3126530"
POLICY = "large"
VERSION = "01.00"
PARENTAL_LEVEL = 0
TITLE = "Jupiter Hell Classic"
DETAIL = "Trophies for Jupiter Hell Classic."
PLATINUM_NAME = "Jupiter Hell Classic Platinum"
PLATINUM_DETAIL = "Unlock every trophy in Jupiter Hell Classic."
DEFAULT_LOCK_FILE = VITA_DIR / "trophies.lock"
DEFAULT_OUT_DIR = VITA_DIR / "trophies"
LIVEAREA_DIR = VITA_DIR / "livearea"

TRP_MAGIC = 0xDCA24D00
TRP_VERSION = 2
TRP_HEADER_SIZE = 64
TRP_ENTRY_SIZE = 64
TRP_ALIGN = 16
TRP_HEADER_FMT = ">IIQIII20s16s"
TRP_ENTRY_FMT = ">32sQQI12s"

UNSIGNED_SIGNATURE = "<!--Sce-Np-Trophy-Signature: " + ("x" * 320) + "-->\n"

MAX_TROPHIES = 128
MAX_NAME_BYTES = 127
MAX_DETAIL_BYTES = 1023
ICON0_SIZE = (320, 176)
TROPHY_ICON_SIZE = (240, 240)

NP_COMM_ID_RE = re.compile(r"^[A-Z0-9]{9}_\d\d$")
RETAIL_PREFIXES = ("NPWR",)
GRADE_POINTS = {"P": 0, "B": 15, "S": 30, "G": 90}
POLICY_POINTS = {"large": (950, 1050), "small": (285, 315), "freemium": (15, 315)}
IDEAL_GRADE_RATIOS = (15, 30, 55)

CACHE_SCHEMA_VERSION = 1
USER_AGENT = "Mozilla/5.0 (compatible; vita-homebrew-trophies/1.0)"
COMMUNITY_STATS_URL = "https://steamcommunity.com/stats/{appid}/achievements/?l=english"
GLOBAL_PCT_URL = "https://api.steampowered.com/ISteamUserStats/GetGlobalAchievementPercentagesForApp/v2/?gameid={appid}"
ICON_CDN_BASES = (
    "https://shared.fastly.steamstatic.com/community_assets/images/apps/{appid}/{filename}",
    "https://shared.akamai.steamstatic.com/community_assets/images/apps/{appid}/{filename}",
    "https://cdn.akamai.steamstatic.com/steamcommunity/public/images/apps/{appid}/{filename}",
)

_SSR_SCRIPT_RE = re.compile(
    r'<script\b[^>]*\bid=["\']valve-ssr-data["\'][^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)

# Grade palettes: (bg_top, bg_bottom, frame_outer, frame_inner, fill_circle, text_color)
_GRADE_PALETTES = {
    "P": ((14, 20, 34), (20, 30, 50), (168, 212, 240), (92, 138, 178), (22, 38, 62), (242, 236, 220)),
    "G": ((28, 22, 14), (42, 32, 16), (232, 184, 72), (164, 122, 42), (56, 42, 18), (246, 238, 214)),
    "S": ((20, 22, 28), (32, 36, 44), (196, 204, 214), (124, 134, 148), (40, 44, 54), (240, 242, 246)),
    "B": ((22, 16, 18), (38, 22, 18), (212, 140, 88), (144, 88, 52), (54, 30, 20), (242, 232, 214)),
}

_FONT_CANDIDATES = ("DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "segoeuib.ttf", "arialbd.ttf")


class TrophyError(ValueError):
    pass


class SteamFetchError(RuntimeError):
    pass


@dataclass(frozen=True)
class SteamAchievement:
    api_name: str
    name: str
    description: str
    hidden: bool
    percent: Optional[float]
    icon_url: str
    icon_file: Optional[str] = None
    icon_sha256: Optional[str] = None


@dataclass(frozen=True)
class SteamCache:
    cache_dir: Path
    achievements: tuple
    cache_sha256: str
    complete: bool = True

    def icon_path(self, achievement: SteamAchievement) -> Optional[Path]:
        if not achievement.icon_file:
            return None
        path = self.cache_dir / achievement.icon_file
        return path if path.is_file() else None


@dataclass(frozen=True)
class GradeFit:
    grades: tuple
    points: int
    feasible: bool
    counts: tuple


@dataclass(frozen=True)
class TrophyItem:
    id: int
    key: Optional[str]
    grade: str
    hidden: bool
    name: str
    detail: str
    icon_path: Optional[Path] = None


@dataclass(frozen=True)
class TrophySet:
    np_comm_id: str
    policy: str
    version: str
    parental_level: int
    title: str
    detail: str
    platinum: TrophyItem
    items: tuple

    @property
    def all_trophies(self) -> tuple:
        return (self.platinum, *self.items)

    @property
    def points(self) -> int:
        return sum(GRADE_POINTS[t.grade] for t in self.all_trophies)


@dataclass(frozen=True)
class TrpEntry:
    name: str
    offset: int
    size: int
    flag: int
    data: bytes


@dataclass(frozen=True)
class TrpArchive:
    version: int
    file_size: int
    dev_flag: int
    sha1: bytes
    sha1_ok: bool
    entries: tuple

    def get(self, name: str) -> Optional[TrpEntry]:
        return next((e for e in self.entries if e.name == name), None)


HttpFetcher = Callable[[str, dict], bytes]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_bytes(data)
    os.replace(part, path)


def _write_if_changed(path: Path, data: bytes) -> None:
    if path.is_file() and path.read_bytes() == data:
        return
    _write_atomic(path, data)


def _truncate_utf8(text: str, max_bytes: int) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    budget = max(0, max_bytes - 3)
    return raw[:budget].decode("utf-8", errors="ignore").rstrip() + "..."


def _sanitize_text(text: str, *, max_bytes: int, single_line: bool, fallback: str) -> str:
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = "".join(" " if (ord(ch) < 0x20 and ch != "\n") else ch for ch in cleaned)
    if single_line:
        cleaned = " ".join(cleaned.splitlines())
    cleaned = cleaned.strip() or fallback
    return _truncate_utf8(cleaned, max_bytes)


def validate_np_comm_id(comm_id: str) -> str:
    if not isinstance(comm_id, str) or not NP_COMM_ID_RE.fullmatch(comm_id):
        raise TrophyError(f"np_comm_id {comm_id!r} must match ^[A-Z0-9]{{9}}_\\d\\d$")
    if comm_id.startswith(RETAIL_PREFIXES):
        raise TrophyError(f"refusing retail np_comm_id {comm_id!r}")
    return comm_id


# ---------------------------------------------------------------- ID lock (trophies.lock)


def read_lock(path: Path = DEFAULT_LOCK_FILE) -> list:
    """Read the committed TSV ID lock (`<id>\\t<steam_id>`); IDs must be contiguous 1..N."""
    if not path.is_file():
        raise TrophyError(f"trophy lock file not found: {path}")
    entries = []
    seen_ids, seen_keys = set(), set()
    for lineno, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = raw_line.split("\t")
        if len(parts) != 2 or not re.fullmatch(r"\d+", parts[0]) or not parts[1].strip():
            raise TrophyError(f"{path}:{lineno}: invalid lock line {raw_line!r}")
        tid, key = int(parts[0]), parts[1]
        if not (1 <= tid < MAX_TROPHIES):
            raise TrophyError(f"{path}:{lineno}: trophy id {tid} out of range 1..{MAX_TROPHIES - 1}")
        if tid in seen_ids or key in seen_keys:
            raise TrophyError(f"{path}:{lineno}: duplicate id or key ({tid}, {key!r})")
        seen_ids.add(tid)
        seen_keys.add(key)
        entries.append((tid, key))
    entries.sort()
    if not entries:
        raise TrophyError(f"{path}: lock file is empty")
    if [tid for tid, _ in entries] != list(range(1, len(entries) + 1)):
        raise TrophyError(f"{path}: locked IDs must be contiguous 1..{len(entries)}")
    return entries


# ---------------------------------------------------------------- Steam fetcher + cache


def default_http_get(url: str, headers: dict) -> bytes:
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **headers})
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as error:
        raise SteamFetchError(f"GET {url} failed: {error}") from None


def _parse_percent(value) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        pct = float(value)
    except (TypeError, ValueError):
        return None
    return pct if math.isfinite(pct) and 0.0 <= pct <= 100.0 else None


def _icon_url_from_field(value: str) -> str:
    value = value.strip()
    if not value or value.startswith(("http://", "https://")):
        return value
    return ICON_CDN_BASES[0].format(appid=STEAM_APP_ID, filename=value)


def _fallback_icon_urls(icon_url: str) -> list:
    if not icon_url:
        return []
    urls = [icon_url]
    filename = icon_url.rsplit("/", 1)[-1]
    for template in ICON_CDN_BASES:
        candidate = template.format(appid=STEAM_APP_ID, filename=filename)
        if candidate not in urls:
            urls.append(candidate)
    return urls


def parse_community_ssr(html_text: str) -> list:
    """Parse the Steam Community stats page's server-rendered `valve-ssr-data` JSON."""
    match = _SSR_SCRIPT_RE.search(html_text)
    if not match:
        raise SteamFetchError("Steam Community stats page has no valve-ssr-data block")
    try:
        ssr = json.loads(match.group(1))
        query_data = ssr["renderContext"]["queryData"]
        if isinstance(query_data, str):
            query_data = json.loads(query_data)
        queries = query_data["queries"]
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise SteamFetchError(f"Unexpected valve-ssr-data layout: {error}") from None

    schema_data = None
    pct_by_internal = {}
    for entry in queries:
        qkey = entry.get("queryKey") if isinstance(entry, dict) else None
        if not isinstance(qkey, list) or not qkey or qkey[0] != "achievements":
            continue
        data = (entry.get("state") or {}).get("data")
        if not isinstance(data, dict):
            continue
        if qkey[-1] == "schema_v2":
            schema_data = data
        elif qkey[-1] == "globalpercentages":
            for k, v in (data.get("percentages") or {}).items():
                pct = _parse_percent(v)
                if pct is not None:
                    pct_by_internal[str(k)] = pct
    if schema_data is None:
        raise SteamFetchError("valve-ssr-data has no achievements schema")

    achievements = []
    for group in schema_data.get("groups") or []:
        if not isinstance(group, dict) or group.get("archived") or group.get("developeronly"):
            continue
        if group.get("ispublic") is False:
            continue
        for item in group.get("achievements") or []:
            if not isinstance(item, dict) or item.get("archived"):
                continue
            api_name = str(item.get("api_name") or "").strip()
            if not api_name:
                continue
            internal_key = item.get("internal_key")
            achievements.append(
                SteamAchievement(
                    api_name=api_name,
                    name=str(item.get("name") or api_name).strip(),
                    description=str(item.get("description") or "").strip(),
                    hidden=bool(item.get("hidden", False)),
                    percent=pct_by_internal.get(str(internal_key)) if internal_key is not None else None,
                    icon_url=_icon_url_from_field(str(item.get("icon_achieved") or "")),
                )
            )
    if not achievements:
        raise SteamFetchError(f"No achievements found for Steam app {STEAM_APP_ID}")
    return achievements


def parse_global_percentages(raw_bytes: bytes) -> dict:
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise SteamFetchError(f"Invalid global percentages JSON: {error}") from None
    items = ((payload or {}).get("achievementpercentages") or {}).get("achievements")
    out = {}
    for entry in items if isinstance(items, list) else []:
        if isinstance(entry, dict) and "name" in entry:
            pct = _parse_percent(entry.get("percent"))
            if pct is not None:
                out[str(entry["name"])] = pct
    return out


def _safe_icon_filename(achievement: SteamAchievement, index: int) -> str:
    tail = achievement.icon_url.rsplit("/", 1)[-1].split("?", 1)[0]
    ext = Path(tail).suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", achievement.api_name).strip("._") or f"ach_{index:03d}"
    return f"{index:03d}_{stem[:40]}_{_sha256(achievement.icon_url.encode('utf-8'))[:10]}{ext}"


def _compute_cache_sha256(sources: dict, achievements: list, *, complete: bool) -> str:
    payload = {
        "schema_version": CACHE_SCHEMA_VERSION,
        "steam_app_id": STEAM_APP_ID,
        "complete": complete,
        "sources": sources,
        "achievements": achievements,
    }
    return _sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8"))


def load_cache(cache_dir: Path, *, allow_partial: bool = False) -> Optional[SteamCache]:
    """Load cache/manifest.json if its SHA-256 matches stamp.txt and every icon is intact."""
    manifest_path = cache_dir / "manifest.json"
    stamp_path = cache_dir / "stamp.txt"
    if not manifest_path.is_file() or not stamp_path.is_file():
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        stamp_text = stamp_path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("schema_version") != CACHE_SCHEMA_VERSION:
        return None
    if str(data.get("steam_app_id")) != STEAM_APP_ID:
        return None
    raw = data.get("achievements")
    sources = data.get("sources") or {}
    recorded_sha = data.get("cache_sha256")
    recorded_complete = data.get("complete", True)
    if not isinstance(raw, list) or not raw or not isinstance(recorded_sha, str):
        return None
    expected = _compute_cache_sha256(sources, raw, complete=bool(recorded_complete))
    if expected != recorded_sha or stamp_text != recorded_sha:
        return None

    achievements = []
    missing_icons = 0
    for entry in raw:
        icon_file = entry.get("icon_file")
        icon_sha = entry.get("icon_sha256")
        if icon_file:
            icon_path = cache_dir / icon_file
            if not icon_path.is_file() or (icon_sha and _sha256(icon_path.read_bytes()) != icon_sha):
                return None
        elif entry.get("icon_url"):
            missing_icons += 1
        achievements.append(
            SteamAchievement(
                api_name=str(entry.get("api_name") or ""),
                name=str(entry.get("name") or ""),
                description=str(entry.get("description") or ""),
                hidden=bool(entry.get("hidden", False)),
                percent=_parse_percent(entry.get("percent")),
                icon_url=str(entry.get("icon_url") or ""),
                icon_file=icon_file,
                icon_sha256=icon_sha,
            )
        )
    complete = bool(recorded_complete) and missing_icons == 0
    if not complete and not allow_partial:
        return None
    return SteamCache(cache_dir=cache_dir, achievements=tuple(achievements), cache_sha256=recorded_sha, complete=complete)


def fetch_steam(
    cache_dir: Path,
    *,
    force: bool = False,
    http_get: Optional[HttpFetcher] = None,
    log: Callable[[str], None] = print,
) -> SteamCache:
    """Fetch Steam achievement metadata, global percentages and icons into cache_dir (reused when intact)."""
    if not force:
        cached = load_cache(cache_dir)
        if cached is not None:
            return cached
    getter = http_get or default_http_get
    sources = {}
    raw_files = []

    comm_url = COMMUNITY_STATS_URL.format(appid=STEAM_APP_ID)
    raw_comm = getter(comm_url, {"Cookie": "Steam_Language=english"})
    raw_files.append(("community_english.html", raw_comm))
    sources["raw/community_english.html"] = {"url": comm_url, "sha256": _sha256(raw_comm)}
    items = parse_community_ssr(raw_comm.decode("utf-8", errors="replace"))

    pct_by_api = {}
    try:
        pct_url = GLOBAL_PCT_URL.format(appid=STEAM_APP_ID)
        raw_pct = getter(pct_url, {})
        raw_files.append(("global_percentages.json", raw_pct))
        sources["raw/global_percentages.json"] = {"url": pct_url, "sha256": _sha256(raw_pct)}
        pct_by_api = parse_global_percentages(raw_pct)
    except SteamFetchError as error:
        log(f"Trophies: note: global percentages unavailable ({error}); using page values")

    for fname, blob in raw_files:
        _write_atomic(cache_dir / "raw" / fname, blob)

    final_items = []
    missing_icons = 0
    for idx, item in enumerate(items, start=1):
        pct = pct_by_api.get(item.api_name, item.percent)
        icon_file = icon_sha = None
        if item.icon_url:
            fname = _safe_icon_filename(item, idx)
            dest = cache_dir / "icons" / fname
            blob = dest.read_bytes() if (not force and dest.is_file()) else None
            if blob is None:
                for candidate in _fallback_icon_urls(item.icon_url):
                    try:
                        blob = getter(candidate, {})
                        break
                    except SteamFetchError:
                        continue
                if blob:
                    _write_atomic(dest, blob)
            if blob:
                icon_file, icon_sha = f"icons/{fname}", _sha256(blob)
            else:
                missing_icons += 1
                log(f"Trophies: warning: could not download icon for {item.api_name}; using placeholder")
        final_items.append(
            SteamAchievement(item.api_name, item.name, item.description, item.hidden, pct, item.icon_url, icon_file, icon_sha)
        )

    serialized = [
        {
            "api_name": a.api_name,
            "name": a.name,
            "description": a.description,
            "hidden": a.hidden,
            "percent": a.percent,
            "icon_url": a.icon_url,
            "icon_file": a.icon_file,
            "icon_sha256": a.icon_sha256,
        }
        for a in final_items
    ]
    complete = missing_icons == 0
    cache_sha = _compute_cache_sha256(sources, serialized, complete=complete)
    manifest = {
        "schema_version": CACHE_SCHEMA_VERSION,
        "steam_app_id": STEAM_APP_ID,
        "complete": complete,
        "sources": sources,
        "achievements": serialized,
        "cache_sha256": cache_sha,
    }
    _write_atomic(cache_dir / "manifest.json", (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    _write_atomic(cache_dir / "stamp.txt", (cache_sha + "\n").encode("utf-8"))
    return SteamCache(cache_dir=cache_dir, achievements=tuple(final_items), cache_sha256=cache_sha, complete=complete)


# ---------------------------------------------------------------- Deterministic rarity-based grade fitting


def fit_grades(items: Sequence, policy: str = POLICY) -> GradeFit:
    """Assign deterministic grades ('G', 'S', 'B') from Steam global unlock percentages (rarest = Gold).

    Picks the Gold/Silver/Bronze counts whose total (plus Platinum = 0) falls inside the policy budget and
    is closest to a 15/30/55 % split, then hands the grades out by ascending unlock percentage.
    """
    if policy not in POLICY_POINTS:
        raise TrophyError(f"Unknown trophy policy {policy!r}")
    n = len(items)
    if n == 0:
        raise TrophyError("Cannot fit grades for an empty achievement list")
    low, high = POLICY_POINTS[policy]
    min_g = 1 if policy == "large" else 0
    target_pts = (low + high) // 2 if policy != "freemium" else min(300, max(15, 30 * n))
    rg_i, rs_i, rb_i = IDEAL_GRADE_RATIOS

    best_feasible = best_infeasible = None
    for g in range(min(min_g, n), n + 1):
        for s in range(n - g + 1):
            b = n - g - s
            pts = 90 * g + 30 * s + 15 * b
            if low <= pts <= high and g >= min_g:
                ratio_err = (100 * g - rg_i * n) ** 2 + (100 * s - rs_i * n) ** 2 + (100 * b - rb_i * n) ** 2
                score = (ratio_err, abs(pts - target_pts), -g, -s)
                if best_feasible is None or score < best_feasible[0]:
                    best_feasible = (score, g, s, b, pts)
            else:
                dist = (low - pts) if pts < low else max(0, pts - high)
                score = (dist + (10_000 if g < min_g else 0), -g, -s)
                if best_infeasible is None or score < best_infeasible[0]:
                    best_infeasible = (score, g, s, b, pts)

    best = best_feasible or best_infeasible
    _, g_cnt, s_cnt, b_cnt, total_pts = best
    ranked = sorted(
        range(n),
        key=lambda i: (items[i][1] if items[i][1] is not None and math.isfinite(items[i][1]) else 100.0, items[i][0], i),
    )
    assigned = {}
    for rank, idx in enumerate(ranked):
        assigned[idx] = "G" if rank < g_cnt else ("S" if rank < g_cnt + s_cnt else "B")
    return GradeFit(tuple(assigned[i] for i in range(n)), total_pts, best_feasible is not None, (g_cnt, s_cnt, b_cnt))


# ---------------------------------------------------------------- Icons + placeholders


def _load_font(size: int):
    search_dirs = [
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/truetype/liberation"),
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
    ]
    for name in _FONT_CANDIDATES:
        for folder in search_dirs:
            candidate = folder / name
            if candidate.is_file():
                try:
                    return ImageFont.truetype(str(candidate), size=size)
                except OSError:
                    continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _vertical_gradient(size, top, bottom) -> Image.Image:
    width, height = size
    img = Image.new("RGBA", size)
    draw = ImageDraw.Draw(img)
    denom = max(height - 1, 1)
    for y in range(height):
        t = y / denom
        rgb = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        draw.line([(0, y), (width - 1, y)], fill=(*rgb, 255))
    return img


def _fit_text(draw, text: str, max_width: int, start_size: int, min_size: int = 12):
    for size in range(start_size, min_size - 1, -2):
        font = _load_font(size)
        bbox = draw.textbbox((0, 0), text, font=font)
        if bbox[2] - bbox[0] <= max_width:
            return font
    return _load_font(min_size)


def _draw_centered_text(draw, center, text: str, fill, font) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    x = center[0] - (bbox[2] - bbox[0]) // 2 - bbox[0]
    y = center[1] - (bbox[3] - bbox[1]) // 2 - bbox[1]
    draw.text((x, y), text, fill=fill, font=font)


def _star_points(cx: float, cy: float, outer_r: float, inner_r: float, points: int = 5) -> list:
    coords = []
    for i in range(points * 2):
        angle = -math.pi / 2 + i * math.pi / points
        r = outer_r if i % 2 == 0 else inner_r
        coords.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return coords


def _short_monogram(label: str, trophy_id: int) -> str:
    tokens = re.findall(r"[A-Za-z0-9]+", label.upper())
    if not tokens:
        return f"#{trophy_id}"
    if len(tokens) == 1:
        return tokens[0][:3]
    return "".join(tok[0] for tok in tokens[:3])


def _short_plate(label: str, grade: str, trophy_id: int) -> str:
    if grade == "P":
        return "PLATINUM"
    clean = " ".join(label.split()).upper()
    if not clean:
        return f"TROPHY {trophy_id:02d}"
    return clean if len(clean) <= 18 else clean[:17].rstrip() + "."


def draw_trophy_placeholder(grade: str, label: str, trophy_id: int) -> Image.Image:
    """240x240 generated emblem: Platinum star (TROP000) or grade-coloured monogram (offline fallback)."""
    bg_top, bg_bot, outer, inner, fill_circle, text_rgb = _GRADE_PALETTES.get(grade, _GRADE_PALETTES["B"])
    w, h = TROPHY_ICON_SIZE
    img = _vertical_gradient(TROPHY_ICON_SIZE, bg_top, bg_bot)
    draw = ImageDraw.Draw(img)
    draw.rectangle([6, 6, w - 7, h - 7], outline=(*outer, 255), width=4)
    draw.rectangle([14, 14, w - 15, h - 15], outline=(*inner, 255), width=2)
    for cx, cy in ((22, 22), (w - 26, 22), (22, h - 26), (w - 26, h - 26)):
        draw.rectangle([cx, cy, cx + 6, cy + 6], fill=(*outer, 255))
    cx, cy, radius = w // 2, 104, 62
    draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=(*fill_circle, 255), outline=(*outer, 255), width=5)
    r_in = radius - 9
    draw.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in], outline=(*inner, 255), width=2)
    if grade == "P":
        draw.polygon(_star_points(cx, cy + 2, 36, 15), fill=(*text_rgb, 255))
    else:
        mono = _short_monogram(label, trophy_id)
        _draw_centered_text(draw, (cx, cy), mono, (*text_rgb, 255), _fit_text(draw, mono, 76, 40, 18))
    plate = _short_plate(label, grade, trophy_id)
    draw.rectangle([24, 184, w - 25, 214], fill=(*bg_top, 255), outline=(*inner, 255), width=2)
    _draw_centered_text(draw, (cx, 199), plate, (*outer, 255), _fit_text(draw, plate, w - 64, 18, 11))
    return img


def draw_icon0_placeholder(title: str = TITLE) -> Image.Image:
    """320x176 generated crimson/charcoal banner used when no LiveArea art is available."""
    w, h = ICON0_SIZE
    img = _vertical_gradient(ICON0_SIZE, (24, 22, 26), (52, 14, 18))
    draw = ImageDraw.Draw(img)
    crimson = (196, 36, 40, 255)
    ember = (232, 120, 64, 255)
    cream = (242, 236, 218, 255)
    draw.rectangle([0, 112, w - 1, 128], fill=(120, 20, 24, 255))
    draw.rectangle([4, 4, w - 5, h - 5], outline=crimson, width=3)
    draw.rectangle([10, 10, w - 11, h - 11], outline=(90, 84, 90, 255), width=1)
    display = " ".join(title.split()).upper()
    _draw_centered_text(draw, (w // 2, 56), display, cream, _fit_text(draw, display, w - 40, 34, 14))
    _draw_centered_text(draw, (w // 2, 94), "TROPHIES", ember, _load_font(16))
    return img


def encode_png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.convert("RGBA").save(buf, format="PNG")
    return buf.getvalue()


def cover_resize(image: Image.Image, target_size) -> Image.Image:
    """Scale and center-crop `image` to fill `target_size` without distortion (Lanczos)."""
    tw, th = target_size
    rgba = image.convert("RGBA")
    if rgba.size == tuple(target_size):
        return rgba
    scale = max(tw / rgba.width, th / rgba.height)
    nw, nh = max(tw, round(rgba.width * scale)), max(th, round(rgba.height * scale))
    resized = rgba.resize((nw, nh), Image.LANCZOS)
    left, top = (nw - tw) // 2, (nh - th) // 2
    return resized.crop((left, top, left + tw, top + th))


def convert_icon_bytes(raw_bytes: bytes, size=TROPHY_ICON_SIZE) -> bytes:
    with Image.open(io.BytesIO(raw_bytes)) as img:
        rgba = img.convert("RGBA")
        if rgba.size != tuple(size):
            rgba = rgba.resize(size, Image.LANCZOS)
        return encode_png(rgba)


def resolve_icon0_bytes(livearea_dir: Path = LIVEAREA_DIR) -> bytes:
    """ICON0.PNG (320x176 RGBA) from the cached Steam capsule or LiveArea pic0.png, else a generated banner."""
    for path in (livearea_dir / "store" / "capsule.jpg", livearea_dir / "pic0.png"):
        if not path.is_file():
            continue
        try:
            with Image.open(path) as img:
                if img.width >= 16 and img.height >= 16:
                    return encode_png(cover_resize(img, ICON0_SIZE))
        except OSError:
            continue
    return encode_png(draw_icon0_placeholder(TITLE))


# ---------------------------------------------------------------- Resolution + SFM XML + TRP v2


def resolve_trophy_set(lock_entries: Sequence, steam_cache: Optional[SteamCache] = None) -> TrophySet:
    validate_np_comm_id(NP_COMM_ID)
    by_api = {a.api_name: a for a in steam_cache.achievements if a.api_name} if steam_cache else {}
    grade_fit = fit_grades([(key, by_api[key].percent if key in by_api else None) for _tid, key in lock_entries])

    items = []
    for (tid, key), grade in zip(lock_entries, grade_fit.grades):
        ach = by_api.get(key)
        if ach is not None:
            name = _sanitize_text(ach.name, max_bytes=MAX_NAME_BYTES, single_line=True, fallback=key)
            fallback = "Hidden achievement." if ach.hidden else f"Unlock {name}."
            detail = _sanitize_text(ach.description, max_bytes=MAX_DETAIL_BYTES, single_line=False, fallback=fallback)
            items.append(TrophyItem(tid, key, grade, ach.hidden, name, detail, steam_cache.icon_path(ach)))
        else:
            name = _sanitize_text(key, max_bytes=MAX_NAME_BYTES, single_line=True, fallback=f"Trophy {tid}")
            items.append(TrophyItem(tid, key, grade, False, name, f"Unlock {name}."))

    platinum = TrophyItem(0, None, "P", False, PLATINUM_NAME, PLATINUM_DETAIL)
    return TrophySet(NP_COMM_ID, POLICY, VERSION, PARENTAL_LEVEL, TITLE, DETAIL, platinum, tuple(items))


def escape_xml(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return text.replace("\n", "&#x0a;")


def _header_lines(trophy_set: TrophySet) -> list:
    return [
        f'<trophyconf version="1.1" platform="psp2" policy="{trophy_set.policy}">',
        f" <npcommid>{trophy_set.np_comm_id}</npcommid>",
        f" <trophyset-version>{trophy_set.version}</trophyset-version>",
        f' <parental-level license-area="default">{trophy_set.parental_level}</parental-level>',
    ]


def _trophy_attrs(item: TrophyItem) -> str:
    hidden = "yes" if item.hidden else "no"
    pid = "-1" if item.grade == "P" else "000"
    return f'id="{item.id:03d}" hidden="{hidden}" ttype="{item.grade}" pid="{pid}"'


def tropconf_xml(trophy_set: TrophySet) -> str:
    lines = _header_lines(trophy_set)
    lines += [f" <trophy {_trophy_attrs(item)}/>" for item in trophy_set.all_trophies]
    lines.append("</trophyconf>\n")
    return UNSIGNED_SIGNATURE + "\n".join(lines)


def trop_xml(trophy_set: TrophySet) -> str:
    lines = _header_lines(trophy_set)
    lines.append(f" <title-name>{escape_xml(trophy_set.title)}</title-name>")
    lines.append(f" <title-detail>{escape_xml(trophy_set.detail)}</title-detail>")
    for item in trophy_set.all_trophies:
        lines.append(f" <trophy {_trophy_attrs(item)}>")
        lines.append(f"  <name>{escape_xml(item.name)}</name>")
        lines.append(f"  <detail>{escape_xml(item.detail)}</detail>")
        lines.append(" </trophy>")
    lines.append("</trophyconf>\n")
    return UNSIGNED_SIGNATURE + "\n".join(lines)


def pack_trp(entries: Sequence, *, dev_flag: int = 0) -> bytes:
    """Pack (name, bytes) entries into an unencrypted PS Vita v2 TROPHY.TRP (SHA-1 header, 16-byte aligned)."""
    count = len(entries)
    offset = TRP_HEADER_SIZE + count * TRP_ENTRY_SIZE
    table, payload = bytearray(), bytearray()
    for name, data in entries:
        raw_name = name.encode("ascii")
        if len(raw_name) >= 32:
            raise TrophyError(f"TRP entry name {name!r} exceeds 31 ASCII bytes")
        table += struct.pack(TRP_ENTRY_FMT, raw_name.ljust(32, b"\0"), offset, len(data), 0, bytes(12))
        pad = (-len(data)) % TRP_ALIGN
        payload += data + bytes(pad)
        offset += len(data) + pad
    zero_header = struct.pack(TRP_HEADER_FMT, TRP_MAGIC, TRP_VERSION, offset, count, TRP_ENTRY_SIZE, dev_flag, bytes(20), bytes(16))
    sha1 = hashlib.sha1(zero_header + table + payload).digest()
    header = struct.pack(TRP_HEADER_FMT, TRP_MAGIC, TRP_VERSION, offset, count, TRP_ENTRY_SIZE, dev_flag, sha1, bytes(16))
    return bytes(header + table + payload)


def unpack_trp(data: bytes) -> TrpArchive:
    if len(data) < TRP_HEADER_SIZE:
        raise TrophyError(f"TRP file too short ({len(data)} bytes)")
    magic, version, file_size, count, entry_size, dev_flag, sha1, pad = struct.unpack(TRP_HEADER_FMT, data[:TRP_HEADER_SIZE])
    if magic != TRP_MAGIC:
        raise TrophyError(f"Bad TRP magic {magic:#010x}")
    if version != TRP_VERSION:
        raise TrophyError(f"Unsupported TRP version {version}")
    if entry_size != TRP_ENTRY_SIZE:
        raise TrophyError(f"Unsupported TRP entry size {entry_size}")
    if file_size != len(data):
        raise TrophyError(f"TRP header size {file_size} != file size {len(data)}")
    if pad != bytes(16):
        raise TrophyError("TRP header padding bytes are non-zero")
    table_end = TRP_HEADER_SIZE + count * entry_size
    if table_end > len(data):
        raise TrophyError("TRP entry table extends past EOF")
    expected_sha1 = hashlib.sha1(data[:28] + bytes(20) + data[48:]).digest()
    entries = []
    for i in range(count):
        at = TRP_HEADER_SIZE + i * entry_size
        raw_name, off, size, flag, epad = struct.unpack(TRP_ENTRY_FMT, data[at : at + entry_size])
        if epad != bytes(12):
            raise TrophyError(f"TRP entry {i} padding bytes are non-zero")
        name = raw_name.split(b"\0", 1)[0].decode("ascii")
        if off < table_end or off + size > len(data) or off % TRP_ALIGN != 0:
            raise TrophyError(f"TRP entry {name!r} has invalid offset/size ({off:#x}, {size})")
        entries.append(TrpEntry(name, off, size, flag, data[off : off + size]))
    return TrpArchive(version, file_size, dev_flag, sha1, sha1 == expected_sha1, tuple(entries))


def safe_trp_extract_path(dest_dir: Path, entry_name: str) -> Path:
    """Validate a TRP entry name and return a safe file path inside dest_dir."""
    bad = (not entry_name or entry_name in (".", "..") or any(c in entry_name for c in "\x00/\\:"))
    posix_p, win_p = PurePosixPath(entry_name), PureWindowsPath(entry_name)
    if bad or posix_p.is_absolute() or win_p.is_absolute() or win_p.drive or posix_p.name != entry_name:
        raise TrophyError(f"Unsafe TRP entry name: {entry_name!r}")
    root = dest_dir.resolve()
    target = (root / entry_name).resolve()
    if target.parent != root:
        raise TrophyError(f"TRP entry escapes extraction directory: {entry_name!r}")
    return target


def key_map_text(trophy_set: TrophySet) -> str:
    lines = [f"np_comm_id\t{trophy_set.np_comm_id}", *(f"{item.id}\t{item.key}" for item in trophy_set.items)]
    return "\n".join(lines) + "\n"


def build_trp_bytes(trophy_set: TrophySet, *, icon0_bytes: bytes) -> bytes:
    entries = [
        ("TROPCONF.SFM", tropconf_xml(trophy_set).encode("utf-8")),
        ("TROP.SFM", trop_xml(trophy_set).encode("utf-8")),
        ("ICON0.PNG", icon0_bytes),
    ]
    for item in trophy_set.all_trophies:
        png = None
        if item.icon_path is not None and item.icon_path.is_file():
            try:
                png = convert_icon_bytes(item.icon_path.read_bytes())
            except OSError:
                png = None
        if png is None:
            png = encode_png(draw_trophy_placeholder(item.grade, item.name, item.id))
        entries.append((f"TROP{item.id:03d}.PNG", png))
    return pack_trp(entries)


# ---------------------------------------------------------------- Build + Verify + Dump


def build_trophies(
    *,
    out_dir: Path = DEFAULT_OUT_DIR,
    lock_file: Path = DEFAULT_LOCK_FILE,
    offline: bool = False,
    force: bool = False,
    http_get: Optional[HttpFetcher] = None,
    log: Callable[[str], None] = print,
) -> tuple:
    lock_entries = read_lock(lock_file)
    cache_dir = out_dir / "cache"
    steam_cache = None
    if offline:
        steam_cache = load_cache(cache_dir, allow_partial=True)
        if steam_cache is None:
            log(f"Trophies: offline with no cache in {cache_dir}; using placeholders and {lock_file.name}")
    else:
        try:
            steam_cache = fetch_steam(cache_dir, force=force, http_get=http_get, log=log)
        except SteamFetchError as error:
            steam_cache = load_cache(cache_dir, allow_partial=True)
            what = f"reusing cache in {cache_dir}" if steam_cache else f"no cache; using placeholders and {lock_file.name}"
            log(f"Trophies: Steam unreachable ({error}); {what}")

    if steam_cache is not None:
        steam_keys = {a.api_name for a in steam_cache.achievements}
        lock_keys = {key for _tid, key in lock_entries}
        for key in sorted(lock_keys - steam_keys):
            log(f"Trophies: warning: {key} in {lock_file.name} is not a Steam achievement")
        for key in sorted(steam_keys - lock_keys):
            log(f"Trophies: warning: Steam achievement {key} is missing from {lock_file.name}")

    trophy_set = resolve_trophy_set(lock_entries, steam_cache)
    trp_bytes = build_trp_bytes(trophy_set, icon0_bytes=resolve_icon0_bytes())
    tsv_bytes = key_map_text(trophy_set).encode("utf-8")
    trp_path, tsv_path = out_dir / "TROPHY.TRP", out_dir / "trophies.tsv"
    _write_if_changed(trp_path, trp_bytes)
    _write_if_changed(tsv_path, tsv_bytes)
    counts = {g: sum(1 for t in trophy_set.items if t.grade == g) for g in "GSB"}
    log(
        f"Trophies: {trp_path} ({len(trp_bytes):,} bytes, {trophy_set.np_comm_id}, {len(trophy_set.all_trophies)} trophies: "
        f"1P + {counts['G']}G + {counts['S']}S + {counts['B']}B = {trophy_set.points} pts, "
        f"{'Steam data' if steam_cache else 'placeholders'})"
    )
    return trp_path, tsv_path, trophy_set


def verify_trp(trp_path: Path) -> tuple:
    """Validate TROPHY.TRP structure, SHA-1, SFM XML, points budget and PNG sizes. Returns (errors, summary)."""
    errors = []
    archive = unpack_trp(trp_path.read_bytes())
    if not archive.sha1_ok:
        errors.append("TRP header SHA-1 mismatch")
    conf_entry, trop_entry, icon0_entry = archive.get("TROPCONF.SFM"), archive.get("TROP.SFM"), archive.get("ICON0.PNG")
    for name, entry in (("TROPCONF.SFM", conf_entry), ("TROP.SFM", trop_entry), ("ICON0.PNG", icon0_entry)):
        if entry is None:
            errors.append(f"missing {name}")
    if errors:
        return errors, ""

    def check_png(entry: TrpEntry, size) -> None:
        try:
            with Image.open(io.BytesIO(entry.data)) as img:
                img.verify()
            with Image.open(io.BytesIO(entry.data)) as img:
                if img.format != "PNG" or img.mode != "RGBA" or img.size != tuple(size):
                    errors.append(f"{entry.name} is {img.format} {img.mode} {img.size}, expected PNG RGBA {size}")
        except OSError as exc:
            errors.append(f"{entry.name} is not a valid PNG: {exc}")

    check_png(icon0_entry, ICON0_SIZE)
    conf_root = ET.fromstring(conf_entry.data.decode("utf-8"))
    trop_root = ET.fromstring(trop_entry.data.decode("utf-8"))
    try:
        validate_np_comm_id((conf_root.findtext("npcommid") or "").strip())
    except TrophyError as exc:
        errors.append(str(exc))
    conf_trophies, trop_trophies = conf_root.findall("trophy"), trop_root.findall("trophy")
    if len(conf_trophies) != len(trop_trophies):
        errors.append(f"TROPCONF trophy count ({len(conf_trophies)}) != TROP count ({len(trop_trophies)})")

    pts = 0
    grades = {"P": 0, "G": 0, "S": 0, "B": 0}
    for idx, node in enumerate(conf_trophies):
        tid = int(node.attrib["id"])
        if tid != idx:
            errors.append(f"non-contiguous trophy id {tid} at index {idx}")
        grade = node.attrib["ttype"]
        grades[grade] = grades.get(grade, 0) + 1
        pts += GRADE_POINTS.get(grade, 0)
        png = archive.get(f"TROP{tid:03d}.PNG")
        if png is None:
            errors.append(f"missing TROP{tid:03d}.PNG")
        else:
            check_png(png, TROPHY_ICON_SIZE)
    if grades.get("P") != 1:
        errors.append(f"expected exactly 1 Platinum trophy, found {grades.get('P')}")
    for node in trop_trophies:
        for field, limit in (("name", MAX_NAME_BYTES), ("detail", MAX_DETAIL_BYTES)):
            nbytes = len((node.findtext(field) or "").encode("utf-8"))
            if nbytes > limit:
                errors.append(f"trophy {node.attrib['id']} {field} exceeds {limit} UTF-8 bytes ({nbytes})")
    policy = conf_root.attrib.get("policy", POLICY)
    low, high = POLICY_POINTS.get(policy, (0, 9999))
    if not (low <= pts <= high):
        errors.append(f"total points {pts} outside Sony {policy!r} budget ({low}-{high})")
    pngs = sum(1 for e in archive.entries if e.name.endswith(".PNG"))
    summary = (
        f"TRP v{archive.version}, sha1_ok={archive.sha1_ok}, {len(conf_trophies)} trophies "
        f"({grades['P']}P/{grades['G']}G/{grades['S']}S/{grades['B']}B), {pts} pts ({policy}), {pngs} PNGs"
    )
    return errors, summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build and verify the Jupiter Hell Classic PS Vita trophy pack.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_fetch = sub.add_parser("fetch", help="Download Steam achievement metadata and icons into vita/trophies/cache/")
    p_fetch.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    p_fetch.add_argument("--force", action="store_true")

    p_build = sub.add_parser("build", help="Build TROPHY.TRP and trophies.tsv")
    p_build.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    p_build.add_argument("--lock", type=Path, default=DEFAULT_LOCK_FILE)
    p_build.add_argument("--offline", action="store_true", help="never touch the network; use the cache or placeholders")
    p_build.add_argument("--force", action="store_true", help="re-download Steam data even when the cache is intact")

    p_verify = sub.add_parser("verify", help="Verify a TROPHY.TRP")
    p_verify.add_argument("trp", nargs="?", type=Path, default=DEFAULT_OUT_DIR / "TROPHY.TRP")

    p_dump = sub.add_parser("dump", help="List (and optionally extract) a TROPHY.TRP archive")
    p_dump.add_argument("trp", type=Path)
    p_dump.add_argument("--extract", type=Path, default=None)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "fetch":
            cache = fetch_steam(args.out / "cache", force=args.force)
            print(f"Fetched {len(cache.achievements)} Steam achievements into {cache.cache_dir}")
        elif args.cmd == "build":
            build_trophies(out_dir=args.out, lock_file=args.lock, offline=args.offline, force=args.force)
        elif args.cmd == "verify":
            errs, summary = verify_trp(args.trp)
            for err in errs:
                print(f"ERROR: {err}", file=sys.stderr)
            if errs:
                return 1
            print(f"OK: {args.trp}: {summary}")
        elif args.cmd == "dump":
            archive = unpack_trp(args.trp.read_bytes())
            print(f"TRP v{archive.version}: {archive.file_size:,} bytes, {len(archive.entries)} entries, sha1_ok={archive.sha1_ok}")
            for entry in archive.entries:
                print(f"  {entry.name:20s} offset=0x{entry.offset:06x} size={entry.size:7d}")
            if args.extract:
                args.extract.mkdir(parents=True, exist_ok=True)
                for entry in archive.entries:
                    safe_trp_extract_path(args.extract, entry.name).write_bytes(entry.data)
    except (TrophyError, SteamFetchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
