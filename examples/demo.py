"""Build an invented valley with a side basin behind a ridge, then flood it."""

import math
import subprocess
import sys
import tempfile
from pathlib import Path

SIZE = 180
SEED = "103,179"  # where the river leaves the map
RISES = "5,10,15,20,30"


def height(x, y):
    river = 84 + 20 * math.sin(y / 24)
    valley = 0.011 * (x - river) ** 2 + 0.03 * (SIZE - y)
    basin = 46 * math.exp(-((x - 153) ** 2 + (y - 74) ** 2) / 330)
    hills = 0.0
    for size, tall in ((31, 3.2), (17, 1.9), (9, 0.9), (5, 0.4)):
        hills += tall * math.sin(x / size + 1.7 * math.sin(y / size / 1.3))
        hills += tall * math.cos(y / size + 1.3 * math.sin(x / size / 1.6))
    away = min(1, abs(x - river) / 30)
    return 4 + valley - basin + hills * (0.25 + away)


out = (
    Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="flood-"))
)
out.mkdir(parents=True, exist_ok=True)
grid = out / "valley.asc"
rows = (" ".join(f"{height(x, y):.2f}" for x in range(SIZE)) for y in range(SIZE))
grid.write_text(
    f"ncols {SIZE}\nnrows {SIZE}\nxllcorner 0\nyllcorner 0\ncellsize 30\nNODATA_value -9999\n"
    + "\n".join(rows)
    + "\n"
)
print("Sample folder", out, flush=True)
script = Path(__file__).resolve().parents[1] / "scripts" / "flood.py"
subprocess.run(
    [sys.executable, str(script), str(grid), "--seed", SEED, "--rise", RISES]
    + ["--reach", "153,74", "--out", str(out)],
    check=True,
)
