import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from breaker import BreakerConfig, evaluate_trace, to_cents  # noqa: E402
from traces import burst_trace, normal_trace, runaway_trace  # noqa: E402
import random  # noqa: E402


class TestBreaker(unittest.TestCase):
    def setUp(self):
        self.cfg = BreakerConfig()
        self.runaway = runaway_trace()
        self.burst = burst_trace()
        self.normal = normal_trace("n", random.Random(7))

    def test_runaway_trips_at_pinned_index(self):
        r = evaluate_trace(self.runaway, self.cfg)
        self.assertTrue(r["tripped"])
        self.assertEqual(r["trip_index"], 24)
        self.assertEqual(r["overspend_before_trip_usd"], 5.0)

    def test_burst_does_not_trip(self):
        self.assertFalse(evaluate_trace(self.burst, self.cfg)["tripped"])

    def test_normal_does_not_trip(self):
        self.assertFalse(evaluate_trace(self.normal, self.cfg)["tripped"])

    def test_audit_log_shape_and_trip_entry(self):
        r = evaluate_trace(self.runaway, self.cfg)
        self.assertEqual(len(r["audit_log"]), 25)  # stops at the trip event
        last = r["audit_log"][-1]
        self.assertEqual(last["decision"], "trip")
        self.assertEqual(last["index"], 24)
        for entry in r["audit_log"]:
            self.assertEqual(set(entry), {"index", "t", "tool", "cost_usd",
                                          "cumulative_usd", "window_spend_usd",
                                          "recent_spend_usd", "threshold_usd",
                                          "decision"})
            self.assertIn(entry["decision"],
                          ("allow", "watch", "trip", "tripped"))

    def test_watch_precedes_trip(self):
        r = evaluate_trace(self.runaway, self.cfg)
        decisions = [a["decision"] for a in r["audit_log"]]
        self.assertIn("watch", decisions)
        self.assertLess(decisions.index("watch"), decisions.index("trip"))

    def test_baselines_are_independent_counters(self):
        r = evaluate_trace(self.runaway, self.cfg)
        self.assertEqual(r["baselines"]["per_run_cap_trip_index"], 41)
        self.assertEqual(r["baselines"]["per_tool_cap_trip_index"], 25)
        # The velocity breaker trips before the per-run cap baseline.
        self.assertLess(r["trip_index"],
                        r["baselines"]["per_run_cap_trip_index"])

    def test_baselines_do_not_trip_normal(self):
        r = evaluate_trace(self.normal, self.cfg)
        self.assertIsNone(r["baselines"]["per_run_cap_trip_index"])

    def test_brief_burst_below_sustained_never_trips(self):
        # High spend for only 2 seconds, then silence: no trip, by design.
        trace = {"trace_id": "x", "label": "burst", "events": [
            {"t": float(i) * 0.1, "tool": "image_gen", "cost_usd": 0.50}
            for i in range(20)]}
        self.assertFalse(evaluate_trace(trace, self.cfg)["tripped"])

    def test_gap_resets_watch(self):
        # Two hot clusters separated by a long gap: neither is sustained.
        events = []
        for base in (0.0, 100.0):
            for i in range(14):
                events.append({"t": base + i, "tool": "image_gen",
                               "cost_usd": 0.25})
        trace = {"trace_id": "g", "label": "burst", "events": events}
        cfg = BreakerConfig(sustained_seconds=30.0)
        self.assertFalse(evaluate_trace(trace, cfg)["tripped"])

    def test_config_validation(self):
        for bad in ({"window_seconds": 0}, {"threshold_usd": -1},
                    {"recent_window_seconds": 99.0},
                    {"nope": 1.0}):
            with self.assertRaises(ValueError):
                BreakerConfig.from_dict(bad)

    def test_cents_are_exact(self):
        self.assertEqual(to_cents(0.1) + to_cents(0.2), to_cents(0.3))

    def test_determinism(self):
        self.assertEqual(evaluate_trace(self.runaway, self.cfg),
                         evaluate_trace(self.runaway, self.cfg))


if __name__ == "__main__":
    unittest.main()
