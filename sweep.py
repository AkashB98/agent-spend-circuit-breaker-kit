"""Settings sweep: detection lag vs false trips, per (window, threshold).

For each setting, the sweep replays the seeded runaway trace, the normal
traces, and the burst control, and records:

* ``overspend_before_trip_usd`` -- dollars the runaway spent between the
  loop starting and the breaker tripping (the headline metric). If the
  setting never trips, this is the runaway's full post-start spend and
  ``tripped`` is false: the setting missed the runaway entirely.
* ``false_trips`` / ``normal_traces`` -- how many healthy traces tripped.
* ``burst_tripped`` -- whether the legitimate fan-out tripped (must not).
"""
from breaker import BreakerConfig, evaluate_trace

SWEEP_WINDOWS = (10.0, 30.0, 60.0)
SWEEP_THRESHOLDS = (1.5, 3.0, 6.0)


def run_sweep(normal_traces, burst, runaway,
              windows=SWEEP_WINDOWS, thresholds=SWEEP_THRESHOLDS):
    rows = []
    for window in windows:
        for threshold in thresholds:
            cfg = BreakerConfig(window_seconds=window,
                                threshold_usd=threshold)
            r = evaluate_trace(runaway, cfg)
            false_trips = sum(1 for t in normal_traces
                              if evaluate_trace(t, cfg)["tripped"])
            rows.append({
                "window_seconds": window,
                "threshold_usd": threshold,
                "tripped": r["tripped"],
                "trip_index": r["trip_index"],
                "overspend_before_trip_usd": r["overspend_before_trip_usd"],
                "false_trips": false_trips,
                "normal_traces": len(normal_traces),
                "false_trip_rate": round(false_trips / len(normal_traces), 4)
                if normal_traces else 0.0,
                "burst_tripped": evaluate_trace(burst, cfg)["tripped"],
            })
    return rows


def format_sweep(rows):
    lines = [f"{'window_s':>9}{'threshold':>11}{'tripped':>9}"
             f"{'overspend_$':>13}{'false_trips':>13}{'burst':>8}"]
    for r in rows:
        lines.append(
            f"{r['window_seconds']:>9}{r['threshold_usd']:>11}"
            f"{str(r['tripped']):>9}"
            f"{r['overspend_before_trip_usd']:>13}"
            f"{r['false_trips']:>7}/{r['normal_traces']:<5}"
            f"{str(r['burst_tripped']):>8}")
    return "\n".join(lines)
