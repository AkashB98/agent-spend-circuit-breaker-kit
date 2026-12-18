"""CLI: generate / report / check / demo / serve.

Exit codes for ``check``:
    0  no trace in the input tripped the velocity breaker
    1  at least one trace tripped (by design, the seeded runaway bundle
       exits 1; the seeded normal bundle, burst included, exits 0)
    2  IO or data error (missing file, invalid JSON, bad trace/config)
"""
import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from breaker import BreakerConfig, evaluate_trace
from sweep import format_sweep, run_sweep
from traces import generate_all, load_any, load_trace_file

ROOT = Path(__file__).parent
FIX = ROOT / "fixtures"


def _config(args):
    if getattr(args, "config", None):
        return BreakerConfig.load_file(args.config)
    return BreakerConfig()


def cmd_generate(args):
    normal_bundle, runaway_bundle, burst, runaway = generate_all()
    FIX.mkdir(exist_ok=True)
    (FIX / "normal_bundle.json").write_text(
        json.dumps(normal_bundle, indent=2, sort_keys=True) + "\n")
    (FIX / "runaway_bundle.json").write_text(
        json.dumps(runaway_bundle, indent=2, sort_keys=True) + "\n")
    (FIX / "burst_trace.json").write_text(
        json.dumps(burst, indent=2, sort_keys=True) + "\n")
    (FIX / "runaway_trace.json").write_text(
        json.dumps(runaway, indent=2, sort_keys=True) + "\n")
    print("generate: wrote fixtures/normal_bundle.json, "
          "fixtures/runaway_bundle.json, fixtures/burst_trace.json, "
          "fixtures/runaway_trace.json")
    return 0


def _print_result(result):
    print(f"trace {result['trace_id']} ({result['label']}): "
          f"tripped={result['tripped']} trip_index={result['trip_index']} "
          f"spend=${result['total_spend_usd']:.2f} "
          f"overspend_before_trip="
          f"{result['overspend_before_trip_usd']}")
    b = result["baselines"]
    print(f"  baselines (counters only): per-run cap ${b['per_run_cap_usd']} "
          f"trip_index={b['per_run_cap_trip_index']}; "
          f"per-tool cap ${b['per_tool_cap_usd']} "
          f"trip_index={b['per_tool_cap_trip_index']}")
    print(f"  {'idx':>4}{'t':>8}{'tool':>12}{'cost':>7}{'cum':>8}"
          f"{'window':>9}{'recent':>8}{'thr':>7}  decision")
    for a in result["audit_log"]:
        print(f"  {a['index']:>4}{a['t']:>8}{a['tool']:>12}"
              f"{a['cost_usd']:>7}{a['cumulative_usd']:>8}"
              f"{a['window_spend_usd']:>9}{a['recent_spend_usd']:>8}"
              f"{a['threshold_usd']:>7}  {a['decision']}")


def cmd_report(args):
    try:
        trace = load_trace_file(args.input)
        cfg = _config(args)
    except Exception as exc:
        print(f"report: cannot load input: {exc}")
        return 2
    _print_result(evaluate_trace(trace, cfg))
    return 0


def cmd_sweep(args):
    try:
        cfg_path = args.config
        normal = load_any(str(FIX / "normal_bundle.json"))
        burst = load_trace_file(str(FIX / "burst_trace.json"))
        runaway = load_trace_file(str(FIX / "runaway_trace.json"))
    except Exception as exc:
        print(f"sweep: cannot load fixtures: {exc}")
        return 2
    normals = [t for t in normal if t.get("label") == "normal"]
    print(format_sweep(run_sweep(normals, burst, runaway)))
    return 0


def cmd_check(args):
    try:
        traces = load_any(args.input)
        cfg = _config(args)
    except Exception as exc:
        print(f"check: cannot load input: {exc}")
        return 2
    tripped_any = False
    for trace in traces:
        result = evaluate_trace(trace, cfg)
        tripped_any = tripped_any or result["tripped"]
        print(f"{trace['trace_id']}: tripped={result['tripped']} "
              f"trip_index={result['trip_index']}")
    if tripped_any:
        print("check: TRIP (velocity breaker stopped a run)")
        return 1
    print("check: OK (no trace tripped)")
    return 0


def cmd_demo(args):
    import demo
    return demo.main()


def cmd_serve(args):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, payload, code=200):
            body = json.dumps(payload, sort_keys=True).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self._send({"status": "ok"})
            else:
                self._send({"error": "not found"}, 404)

        def do_POST(self):
            if self.path != "/evaluate":
                self._send({"error": "not found"}, 404)
                return
            length = int(self.headers.get("Content-Length", 0))
            try:
                req = json.loads(self.rfile.read(length) or b"{}")
                from traces import validate_trace
                trace = validate_trace(req["trace"])
                cfg = BreakerConfig.from_dict(req.get("config", {}))
                self._send(evaluate_trace(trace, cfg))
            except Exception as exc:
                self._send({"error": str(exc)}, 400)

    server = HTTPServer(("127.0.0.1", args.port), Handler)
    print(f"serving on 127.0.0.1:{args.port}")
    server.serve_forever()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="spendbreaker")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("generate", help="regenerate the seeded fixtures")
    p.set_defaults(fn=cmd_generate)

    p = sub.add_parser("report", help="audit-log report for one trace")
    p.add_argument("--input", required=True)
    p.add_argument("--config")
    p.set_defaults(fn=cmd_report)

    p = sub.add_parser("sweep", help="window/threshold settings sweep")
    p.add_argument("--config")
    p.set_defaults(fn=cmd_sweep)

    p = sub.add_parser("check", help="exit 1 if any input trace trips")
    p.add_argument("--input", required=True)
    p.add_argument("--config")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("demo", help="run the end-to-end demo")
    p.set_defaults(fn=cmd_demo)

    p = sub.add_parser("serve", help="POST /evaluate, GET /health on 127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(fn=cmd_serve)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
