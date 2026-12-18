# agent-spend-circuit-breaker-kit

**A runtime circuit breaker that stops a runaway AI agent mid-run by watching its spend *velocity* — and measures, in dollars, how much money leaks between the moment the runaway starts and the moment the breaker trips.**

An **agent run** — one task executed by an AI agent as a stream of tool calls — can loop: the same costly call, once a second, indefinitely. A total-spend cap eventually stops it, but only after the cap is spent. This kit enforces spend *while the run unfolds*, event by event: a **velocity breaker** — a guard that trips when the spend *rate* over a sliding window stays too high for too long — cuts the run early, and the kit's headline metric is the **detection lag in dollars**: the overspend between the runaway starting and the breaker tripping, swept across window/threshold settings against the false-trip rate on healthy traces.

> **Synthetic data only.** Every trace, tool, and price in this project is fictional (tools `web_search` / `code_exec` / `doc_read` / `image_gen` / `sql_query` with invented per-call costs). No real usage, customer, or billing data is used anywhere. This is a personal open-source project built to develop runtime agent-reliability skills; it is not production enforcement experience.

Stdlib-only Python. Zero network, zero API keys, zero external dependencies.

## How this differs from `eval-cost-budget-gate`

That kit works **before anything runs**: it prices an eval suite's manifest up front and gates a merge on the estimated cost regression. This kit works **while a run is running**: it consumes a live stream of trace events (tool calls with per-call costs and timestamps) and makes an allow / watch / trip decision on each event as it arrives, stopping the run mid-flight. Pre-run estimation cannot catch a loop that only exists at runtime; runtime enforcement cannot tell you what a change will cost before you ship it. The two are complements, not substitutes.

## Headline numbers (seeded, pinned by golden evals)

Default setting: 30 s sliding window, $3.00 window threshold, hot condition must hold continuously for 8 s (see "How the breaker works").

| Measure | Result |
|---|---|
| Runaway trace: overspend before trip (default setting) | **$5.00** — breaker trips at event 24 of 125 |
| Sweep (9 settings): overspend range where the breaker trips | **$3.00 – $8.25** |
| Sweep: settings that miss the runaway entirely | 2 of 9 (10 s window at $3.00 / $6.00 thresholds — the runaway then spends its full $30.00 post-start total) |
| False trips on normal traces | **0 / 4 at every sweep setting (false-trip rate 0.0)** |
| Burst control (legitimate parallel fan-out) | **Never trips** at any sweep setting |
| Baselines on the runaway (counters only) | per-run $10 cap trips at event 41; per-tool $5 cap trips at event 25 — the velocity breaker (event 24) beats both |

## The seeded traces

| Trace | Shape | Expected |
|---|---|---|
| `runaway-1` | Calm 5-event prefix, then `image_gen` at $0.25 once a second for 120 events (`runaway_start_index` = 5) | Must trip |
| `normal-1` … `normal-4` | 20 spaced-out calls each (~11–19 s apart, $0.05–$0.28 per call) over ~5 minutes | Must not trip |
| `burst-1` | A legitimate parallel fan-out: 20 `image_gen` calls × $0.20 = **$4.00 inside 1.5 s**, bracketed by calm, spaced-out calls; $5.60 total | Must **not** trip — the hard negative control |

The burst is the design's hard case: its instantaneous spend exceeds the $3.00 threshold, so a naive rate breaker kills a healthy run. This breaker survives it because tripping requires the hot condition to be *sustained* (below) — the fan-out is brief and bounded, so it never stays hot long enough.

## How the breaker works

Each arriving event is evaluated in order. The breaker is **hot** on an event when both hold:

| Condition | Meaning |
|---|---|
| Window spend > threshold | Spend inside the sliding `window_seconds` window exceeds `threshold_usd` |
| Recent spend > recent floor | Spend inside the last `recent_window_seconds` (5 s) exceeds a pro-rated floor (`max(threshold × 5/window, threshold × 0.2)`) — a burst that has already ended is not "ongoing" spend |

A run **trips** only when the hot condition holds continuously for `sustained_seconds` (8 s) of event time, with no inter-event gap longer than `max_gap_seconds` (10 s) — a long gap resets the watch, because sustained means continuous. The first hot event is logged as `watch`; the event that completes the sustained period is logged as `trip`, and the run stops there (later events never execute).

**The trade-off, stated plainly:** the sustained-rate requirement is what spares the burst trace, and it is also what creates detection lag — a real runaway spends money during the watch period. That is exactly why the headline metric is overspend-before-trip rather than a binary tripped / not-tripped: at the default setting the lag costs $5.00; tightening the threshold to $1.50 in a 60 s window cuts it to $3.00; a too-narrow 10 s window at $3.00 never accumulates enough window spend to trip at all and leaks the full $30.00. The sweep table is the tool for choosing where on that curve to sit.

**Baselines, labelled as baselines:** a per-run total cap ($10.00) and a per-tool cap ($5.00) are evaluated as simple counters over the full trace, independently of the breaker, purely so their trip points can be compared with the velocity breaker's. They are not the headline mechanism, and there is deliberately **no half-open / reset state machine** — once tripped, a run stays tripped; recovery policy belongs to the caller.

**Audit log:** every event the breaker sees produces one entry — `{index, t, tool, cost_usd, cumulative_usd, window_spend_usd, recent_spend_usd, threshold_usd, decision}` — and `report` reproduces the full log, so every decision can be re-derived by hand from the trace.

**Money is integer cents internally**, so all totals, sweep rows, and eval reports are exact and byte-stable across runs.

## Quickstart

```bash
# 1. Regenerate the seeded fixtures (deterministic; committed copies match)
python3 cli.py generate

# 2. Full audit-log report for the runaway trace
python3 cli.py report --input fixtures/runaway_trace.json

# 3. The settings sweep (overspend vs false trips, 9 settings)
python3 cli.py sweep

# 4. The gate: exit 0 = nothing tripped, 1 = a trace tripped, 2 = IO/data error
python3 cli.py check --input fixtures/normal_bundle.json
echo $?   # 0 — normal traces and the burst control all pass
python3 cli.py check --input fixtures/runaway_bundle.json
echo $?   # 1 — the runaway trips, by design

# 5. One-command end-to-end demo (report -> checks -> sweep -> serve)
python3 demo.py        # or: python3 cli.py demo

# 6. Tiny localhost API: POST /evaluate, GET /health on 127.0.0.1
python3 cli.py serve --port 8765
curl -s localhost:8765/health
curl -s -X POST localhost:8765/evaluate -H 'Content-Type: application/json' \
  -d '{"trace": {...}, "config": {...}}'
```

Config (`fixtures/config.sample.json` holds the defaults): `window_seconds`, `threshold_usd`, `sustained_seconds`, `recent_window_seconds`, `max_gap_seconds`, plus the two baseline caps `per_run_cap_usd` / `per_tool_cap_usd`. All must be positive; unknown fields are rejected; `recent_window_seconds` must not exceed `window_seconds`.

## Architecture

| Module | Job |
|---|---|
| `breaker.py` | `BreakerConfig` (validated dataclass) + the velocity breaker: sliding/recent windows, sustained-hot watch, trip decision, integer-cent accounting, independent baseline counters, per-event audit log |
| `traces.py` | Seeded deterministic generation of the runaway / normal / burst traces and bundles; trace and bundle validation (non-decreasing timestamps, non-negative costs) |
| `sweep.py` | The 3 × 3 window/threshold sweep: per setting, runaway overspend-before-trip, false trips on normal traces, burst outcome |
| `cli.py` | `generate` / `report` / `sweep` / `check` (exit 0/1/2) / `demo` / `serve` (stdlib `http.server` on 127.0.0.1: `POST /evaluate`, `GET /health`) |
| `demo.py` | End-to-end asserts: runaway trips at the pinned event, normal bundle exits 0, runaway bundle exits 1, sweep is false-trip-free, live serve round-trip matches local evaluate exactly |
| `fixtures/` | `runaway_trace.json`, `burst_trace.json`, `normal_bundle.json` (4 normal + burst), `runaway_bundle.json` (1 normal + runaway), `config.sample.json` |

## Evals

`python3 evals/run_evals.py` → **12/12 golden evals**, report committed at `evals/eval_report.json` (md5 `5658444769693e9ebd802e5bc1e71c71`, byte-identical across 3 verified runs):

- **E1** runaway trips at the default setting, at event 24
- **E2** headline overspend pinned at $5.00
- **E3** all 4 normal traces pass untripped
- **E4** burst control does not trip, even though its total spend ($5.60) exceeds the window threshold
- **E5** audit log complete: 25 entries (the run stops at the trip), a `watch` precedes the `trip`, window spend pinned at the first watch event
- **E6** baselines pinned (per-run cap at event 41, per-tool cap at event 25) and the velocity breaker trips before the per-run cap
- **E7** sweep shape and safety: 9 settings, zero false trips, burst never trips
- **E8** sweep overspend range pinned ($3.00–$8.25 across tripping settings; exactly 2 settings miss)
- **E9** fixtures regenerate exactly from the seed
- **E10** config validation (non-positive and unknown fields raise)
- **E11** CLI `check` exit codes 0 / 1 / 2
- **E12** determinism (repeat evaluate + sweep are identical)

Unit tests: `python3 -m unittest discover -s tests` → **30 hermetic tests**, covering the pinned trip point, the burst and gap-reset negative controls, baseline independence, audit-log shape, trace validation, fixture regeneration byte-stability, CLI exit codes, and a live serve round-trip compared against local results.

## Development loop — what the checks actually caught

1. **A burst that ends can still look hot 15 seconds later.** The first hot-condition draft used window spend alone: after the fan-out ended, the burst's $4.00 sat inside the 30 s window while the run returned to calm calls, so a later healthy event inherited a stale "hot" reading. The recent-window floor fixes the semantics — hot must mean *still spending now*, not *spent recently* — and the gap reset makes "sustained" require continuous activity rather than two clusters with a silence between them. Both rules are pinned by dedicated negative-control tests, not just by the burst fixture passing.
2. **Baselines must be scored over the full trace.** The first implementation scored the cap counters only up to the breaker's trip, which made the per-run cap look like it "never trips" — an artifact of the run already being stopped, not a property of the cap. Scoring the counters independently over the full trace gives the honest comparison: the $10 cap does trip, at event 41, after $10.02 of spend; the velocity breaker's whole point is that it trips at event 24, after $5.77.

## Scope and honest limits

- **Synthetic traces, invented prices.** The seeded traces are hand-shaped patterns (a 1 Hz loop, spaced healthy calls, a 1.5 s fan-out) with invented per-call costs, so the project runs offline and every number is reproducible. A production breaker consumes a real event stream and real prices; the windowing, sustained-rate, and audit semantics are the real content.
- **One runaway shape.** The planted loop is steady-rate. Bursty-adversarial runaways (spend just under the threshold forever) defeat any pure velocity rule — that is what the baseline caps are for, and the kit says so rather than claiming the velocity breaker is sufficient alone.
- **Trip is terminal.** There is no half-open probe or automatic reset by design; whether a tripped run may resume, and under what budget, is a caller policy decision this kit deliberately does not make.
- **Timestamps are trusted.** The breaker reads the `t` each event carries; it does not clock anything itself, so a stream that lies about time lies to the breaker.

## License

MIT — see LICENSE.
