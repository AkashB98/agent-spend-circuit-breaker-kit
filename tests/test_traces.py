import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from traces import generate_all, validate_bundle, validate_trace  # noqa: E402


class TestTraces(unittest.TestCase):
    def test_generation_is_deterministic(self):
        self.assertEqual(generate_all(), generate_all())

    def test_bundle_shapes(self):
        normal_bundle, runaway_bundle, burst, runaway = generate_all()
        self.assertEqual(len(normal_bundle["traces"]), 5)  # 4 normal + burst
        self.assertEqual(len(runaway_bundle["traces"]), 2)
        self.assertEqual(runaway["runaway_start_index"], 5)
        self.assertEqual(len(runaway["events"]), 125)

    def test_runaway_loop_shape(self):
        _, _, _, runaway = generate_all()
        loop = runaway["events"][5:]
        self.assertTrue(all(e["cost_usd"] == 0.25 for e in loop))
        self.assertTrue(all(e["tool"] == "image_gen" for e in loop))
        self.assertEqual([e["t"] for e in loop[:3]], [60.0, 61.0, 62.0])

    def test_burst_is_brief_and_bounded(self):
        _, _, burst, _ = generate_all()
        fanout = [e for e in burst["events"] if 120.0 <= e["t"] < 122.0]
        self.assertEqual(len(fanout), 20)
        self.assertEqual(sum(e["cost_usd"] for e in fanout), 4.0)

    def test_validation_rejects_bad_traces(self):
        for bad in ({}, {"trace_id": "x", "events": []},
                    {"trace_id": "x", "events": [
                        {"t": 2, "tool": "a", "cost_usd": 0.1},
                        {"t": 1, "tool": "a", "cost_usd": 0.1}]},
                    {"trace_id": "x", "events": [
                        {"t": 0, "tool": "a", "cost_usd": -0.1}]}):
            with self.assertRaises(ValueError):
                validate_trace(bad)
        with self.assertRaises(ValueError):
            validate_bundle({"traces": []})


if __name__ == "__main__":
    unittest.main()
