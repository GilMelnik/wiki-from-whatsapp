"""The image of the wiki's link previews (``site.share_banner``): render it again from its source.

``python -m step_11_site.share_banner`` turns ``share_banner.source`` (the picture as the owner
chose it, any size) into ``<site.custom_dir>/<share_banner.file>``: cropped from the centre to
``width`` x ``height``, without metadata, as a progressive JPEG of ``quality``. The file must
weigh at most ``max_bytes`` (WhatsApp drops a preview image that is too heavy), else the run
stops. Needs ImageMagick (``convert``) on the machine; the site build does not: it only copies
the finished file. A new picture gets a new ``file`` name, because the apps cache a preview
image by its address.

``overrides/main.html`` writes the preview tags (Open Graph and X) of every page from the same
settings.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from utils.config import PROJECT_ROOT, section
from utils.logging_setup import setup_step_logging
from utils.paths import STEP_11

SITE_CONFIG = section("site")
BANNER = SITE_CONFIG["share_banner"]
logger = logging.getLogger(__name__)

# JPEG start-of-frame markers (baseline, progressive, ...): they carry the image's size
_SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


class BannerError(Exception):
    """The rendered banner is not what ``site.share_banner`` asks for."""


def banner_path() -> Path:
    """Where the finished banner lives in the repository (the theme's folder, served as is)."""
    return PROJECT_ROOT / SITE_CONFIG["custom_dir"] / BANNER["file"]


def jpeg_size(path: Path) -> tuple[int, int]:
    """(width, height) of the JPEG at ``path``, read from its start-of-frame segment."""
    data = path.read_bytes()
    if data[:2] != b"\xff\xd8":
        raise BannerError(f"{path} is not a JPEG file")
    position = 2
    while position + 9 <= len(data):
        if data[position] != 0xFF:
            raise BannerError(f"{path}: broken JPEG segment at byte {position}")
        marker = data[position + 1]
        length = int.from_bytes(data[position + 2:position + 4], "big")
        if marker in _SOF_MARKERS:
            height = int.from_bytes(data[position + 5:position + 7], "big")
            width = int.from_bytes(data[position + 7:position + 9], "big")
            return width, height
        position += 2 + length
    raise BannerError(f"{path}: no start-of-frame segment, so no size")


def render(source: Path, target: Path) -> int:
    """Write the banner from ``source`` to ``target``; return its weight in bytes."""
    width, height = BANNER["width"], BANNER["height"]
    target.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "convert", str(source), "-auto-orient",
        "-resize", f"{width}x{height}^", "-gravity", "center", "-extent", f"{width}x{height}",
        "-strip", "-sampling-factor", "4:2:0", "-interlace", "JPEG",
        "-quality", str(BANNER["quality"]), f"jpeg:{target}",
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except FileNotFoundError as error:
        raise BannerError("ImageMagick's `convert` is not installed; it renders the banner") from error
    except subprocess.CalledProcessError as error:
        raise BannerError(f"convert failed on {source}: {error.stderr.strip()}") from error
    size = jpeg_size(target)
    if size != (width, height):
        raise BannerError(f"{target} came out {size[0]}x{size[1]}, not {width}x{height}")
    weight = target.stat().st_size
    if weight > BANNER["max_bytes"]:
        raise BannerError(
            f"{target} weighs {weight} bytes, more than share_banner.max_bytes={BANNER['max_bytes']}: "
            f"lower share_banner.quality (now {BANNER['quality']})"
        )
    return weight


def main() -> None:
    setup_step_logging(STEP_11)
    source, target = PROJECT_ROOT / BANNER["source"], banner_path()
    weight = render(source, target)
    logger.info(f"share banner {source} -> {target}: {BANNER['width']}x{BANNER['height']}, {weight} bytes")


if __name__ == "__main__":
    main()
