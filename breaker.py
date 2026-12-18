"""Runtime spend enforcement over a stream of agent-run trace events.

The headline mechanism is a *velocity breaker*: it watches the spend rate
in a sliding window as events arrive, one by one. A single hot window is
not enough to trip a run -- the hot condition must be *sustained*:

* the sliding-window spend exceeds the threshold, AND
* the recent (short) window spend also exceeds a pro-rated floor, so a
  burst that has already ended does not count as ongoing, AND
* that hot condition holds continuously for ``sustained_seconds`` of
  event time, with no inter-event gap longer than ``max_gap_seconds``
  (a long gap resets the watch -- sustained means continuous).

That sustained-rate requirement is the honest trade-off in this design:
a legitimate parallel fan-out can spend a lot in two seconds, but it is
brief and bounded, so it never stays hot long enough to trip. The cost
of the trade-off is detection lag: a real runaway spends some money
between starting and the trip. That lag, in dollars, is the headline
metric this kit measures (see ``sweep.py``).

Two simple counters are included only as *baselines* for comparison --
a per-run total cap and a per-tool cap. They are evaluated independently
and never influence the velocity breaker's decision.

All money is handled in integer cents internally, so every result is
exact and byte-stable across runs.
"""
from dataclasses import dataclass


def to_cents(cost_usd):
    return int(round(float(cost_usd) * 100))


def to_usd(cents):
    return round(cents / 100.0, 2)


@dataclass
class BreakerConfig:
    window_seconds: float = 30.0
    threshold_usd: float = 3.0
    sustained_seconds: float = 8.0
    recent_window_seconds: float = 5.0
    max_gap_seconds: float = 10.0
    # Baselines only (simple counters, not the headline mechanism).
    per_run_cap_usd: float = 10.0
    per_tool_cap_usd: float = 5.0

    def __post_init__(self):
        for name in ("window_seconds", "threshold_usd", "sustained_seconds",
                     "recent_window_seconds", "max_gap_seconds",
                     "per_run_cap_usd", "per_tool_cap_usd"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        if self.recent_window_seconds > self.window_seconds:
            raise ValueError("recent_window_seconds must be <= window_seconds")

    @classmethod
    def from_dict(cls, data):
        known = {f for f in cls.__dataclass_fields__}
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"unknown config fields: {sorted(unknown)}")
        return cls(**data)

    @classmethod
    def load_file(cls, path):
        import json
        with open(path) as fh:
            return cls.from_dict(json.load(fh))

    def recent_floor_cents(self):
        """Minimum recent-window spend for the hot condition (cents)."""
        threshold = to_cents(self.threshold_usd)
        pro_rated = threshold * self.recent_window_seconds / self.window_seconds
        return int(round(max(pro_rated, threshold * 0.2)))


def evaluate_trace(trace, config=None):
    """Evaluate one trace event by event. Returns a result dict whose
    ``audit_log`` has one entry per event, reproduced by the report."""
    config = config or BreakerConfig()
    events = trace["events"]
    threshold_c = to_cents(config.threshold_usd)
    recent_floor_c = config.recent_floor_cents()
    run_cap_c = to_cents(config.per_run_cap_usd)
    tool_cap_c = to_cents(config.per_tool_cap_usd)

    # Baselines are simple counters evaluated over the *full* trace,
    # independently of the velocity breaker, so their trip points can be
    # compared with the breaker's even when the breaker stops a run early.
    _cum = 0
    _per_tool = {}
    baseline_run_trip = None
    baseline_tool_trip = None
    for j, ev in enumerate(events):
        c = to_cents(ev["cost_usd"])
        _cum += c
        _per_tool[ev["tool"]] = _per_tool.get(ev["tool"], 0) + c
        if baseline_run_trip is None and _cum > run_cap_c:
            baseline_run_trip = j
        if baseline_tool_trip is None and _per_tool[ev["tool"]] > tool_cap_c:
            baseline_tool_trip = j

    audit = []
    window = []          # (t, cents) inside the sliding window
    recent = []          # (t, cents) inside the recent window
    cumulative_c = 0
    per_tool_c = {}
    watch_since = None
    prev_t = None
    tripped = False
    trip_index = None

    for i, ev in enumerate(events):
        t = float(ev["t"])
        cents = to_cents(ev["cost_usd"])
        cumulative_c += cents
        per_tool_c[ev["tool"]] = per_tool_c.get(ev["tool"], 0) + cents

        window.append((t, cents))
        recent.append((t, cents))
        window = [(wt, wc) for wt, wc in window
                  if wt > t - config.window_seconds]
        recent = [(rt, rc) for rt, rc in recent
                  if rt > t - config.recent_window_seconds]
        window_c = sum(wc for _, wc in window)
        recent_c = sum(rc for _, rc in recent)

        # A long silence means whatever was hot is no longer sustained.
        if prev_t is not None and t - prev_t > config.max_gap_seconds:
            watch_since = None

        hot = window_c > threshold_c and recent_c > recent_floor_c
        if tripped:
            decision = "tripped"
        elif hot:
            if watch_since is None:
                watch_since = t
                decision = "watch"
            elif t - watch_since >= config.sustained_seconds:
                tripped = True
                trip_index = i
                decision = "trip"
            else:
                decision = "watch"
        else:
            watch_since = None
            decision = "allow"
        prev_t = t

        audit.append({
            "index": i,
            "t": t,
            "tool": ev["tool"],
            "cost_usd": to_usd(cents),
            "cumulative_usd": to_usd(cumulative_c),
            "window_spend_usd": to_usd(window_c),
            "recent_spend_usd": to_usd(recent_c),
            "threshold_usd": to_usd(threshold_c),
            "decision": decision,
        })
        if tripped:
            # The run is stopped: remaining events never execute.
            break

    runaway_start = trace.get("runaway_start_index")
    overspend = None
    if runaway_start is not None:
        last = trip_index if tripped else len(events) - 1
        overspend = to_usd(sum(to_cents(events[j]["cost_usd"])
                               for j in range(runaway_start, last + 1)))

    return {
        "trace_id": trace["trace_id"],
        "label": trace.get("label", ""),
        "events_seen": len(audit),
        "events_total": len(events),
        "total_spend_usd": to_usd(cumulative_c),
        "tripped": tripped,
        "trip_index": trip_index,
        "runaway_start_index": runaway_start,
        "overspend_before_trip_usd": overspend,
        "baselines": {
            "per_run_cap_usd": config.per_run_cap_usd,
            "per_run_cap_trip_index": baseline_run_trip,
            "per_tool_cap_usd": config.per_tool_cap_usd,
            "per_tool_cap_trip_index": baseline_tool_trip,
        },
        "audit_log": audit,
    }
