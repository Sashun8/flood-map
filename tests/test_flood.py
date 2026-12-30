import csv
import io
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from array import array
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flood

# River on the left, a ridge of 5 m with one 3 m gap, a hollow on the right.
ROWS = [
    [0, 1, 5, 2, 1],
    [0, 1, 3, 2, 1],
    [0, 1, 5, 2, 1],
]


def grid(rows, cell=10.0):
    data = array("d", [v for row in rows for v in row])
    return flood.Grid(len(rows[0]), len(rows), cell, data)


def asc(rows, cell="10", gap="-9999", drop=None):
    head = [
        f"ncols {len(rows[0])}",
        f"nrows {len(rows)}",
        "xllcorner 0",
        "yllcorner 0",
        f"cellsize {cell}",
        f"NODATA_value {gap}",
    ]
    head = [h for h in head if not drop or not h.startswith(drop)]
    return "\n".join(head + [" ".join(map(str, r)) for r in rows]) + "\n"


def pixels(path):
    """Decode a PNG written with filter 0 into (width, height, rows)."""
    raw = path.read_bytes()
    at, body = 8, b""
    while at < len(raw):
        size, kind = struct.unpack(">I4s", raw[at : at + 8])
        part = raw[at + 8 : at + 8 + size]
        assert (
            zlib.crc32(kind + part) == struct.unpack(">I", raw[at + 8 + size :][:4])[0]
        )
        if kind == b"IHDR":
            w, h = struct.unpack(">II", part[:8])
        if kind == b"IDAT":
            body += part
        at += size + 12
    flat = zlib.decompress(body)
    step = w * 3 + 1
    return w, h, [flat[y * step + 1 : (y + 1) * step] for y in range(h)]


class Water(unittest.TestCase):
    def test_ridge_holds_until_the_gap(self):
        g = grid(ROWS)
        self.assertEqual(sum(flood.connected(g, (0, 0), 2)), 6)
        self.assertEqual(sum(flood.bathtub(g, 2)), 12)
        self.assertEqual(sum(flood.connected(g, (0, 0), 3)), 13)

    def test_no_diagonal_leaks(self):
        g = grid([[0, 9], [9, 0]])
        self.assertEqual(sum(flood.connected(g, (0, 0), 1)), 1)

    def test_no_wrap_between_rows(self):
        g = grid([[9, 9, 0], [0, 9, 9]])
        self.assertEqual(sum(flood.connected(g, (2, 0), 1)), 1)

    def test_first_rise_is_the_lowest_pass(self):
        g = grid(ROWS)
        self.assertEqual(flood.first_rise(g, (0, 0), 0, (4, 0)), 3)
        self.assertEqual(flood.first_rise(g, (0, 0), 0, (1, 0)), 1)

    def test_first_rise_agrees_with_the_flood(self):
        g = grid(ROWS)
        for i in range(len(g.data)):
            spot = i % g.width, i // g.width
            need = flood.first_rise(g, (0, 0), 0, spot)
            self.assertTrue(flood.connected(g, (0, 0), need)[i])
            if need:
                self.assertFalse(flood.connected(g, (0, 0), need - 0.01)[i])

    def test_missing_data_blocks_water(self):
        g = grid([[0, flood.DRY, 0]])
        self.assertEqual(sum(flood.connected(g, (0, 0), 1e9)), 1)
        self.assertIsNone(flood.first_rise(g, (0, 0), 0, (2, 0)))

    def test_seed_snaps_to_close_water_only(self):
        near = grid([[9, 9, 0]])
        far = grid([[9] * 20 + [0]])
        self.assertEqual(sum(flood.connected(near, (0, 0), 1)), 1)
        self.assertEqual(sum(flood.connected(far, (0, 0), 1)), 0)


class Files(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "g.asc"

    def go(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            flood.main([str(self.path), *args])
        return out.getvalue()

    def test_load(self):
        self.path.write_text(asc([[1, -9999], [2.5, 3]]))
        g = flood.load(self.path)
        self.assertEqual((g.width, g.height, g.cell), (2, 2, 10))
        self.assertEqual(list(g.data), [1, flood.DRY, 2.5, 3])
        self.assertEqual(flood.lowest(g), (0, 0))

    def test_bad_grids(self):
        cases = [
            asc(ROWS, drop="ncols"),
            asc(ROWS).rsplit(" ", 1)[0],
            asc(ROWS, cell="0.0003"),
            asc([[-9999, -9999]]),
            asc([[1, "x"]]),
        ]
        for text in cases:
            self.path.write_text(text)
            with self.assertRaises(flood.GridError):
                flood.load(self.path)
        self.path.write_text(asc(ROWS, cell="0.0003"))
        self.assertEqual(flood.load(self.path, 30).cell, 30)

    def test_table_and_maps(self):
        self.path.write_text(asc(ROWS, cell="100"))
        out = self.root / "maps"
        text = self.go("--rise", "2,3", "--reach", "4,0", "--out", str(out))
        self.assertIn("first floods at a rise of 3.0 m", text)
        with open(out / "flood.csv", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["flooded_km2"] for r in rows], ["0.0600", "0.1300"])
        self.assertEqual([r["cut_off_km2"] for r in rows], ["0.0600", "0.0000"])
        w, h, image = pixels(out / "rise-2.png")
        self.assertEqual((w, h), (720, 432))
        river, hollow = image[0][:3], image[0][-3:]
        self.assertGreater(river[2], river[0])  # blue
        self.assertGreater(hollow[0], hollow[2])  # orange

    def test_bad_arguments(self):
        self.path.write_text(asc(ROWS))
        for args in (
            ["--rise", "-1"],
            ["--rise", "x"],
            ["--rise", "1", "--seed", "9,9"],
        ):
            with self.assertRaises(SystemExit):
                self.go(*args)

    def test_demo(self):
        demo = Path(__file__).resolve().parents[1] / "examples" / "demo.py"
        done = subprocess.run(
            [sys.executable, "-B", str(demo), str(self.root / "demo")],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("first floods at a rise of", done.stdout)
        self.assertEqual(len(list((self.root / "demo").glob("rise-*.png"))), 5)


if __name__ == "__main__":
    unittest.main()
