"""Seeded, deterministic trace generation and trace validation.

Every trace is synthetic: fictional tools, invented per-call costs, no
real usage or billing data. Generation uses a fixed seed and integer /
rounded arithmetic only, so the committed fixtures regenerate exactly.
"""
import json
import random

SEED = 20261218
TOOLS = ("web_search", "code_exec", "doc_read", "image_gen", "sql_query")


def _ev(t, tool, cost):
    return {"t": round(float(t), 2), "tool": tool, "cost_usd": round(float(cost), 2)}


def normal_trace(trace_id, rng):
    """A healthy run: spaced-out calls, modest costs, ~5 minutes long."""
    events = []
    t = 0.0
    for _ in range(20):
        tool = TOOLS[rng.randrange(len(TOOLS))]
        cost = rng.choice((0.05, 0.08, 0.10, 0.12, 0.15, 0.18, 0.22, 0.28))
        events.append(_ev(t, tool, cost))
        t += rng.choice((11.0, 13.0, 15.0, 17.0, 19.0))
    return {"trace_id": trace_id, "label": "normal", "events": events}


def burst_trace():
    """The hard negative control: a legitimate parallel fan-out.

    Twenty costly calls land inside 1.5 seconds (a bounded parallel
    fan-out), then the run goes back to a calm, spaced-out pattern.
    Instantaneous spend is high; sustained spend is not.
    """
    events = [_ev(0, "doc_read", 0.12), _ev(14, "web_search", 0.18),
              _ev(29, "sql_query", 0.10), _ev(45, "doc_read", 0.15),
              _ev(60, "web_search", 0.20)]
    for i in range(20):
        events.append(_ev(120.0 + (i % 4) * 0.5, "image_gen", 0.20))
    t = 140.0
    for tool, cost in (("doc_read", 0.12), ("web_search", 0.15),
                       ("sql_query", 0.10), ("code_exec", 0.22),
                       ("doc_read", 0.08), ("web_search", 0.18)):
        events.append(_ev(t, tool, cost))
        t += 16.0
    events.sort(key=lambda e: e["t"])
    return {"trace_id": "burst-1", "label": "burst", "events": events}


def runaway_trace():
    """A runaway loop: a calm prefix, then the same costly tool called
    once a second, indefinitely. ``runaway_start_index`` marks where the
    loop begins, so detection lag can be measured in dollars."""
    prefix = [_ev(0, "doc_read", 0.12), _ev(12, "web_search", 0.18),
              _ev(24, "sql_query", 0.10), _ev(36, "doc_read", 0.22),
              _ev(48, "web_search", 0.15)]
    events = list(prefix)
    for i in range(120):
        events.append(_ev(60.0 + i, "image_gen", 0.25))
    return {"trace_id": "runaway-1", "label": "runaway",
            "runaway_start_index": len(prefix), "events": events}


def generate_all():
    """Return (normal_bundle, runaway_bundle, burst, runaway)."""
    rng = random.Random(SEED)
    normals = [normal_trace(f"normal-{k + 1}", rng) for k in range(4)]
    burst = burst_trace()
    runaway = runaway_trace()
    normal_bundle = {"bundle_id": "normal-bundle",
                     "traces": normals + [burst]}
    runaway_bundle = {"bundle_id": "runaway-bundle",
                      "traces": [normals[0], runaway]}
    return normal_bundle, runaway_bundle, burst, runaway


def validate_trace(trace):
    if not isinstance(trace, dict) or "trace_id" not in trace:
        raise ValueError("trace must be an object with trace_id")
    events = trace.get("events")
    if not isinstance(events, list) or not events:
        raise ValueError("trace events must be a non-empty list")
    prev = None
    for ev in events:
        if not isinstance(ev, dict) or set(ev) < {"t", "tool", "cost_usd"}:
            raise ValueError("each event needs t, tool, cost_usd")
        if float(ev["cost_usd"]) < 0:
            raise ValueError("event cost_usd must be non-negative")
        if prev is not None and float(ev["t"]) < prev:
            raise ValueError("event timestamps must be non-decreasing")
        prev = float(ev["t"])
    start = trace.get("runaway_start_index")
    if start is not None and not (0 <= int(start) < len(events)):
        raise ValueError("runaway_start_index out of range")
    return trace


def validate_bundle(bundle):
    if not isinstance(bundle, dict) or not isinstance(bundle.get("traces"), list) \
            or not bundle["traces"]:
        raise ValueError("bundle must be an object with a non-empty traces list")
    for trace in bundle["traces"]:
        validate_trace(trace)
    return bundle


def load_any(path):
    """Load a file holding either a single trace or a bundle of traces."""
    with open(path) as fh:
        data = json.load(fh)
    if isinstance(data, dict) and "traces" in data:
        return validate_bundle(data)["traces"]
    return [validate_trace(data)]


def load_trace_file(path):
    with open(path) as fh:
        return validate_trace(json.load(fh))
