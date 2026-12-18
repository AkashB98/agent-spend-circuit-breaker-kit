import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from sweep import run_sweep  # noqa: E402
from traces import generate_all  # noqa: E402


class TestSweep(unittest.TestCase):
    def setUp(self):
        normal_bundle, _, self.burst, self.runaway = generate_all()
        self.normals = [t for t in normal_bundle["traces"]
                        if t["label"] == "normal"]
        self.rows = run_sweep(self.normals, self.burst, self.runaway)

    def test_grid_shape(self):
        self.assertEqual(len(self.rows), 9)

    def test_no_false_trips_anywhere(self):
        self.assertTrue(all(r["false_trips"] == 0 for r in self.rows))
        self.assertTrue(all(r["false_trip_rate"] == 0.0 for r in self.rows))

    def test_burst_never_trips(self):
        self.assertTrue(all(not r["burst_tripped"] for r in self.rows))

    def test_default_setting_pinned(self):
        row = [r for r in self.rows if r["window_seconds"] == 30.0
               and r["threshold_usd"] == 3.0][0]
        self.assertTrue(row["tripped"])
        self.assertEqual(row["overspend_before_trip_usd"], 5.0)

    def test_narrow_window_high_threshold_misses(self):
        row = [r for r in self.rows if r["window_seconds"] == 10.0
               and r["threshold_usd"] == 3.0][0]
        self.assertFalse(row["tripped"])
        self.assertEqual(row["overspend_before_trip_usd"], 30.0)

    def test_tripped_overspend_range(self):
        tripped = [r["overspend_before_trip_usd"] for r in self.rows
                   if r["tripped"]]
        self.assertEqual((min(tripped), max(tripped)), (3.0, 8.25))


if __name__ == "__main__":
    unittest.main()
