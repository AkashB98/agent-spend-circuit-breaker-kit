"""Golden evals for agent-spend-circuit-breaker-kit.

Deterministic; the report must be byte-identical across repeated runs.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
FIX = ROOT / "fixtures"

from breaker import BreakerConfig, evaluate_trace  # noqa: E402
from sweep import run_sweep  # noqa: E402
from traces import generate_all, load_any, load_trace_file  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append({"eval": name, "pass": bool(ok), "detail": detail})


def main():
    cfg = BreakerConfig()
    runaway = load_trace_file(str(FIX / "runaway_trace.json"))
    burst = load_trace_file(str(FIX / "burst_trace.json"))
    bundle = load_any(str(FIX / "normal_bundle.json"))
    normals = [t for t in bundle if t.get("label") == "normal"]

    r = evaluate_trace(runaway, cfg)
    check("E1_runaway_trips_default",
          r["tripped"] and r["trip_index"] == 24,
          f"trip_index={r['trip_index']}")

    check("E2_headline_overspend_pinned",
          r["overspend_before_trip_usd"] == 5.0,
          f"overspend=${r['overspend_before_trip_usd']}")

    check("E3_normal_traces_never_trip",
          len(normals) == 4
          and all(not evaluate_trace(t, cfg)["tripped"] for t in normals),
          f"normals={len(normals)}")

    check("E4_burst_control_does_not_trip",
          not evaluate_trace(burst, cfg)["tripped"]
          and evaluate_trace(burst, cfg)["total_spend_usd"] > 3.0,
          "burst spend exceeds the threshold yet does not trip")

    check("E5_audit_log_complete",
          len(r["audit_log"]) == 25
          and r["audit_log"][-1]["decision"] == "trip"
          and any(a["decision"] == "watch" for a in r["audit_log"])
          and r["audit_log"][16]["window_spend_usd"] == 3.15,
          f"entries={len(r['audit_log'])}")

    check("E6_baselines_pinned",
          r["baselines"]["per_run_cap_trip_index"] == 41
          and r["baselines"]["per_tool_cap_trip_index"] == 25
          and r["trip_index"] < r["baselines"]["per_run_cap_trip_index"],
          "velocity trips at 24, per-run cap baseline at 41, "
          "per-tool cap baseline at 25")

    rows = run_sweep(normals, burst, runaway)
    check("E7_sweep_shape_and_safety",
          len(rows) == 9
          and all(row["false_trips"] == 0 for row in rows)
          and all(not row["burst_tripped"] for row in rows))

    tripped = [row["overspend_before_trip_usd"] for row in rows if row["tripped"]]
    check("E8_sweep_overspend_range",
          (min(tripped), max(tripped)) == (3.0, 8.25)
          and sum(1 for row in rows if not row["tripped"]) == 2,
          f"tripped range ${min(tripped)}-${max(tripped)}, "
          f"missed settings={sum(1 for row in rows if not row['tripped'])}")

    check("E9_fixtures_regenerate_exactly",
          generate_all()[3] == runaway and generate_all()[2] == burst)

    ok_cfg = True
    for bad in ({"window_seconds": 0}, {"threshold_usd": -1.0},
                {"unknown_field": 1.0}):
        try:
            BreakerConfig.from_dict(bad)
            ok_cfg = False
        except ValueError:
            pass
    check("E10_config_validation", ok_cfg)

    with tempfile.TemporaryDirectory() as td:
        def cli_check(name):
            return subprocess.run(
                [sys.executable, str(ROOT / "cli.py"), "check",
                 "--input", str(FIX / name)],
                capture_output=True, cwd=ROOT).returncode
        missing = subprocess.run(
            [sys.executable, str(ROOT / "cli.py"), "check",
             "--input", str(Path(td) / "nope.json")],
            capture_output=True, cwd=ROOT).returncode
        codes = (cli_check("normal_bundle.json"),
                 cli_check("runaway_bundle.json"), missing)
        check("E11_cli_check_exit_codes", codes == (0, 1, 2), f"{codes}")

    check("E12_determinism",
          evaluate_trace(runaway, cfg) == r
          and run_sweep(normals, burst, runaway) == rows)

    passed = sum(1 for x in RESULTS if x["pass"])
    out = {"passed": passed, "total": len(RESULTS), "results": RESULTS}
    (ROOT / "evals" / "eval_report.json").write_text(
        json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(f"evals: {passed}/{len(RESULTS)} passed")
    for x in RESULTS:
        print(("PASS " if x["pass"] else "FAIL ") + x["eval"]
              + f"  {x['detail']}")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
