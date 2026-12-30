---
name: flood-map
description: Map what floods as water rises on an elevation grid.
---

Run `python3 scripts/flood.py GRID.asc --rise 0,5,10 --seed COLUMN,ROW --out DIR` on the grid the user chose. Confirm where the water starts before trusting the areas. Report flooded and cut-off ground separately. Say that this is a height comparison with a level water surface, not a flood forecast.
