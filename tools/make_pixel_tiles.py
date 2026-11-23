# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw the web client's pixel-art terrain textures (16x16 PNG tiles) into beastborn/ui/web/static/img/terrain/px/.

The PNGs are committed, so this is only needed to change them:

    python tools/make_pixel_tiles.py

Pure Python (zlib + struct), no image library. Every texture is drawn from a fixed seed, so running the script again
gives the same files. The browser scales them up with ``image-rendering: pixelated`` (see beastborn.css). An artist
can replace any of the PNGs with hand-drawn 16x16 tiles of the same name.
"""
from __future__ import annotations

import random
import struct
import zlib
from pathlib import Path

OUT_DIR: Path = Path(__file__).resolve().parent.parent / "beastborn" / "ui" / "web" / "static" / "img" / "terrain" / "px"
SIZE: int = 16
GRASS_VARIANTS: int = 3
MUD_VARIANTS: int = 2

RGB = tuple[int, int, int]
Pixels = list[list[RGB]]

GRASS: dict[str, RGB] = {
    "base": (79, 138, 58), "dark": (62, 113, 46), "deep": (48, 92, 38), "light": (100, 163, 71), "tip": (139, 196, 92),
}
MUD: dict[str, RGB] = {
    "base": (107, 79, 51), "dark": (85, 61, 39), "light": (130, 97, 63), "wet": (70, 86, 78), "shine": (120, 146, 132),
    "stone": (154, 132, 102),
}


def png(pixels: Pixels) -> bytes:
    """An RGB PNG of ``pixels`` (rows of (r, g, b))."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    height, width = len(pixels), len(pixels[0])
    raw: bytes = b"".join(b"\x00" + bytes(c for rgb in row for c in rgb) for row in pixels)
    header: bytes = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def put(pixels: Pixels, x: int, y: int, rgb: RGB) -> None:
    pixels[y % SIZE][x % SIZE] = rgb  # wraps around: the tiles repeat seamlessly


def grass(seed: int) -> Pixels:
    rng = random.Random(seed)
    pixels: Pixels = [[GRASS["base"]] * SIZE for _ in range(SIZE)]
    for _ in range(46):  # speckles
        put(pixels, rng.randrange(SIZE), rng.randrange(SIZE), rng.choice((GRASS["dark"], GRASS["dark"], GRASS["light"])))
    for _ in range(7):  # blades: a dark root, a lighter stem, a bright tip
        x, y = rng.randrange(SIZE), rng.randrange(SIZE)
        put(pixels, x, y + 1, GRASS["deep"])
        put(pixels, x, y, GRASS["light"])
        put(pixels, x + rng.choice((-1, 0, 1)), y - 1, GRASS["tip"])
    return pixels


def mud(seed: int) -> Pixels:
    rng = random.Random(seed)
    pixels: Pixels = [[MUD["base"]] * SIZE for _ in range(SIZE)]
    for _ in range(52):
        put(pixels, rng.randrange(SIZE), rng.randrange(SIZE), rng.choice((MUD["dark"], MUD["dark"], MUD["light"])))
    for _ in range(2):  # puddles with a glint
        x, y, w = rng.randrange(SIZE), rng.randrange(SIZE), rng.randint(3, 5)
        for dx in range(w):
            put(pixels, x + dx, y, MUD["wet"])
            if 0 < dx < w - 1:
                put(pixels, x + dx, y + 1, MUD["wet"])
        put(pixels, x + 1, y, MUD["shine"])
    for _ in range(2):  # pebbles
        x, y = rng.randrange(SIZE), rng.randrange(SIZE)
        put(pixels, x, y, MUD["stone"])
        put(pixels, x, y + 1, MUD["dark"])
    return pixels


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    textures: dict[str, Pixels] = {}
    for variant in range(GRASS_VARIANTS):
        textures[f"grass_{variant}.png"] = grass(100 + variant)
    for variant in range(MUD_VARIANTS):
        textures[f"mud_{variant}.png"] = mud(200 + variant)
    for name, pixels in textures.items():
        (OUT_DIR / name).write_bytes(png(pixels))
        print(f"  img/terrain/px/{name}")


if __name__ == "__main__":
    main()
