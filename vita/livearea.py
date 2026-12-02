#!/usr/bin/env python3
"""PS Vita LiveArea artwork generator for Jupiter Hell Classic (Steam AppID 3126530).

    python3 vita/livearea.py [--force]
    uv run --with pillow python vita/livearea.py [--force]

Downloads the game's public Steam CDN store artwork once into vita/livearea/store/
(cached across runs, no Steam client or login required) and composes the four
8-bit indexed PNG assets expected by the PS Vita LiveArea and VPK installer:

    icon0.png     128x128   8-bit indexed (no alpha)   Home Screen bubble icon
    bg0.png       840x500   8-bit indexed (no alpha)   LiveArea background
    gate.png      280x158   8-bit indexed (tRNS)       LiveArea start gate logo
    pic0.png      960x544   8-bit indexed (no alpha)   Launch splash screen

All outputs are 8-bit indexed PNGs (the PS Vita installer rejects truecolor pic0
with promote error 0x8010113D, and icon0 must not carry an alpha channel). Outputs
are skipped when vita/livearea/stamp.txt matches this script and the cached store
sources unless --force is passed.

Requires Python 3 and Pillow (`pip install pillow`).
"""

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

STEAM_APP_ID = "3126530"
CDN_BASES = (
    f"https://cdn.akamai.steamstatic.com/steam/apps/{STEAM_APP_ID}/",
    f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{STEAM_APP_ID}/",
)
USER_AGENT = "jhc-vita-livearea/1.0"

OUT_DIR = Path(__file__).resolve().parent / "livearea"
STORE_DIR = OUT_DIR / "store"
STAMP_FILE = OUT_DIR / "stamp.txt"

FILES = ("icon0.png", "bg0.png", "gate.png", "pic0.png")
SIZES = {
    "icon0.png": (128, 128),
    "bg0.png": (840, 500),
    "gate.png": (280, 158),
    "pic0.png": (960, 544),
}

PALETTE_COLORS = 256  # 8-bit indexed
KMEANS = 8            # k-means refinement passes over median-cut palette
GATE_LOGO_WIDTH = 0.92
GATE_LOGO_HEIGHT = 0.85

# {cached filename: (Steam CDN path, expected SHA-256 the crops were designed for)}
SOURCES = {
    "library.jpg": (
        "library_600x900_2x.jpg",
        "98ad5bf92913a5f1b3b7c10746e98bc0c41c40eae4ff652a73824993f601dd97",
    ),
    "hero.jpg": (
        "library_hero.jpg",
        "abfba1bec892cdf56ba41d6bc4b997382546f3da484c9a60a2c5b21f398b81e4",
    ),
    "logo.png": (
        "logo_2x.png",
        "492aee7d3b29869259ffce2113a6e8becf318b82118534ba544762da9f4216c8",
    ),
    "capsule.jpg": (
        "capsule_616x353.jpg",
        "430340024b2566e4fb2772b0882ca1bb6dee6395138f24fd3623e4edc7dc6e35",
    ),
}

# Demon head + horns + spiked shoulders + glowing upper chest framed for Vita's circular bubble
ICON_CROP = (125, 175, 475, 525)


def _require_pillow():
    try:
        from PIL import Image
    except ImportError:
        sys.exit(
            "Pillow is required to generate LiveArea artwork.\n"
            "Install it with: pip install pillow\n"
            "Or run via uv:   uv run --with pillow python vita/livearea.py"
        )
    return Image


def _download(cdn_file: str) -> bytes:
    last_error = None
    for base in CDN_BASES:
        url = base + cdn_file
        print(f"Downloading {url}")
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except OSError as error:
            last_error = error
    raise RuntimeError(
        f"cannot download {cdn_file} from Steam CDN ({last_error}); "
        "LiveArea art generation needs it once to populate vita/livearea/store/"
    ) from last_error


def fetch() -> dict:
    """Return {name: Path} for cached store images, downloading missing ones."""
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, (cdn_file, expected_sha256) in SOURCES.items():
        path = STORE_DIR / name
        if not path.exists():
            data = _download(cdn_file)
            part = path.with_name(path.name + ".part")
            part.write_bytes(data)
            part.replace(path)
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected_sha256:
            print(
                f"warning: {path.name} SHA-256 differs from the store image the crops were made for "
                f"(expected {expected_sha256[:12]}..., got {actual[:12]}...); check {OUT_DIR}",
                file=sys.stderr,
            )
        paths[name] = path
    return paths


def cover(image, size, box=None):
    """Scale image (or its crop box) to fill size, centered, cropping overflow."""
    Image = _require_pillow()
    if box is not None:
        image = image.crop(tuple(box))
    width, height = size
    scale = max(width / image.width, height / image.height)
    scaled = image.resize(
        (round(image.width * scale), round(image.height * scale)),
        Image.LANCZOS,
    )
    left = (scaled.width - width) // 2
    top = (scaled.height - height) // 2
    return scaled.crop((left, top, left + width, top + height))


def indexed(image):
    """Convert an image to an opaque 8-bit indexed palette with k-means refinement."""
    Image = _require_pillow()
    return image.convert("RGB").quantize(
        PALETTE_COLORS,
        method=Image.Quantize.MEDIANCUT,
        kmeans=KMEANS,
        dither=Image.Dither.NONE,
    )


def logo_gate(logo, size, width_ratio=GATE_LOGO_WIDTH, height_ratio=GATE_LOGO_HEIGHT):
    """Trim logo to its opaque bounds, center inside size, and quantize to 8-bit indexed
    with a single transparent palette entry (tRNS)."""
    Image = _require_pillow()
    bbox = logo.getbbox()
    if bbox is not None:
        logo = logo.crop(bbox)
    scale = min(width_ratio * size[0] / logo.width, height_ratio * size[1] / logo.height)
    logo = logo.resize(
        (round(logo.width * scale), round(logo.height * scale)),
        Image.LANCZOS,
    )
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    out.alpha_composite(logo, ((size[0] - logo.width) // 2, (size[1] - logo.height) // 2))
    # Composite edges against black, then threshold alpha at 50% (indexed PNG has one tRNS entry).
    rgb = Image.new("RGB", size, (0, 0, 0))
    rgb.paste(out, mask=out.getchannel("A"))
    image = rgb.quantize(
        PALETTE_COLORS - 1,
        method=Image.Quantize.MEDIANCUT,
        kmeans=KMEANS,
        dither=Image.Dither.NONE,
    )
    clear = PALETTE_COLORS - 1
    raw_palette = image.getpalette() or []
    if len(raw_palette) < 3 * clear:
        raw_palette = raw_palette + [0] * (3 * clear - len(raw_palette))
    palette = [*raw_palette[: 3 * clear], 0, 0, 0]
    alpha = out.getchannel("A").point(lambda a: 255 if a >= 128 else 0)
    image.paste(clear, mask=alpha.point(lambda a: 255 - a))
    image.putpalette(palette)
    image.info["transparency"] = clear
    return image


def compose(paths: dict) -> dict:
    """Compose the four PS Vita LiveArea PNG images from cached Steam store art."""
    Image = _require_pillow()
    library = Image.open(paths["library.jpg"]).convert("RGB")
    hero = Image.open(paths["hero.jpg"]).convert("RGB")
    logo = Image.open(paths["logo.png"]).convert("RGBA")
    capsule = Image.open(paths["capsule.jpg"]).convert("RGB")
    return {
        "icon0.png": indexed(cover(library, SIZES["icon0.png"], ICON_CROP)),
        "bg0.png": indexed(cover(hero, SIZES["bg0.png"])),
        "gate.png": logo_gate(logo, SIZES["gate.png"]),
        "pic0.png": indexed(cover(capsule, SIZES["pic0.png"])),
    }


def compute_stamp(paths: dict) -> str:
    """Hash this script and all cached source files to detect input changes."""
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for name in sorted(paths):
        digest.update(paths[name].read_bytes())
    return digest.hexdigest()


def report_outputs() -> None:
    Image = _require_pillow()
    for name in FILES:
        path = OUT_DIR / name
        with Image.open(path) as im:
            trns = "tRNS" in im.info or "transparency" in im.info
            trns_str = f"transparency={im.info['transparency']}" if trns else "opaque"
            print(
                f"  {path}  {im.width}x{im.height}  mode={im.mode}  "
                f"{trns_str}  {path.stat().st_size:,} B"
            )


def generate(force: bool = False) -> Path:
    """Generate LiveArea PNGs in vita/livearea/ if missing or out of date."""
    _require_pillow()
    paths = fetch()
    current = compute_stamp(paths)
    if (
        not force
        and STAMP_FILE.exists()
        and STAMP_FILE.read_text(encoding="utf-8").strip() == current
        and all((OUT_DIR / name).exists() for name in FILES)
    ):
        print(f"LiveArea art up to date in {OUT_DIR}")
        report_outputs()
        return OUT_DIR

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, image in compose(paths).items():
        image.save(OUT_DIR / name, optimize=True)
    STAMP_FILE.write_text(current + "\n", encoding="utf-8")
    print(f"Generated LiveArea art in {OUT_DIR}:")
    report_outputs()
    return OUT_DIR


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Regenerate PNGs even if stamp.txt matches cached inputs.",
    )
    args = parser.parse_args(argv)
    generate(force=args.force)


if __name__ == "__main__":
    main()
