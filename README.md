# flood-map

Flood Map shows which ground floods as water rises from one point on an elevation grid, and which low ground stays dry behind a ridge.

![Four maps of an invented valley as the water rises 5, 10, 15 and 30 m](examples/valley.png)

Blue is flooded. Orange is lower than the water but cut off from it. Simple "colour everything below this height" maps count both.

## Install

Use Python 3.10+. No packages are required.

To use it as an agent skill, copy this whole folder into your agent's skills folder (for Claude Code, `~/.claude/skills/flood-map`) and run the commands from there.

## Example

```sh
python3 examples/demo.py
```

This invents a river valley with a hollow behind a ridge, floods it in five steps and prints

```text
180 x 180 cells of 30 m, water starts at 5.42 m
 rise m  flooded km2  cut off km2  deepest m
      5        6.107        0.218        9.2
     10        9.796        0.000       14.2
     15       12.183        0.000       19.2
     20       14.178        0.000       24.2
     30       17.443        0.000       34.2
Cell 153,74 first floods at a rise of 7.0 m
```

At 5 m part of the hollow is below the water but still dry. The last line gives the rise that first gets over the ridge.

For your own terrain, use an ESRI ASCII grid (`.asc`) with heights in metres. GDAL can convert most elevation files with `gdal_translate -of AAIGrid in.tif out.asc`.

```sh
python3 scripts/flood.py terrain.asc --rise 0,5,10 --seed 103,179 --out maps
```

`--seed` is the column and row where the water is, counted from 0,0 at the top left. Without it the lowest cell is used. `--reach COLUMN,ROW` prints the rise that first wets one cell. `--base` sets the starting water height. `--out` writes one PNG per step and a `flood.csv`, replacing earlier ones with the same names.

## How it works

A breadth-first search spreads from the seed to the four neighbours of each wet cell at or below the water level. `--reach` runs Dijkstra's algorithm with the highest point on a path as its cost, which finds the lowest pass between the water and the cell. A test checks that the two methods agree on every cell of a small grid.

## Limits

- This compares heights. It has no rainfall, flow, time, drains or river slope: the water surface is level everywhere. Do not use it for safety, building or insurance decisions.
- Results are only as good as the grid. Walls, culverts and bridges are often missing or wrong in elevation data. Cells without data block water.
- Grids in degrees are refused unless `--cell-metres` gives a cell size. Areas then assume square cells of that size.
- A dry seed moves to the nearest flooded cell within 12 cells. Everything is held in memory in plain Python, so crop large grids first.

## Tests

`python3 -m unittest discover -s tests` uses small invented grids and temporary folders.

Built with AI coding tools. MIT licence.
