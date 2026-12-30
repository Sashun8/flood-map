#!/usr/bin/env python3
"""Show which ground floods as water rises from one point on an elevation grid.

  flood.py GRID.asc --rise 0,5,10            measure and print a table
  flood.py GRID.asc --rise 0,5,10 --out DIR  also draw one PNG map per step

Standard library only. This is a height comparison, not a flow model."""

import argparse
import csv
import heapq
import math
import struct
import sys
import zlib
from array import array
from collections import deque
from dataclasses import dataclass
from pathlib import Path

DRY = float("inf")  # cells without data can never be at or below a water level
SNAP = 12


class GridError(Exception):
    pass


@dataclass
class Grid:
    width: int
    height: int
    cell: float
    data: array  # metres, row by row from the north-west corner


def load(path, cell_metres=None):
    """Read an ESRI ASCII grid (.asc)."""
    header, values = {}, array("d")
    with open(path, encoding="utf-8") as f:
        for line in f:
            parts = line.split()
            if not parts:
                continue
            if not values and parts[0][0].isalpha() and parts[0].lower() != "nan":
                if len(parts) != 2:
                    raise GridError(f"can't read header line: {line.strip()[:60]}")
                header[parts[0].lower()] = parts[1]
                continue
            try:
                values.extend(float(x) for x in parts)
            except ValueError:
                raise GridError("found text among the heights") from None
    try:
        w, h = int(header["ncols"]), int(header["nrows"])
        cell = float(header["cellsize"])
        gap = float(header.get("nodata_value", -9999))
    except KeyError as e:
        raise GridError(f"the header has no {e.args[0]}") from None
    except ValueError:
        raise GridError("the header has a value that is not a number") from None
    if w < 1 or h < 1 or len(values) != w * h:
        raise GridError(f"expected {w} x {h} heights, found {len(values)}")
    if cell_metres is None and cell < 0.1:
        raise GridError("the cell size looks like degrees, give --cell-metres")
    cell = cell_metres or cell
    if not (math.isfinite(cell) and cell > 0):
        raise GridError("the cell size must be above zero")
    data = array("d", (v if math.isfinite(v) and v != gap else DRY for v in values))
    if min(data) == DRY:
        raise GridError("every cell is empty")
    return Grid(w, h, cell, data)


def lowest(grid):
    i = min(range(len(grid.data)), key=grid.data.__getitem__)
    return i % grid.width, i // grid.width


def around(grid, i):
    """Neighbours to the west, east, north and south."""
    x = i % grid.width
    if x:
        yield i - 1
    if x < grid.width - 1:
        yield i + 1
    if i >= grid.width:
        yield i - grid.width
    if i < len(grid.data) - grid.width:
        yield i + grid.width


def nearest_wet(grid, seed, level):
    """The seed, or the closest cell under water within SNAP cells."""
    sx, sy = seed
    best = None
    for y in range(max(0, sy - SNAP), min(grid.height, sy + SNAP + 1)):
        for x in range(max(0, sx - SNAP), min(grid.width, sx + SNAP + 1)):
            i = y * grid.width + x
            if grid.data[i] <= level:
                far = (x - sx) ** 2 + (y - sy) ** 2
                if best is None or far < best[0]:
                    best = far, i
    return best and best[1]


def connected(grid, seed, level):
    """Cells at or below the level that water can reach from the seed."""
    mask = bytearray(len(grid.data))
    start = nearest_wet(grid, seed, level)
    if start is None:
        return mask
    mask[start] = 1
    todo = deque([start])
    while todo:
        for i in around(grid, todo.popleft()):
            if not mask[i] and grid.data[i] <= level:
                mask[i] = 1
                todo.append(i)
    return mask


def bathtub(grid, level):
    """Every cell at or below the level, reachable or not."""
    return bytearray(v <= level for v in grid.data)


def first_rise(grid, seed, base, target):
    """Smallest rise that brings water to the target: the lowest pass on the way there."""
    goal = target[1] * grid.width + target[0]
    start = nearest_wet(grid, seed, base)
    if start is None or grid.data[goal] == DRY:
        return None
    best = {start: max(base, grid.data[start])}
    heap = [(best[start], start)]
    while heap:
        level, i = heapq.heappop(heap)
        if i == goal:
            return level - base
        if level > best[i]:
            continue
        for n in around(grid, i):
            need = max(level, grid.data[n])
            if need < best.get(n, DRY):
                best[n] = need
                heapq.heappush(heap, (need, n))
    return None


def slopes(grid):
    """West-east and north-south steepness of each cell, in metres per metre."""
    w, d = grid.width, grid.data

    def fall(i, back, ahead):
        """Drop across a cell. Edges and gaps use the one neighbour they have."""
        near = [j if ok and d[j] != DRY else i for j, ok in (back, ahead)]
        steps = (near[0] != i) + (near[1] != i)
        return (d[near[0]] - d[near[1]]) / (steps * grid.cell) if steps else 0.0

    return [
        (0.0, 0.0)
        if z == DRY
        else (
            fall(i, (i - 1, i % w > 0), (i + 1, i % w < w - 1)),
            fall(i, (i - w, i >= w), (i + w, i < len(d) - w)),
        )
        for i, z in enumerate(d)
    ]


def shade(grid):
    """Hillshade from 0.3 to 1, lit from the north-west. Gentle land is exaggerated."""
    tilt = slopes(grid)
    steep = sum(math.hypot(*t) for t in tilt) / len(tilt)
    boost = min(20, max(1, 0.45 / steep)) if steep else 1
    out = array("d")
    for a, b in tilt:
        a, b = a * boost, b * boost
        lit = (0.7071 - 0.5 * a - 0.5 * b) / math.sqrt(a * a + b * b + 1)
        out.append(0.3 + 0.7 * max(0.0, min(1.0, lit)))
    return out


def mix(a, b, t):
    return [p + (q - p) * t for p, q in zip(a, b)]


LAND = ((74, 110, 82), (190, 170, 122), (238, 232, 220))
SHALLOW, DEEP, CUT_OFF = (112, 190, 220), (18, 62, 120), (226, 142, 60)


def draw(grid, light, wet, low, level, deepest):
    """RGB rows. Blue is flooded, orange is low ground the water can't reach."""
    known = [v for v in grid.data if v != DRY]
    bottom, span = min(known), (max(known) - min(known)) or 1
    rgb = bytearray()
    for i, z in enumerate(grid.data):
        if z == DRY:
            rgb += b"\x28\x28\x2c"
            continue
        if wet[i]:
            colour = mix(SHALLOW, DEEP, min(1, (level - z) / deepest))
            lit = 0.75 + 0.25 * light[i]
        else:
            t = 2 * (z - bottom) / span
            colour = mix(LAND[0], LAND[1], t) if t < 1 else mix(LAND[1], LAND[2], t - 1)
            if low[i]:
                colour = mix(colour, CUT_OFF, 0.7)
            lit = light[i]
        rgb += bytes(max(0, min(255, round(c * lit))) for c in colour)
    return rgb


def write_png(path, width, height, rgb, zoom=1):
    rows = bytearray()
    for y in range(height):
        row = rgb[y * width * 3 : (y + 1) * width * 3]
        if zoom > 1:
            row = b"".join(bytes(row[x : x + 3]) * zoom for x in range(0, len(row), 3))
        rows += (b"\x00" + bytes(row)) * zoom

    def chunk(kind, body):
        check = zlib.crc32(kind + body)
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", check)

    size = struct.pack(">IIBBBBB", width * zoom, height * zoom, 8, 2, 0, 0, 0)
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", size)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + chunk(b"IEND", b"")
    )


def pair(text):
    try:
        x, y = (int(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("use COLUMN,ROW") from None
    return x, y


def rises(text):
    try:
        got = sorted({float(v) for v in text.split(",")})
    except ValueError:
        raise argparse.ArgumentTypeError("use numbers such as 0,5,10") from None
    if not all(math.isfinite(v) and v >= 0 for v in got):
        raise argparse.ArgumentTypeError("rises must be zero or more")
    return got


def main(args=None):
    ap = argparse.ArgumentParser(description="Map what floods as water rises.")
    ap.add_argument("grid", help="ESRI ASCII grid with heights in metres")
    ap.add_argument("--rise", type=rises, required=True, help="metres, e.g. 0,5,10")
    ap.add_argument(
        "--seed",
        type=pair,
        help="COLUMN,ROW of the water, from 0,0 at top left (default: lowest cell)",
    )
    ap.add_argument(
        "--base",
        type=float,
        help="water height before the rise (default: ground height at the seed)",
    )
    ap.add_argument(
        "--reach",
        type=pair,
        help="COLUMN,ROW: also print the rise that first wets this cell",
    )
    ap.add_argument("--cell-metres", type=float, help="override the cell size")
    ap.add_argument("--out", type=Path, help="folder for PNG maps and flood.csv")
    x = ap.parse_args(args)
    try:
        grid = load(x.grid, x.cell_metres)
        seed = x.seed or lowest(grid)
        for name, spot in (("--seed", seed), ("--reach", x.reach)):
            if spot and not (0 <= spot[0] < grid.width and 0 <= spot[1] < grid.height):
                raise GridError(f"{name} is outside the grid")
        ground = grid.data[seed[1] * grid.width + seed[0]]
        if ground == DRY:
            raise GridError("the seed has no height data")
    except (GridError, OSError, UnicodeDecodeError) as e:
        sys.exit(f"Grid: {e}")
    base = ground if x.base is None else x.base
    km2 = grid.cell**2 / 1e6
    print(
        f"{grid.width} x {grid.height} cells of {grid.cell:g} m, water starts at {base:g} m"
    )
    print(f"{'rise m':>7} {'flooded km2':>12} {'cut off km2':>12} {'deepest m':>10}")
    light = shade(grid) if x.out else None
    if x.out:
        x.out.mkdir(parents=True, exist_ok=True)
    table = []
    for rise in x.rise:
        level = base + rise
        wet, low = connected(grid, seed, level), bathtub(grid, level)
        flooded, cut_off = sum(wet) * km2, (sum(low) - sum(wet)) * km2
        deep = max((level - z for z, w in zip(grid.data, wet) if w), default=0)
        table.append([f"{rise:g}", f"{flooded:.4f}", f"{cut_off:.4f}", f"{deep:.2f}"])
        print(f"{rise:7g} {flooded:12.3f} {cut_off:12.3f} {deep:10.1f}")
        if x.out:
            deepest = max(1.0, base + x.rise[-1] - min(grid.data))
            zoom = max(1, 720 // max(grid.width, grid.height))
            rgb = draw(grid, light, wet, low, level, deepest)
            write_png(x.out / f"rise-{rise:g}.png", grid.width, grid.height, rgb, zoom)
    if x.out:
        with open(x.out / "flood.csv", "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(
                [["rise_m", "flooded_km2", "cut_off_km2", "deepest_m"], *table]
            )
    if x.reach:
        need = first_rise(grid, seed, base, x.reach)
        spot = f"{x.reach[0]},{x.reach[1]}"
        print(
            f"Cell {spot} "
            + (
                "can't be reached"
                if need is None
                else f"first floods at a rise of {need:.1f} m"
            )
        )


if __name__ == "__main__":
    main()
