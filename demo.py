"""End-to-end demo: report -> check exits -> sweep -> serve."""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
FIX = ROOT / "fixtures"

from breaker import BreakerConfig, evaluate_trace  # noqa: E402
from sweep import run_sweep  # noqa: E402
from traces import load_any, load_trace_file  # noqa: E402


def _check_cli(*argv):
    return subprocess.run([sys.executable, str(ROOT / "cli.py"), *argv],
                          capture_output=True, text=True, cwd=ROOT)


def main():
    cfg = BreakerConfig()
    runaway = load_trace_file(str(FIX / "runaway_trace.json"))
    burst = load_trace_file(str(FIX / "burst_trace.json"))
    normals = [t for t in load_any(str(FIX / "normal_bundle.json"))
               if t.get("label") == "normal"]

    r = evaluate_trace(runaway, cfg)
    assert r["tripped"], r
    print(f"1. runaway report: tripped at event {r['trip_index']}, "
          f"overspend before trip ${r['overspend_before_trip_usd']:.2f}")

    ok = _check_cli("check", "--input", str(FIX / "normal_bundle.json"))
    assert ok.returncode == 0, ok.stdout + ok.stderr
    print("2. normal bundle (burst included): CLI check exits 0")

    bad = _check_cli("check", "--input", str(FIX / "runaway_bundle.json"))
    assert bad.returncode == 1, bad.stdout + bad.stderr
    print("3. runaway bundle: CLI check exits 1 (breaker tripped, by design)")

    rows = run_sweep(normals, burst, runaway)
    assert all(row["false_trips"] == 0 for row in rows), rows
    assert all(not row["burst_tripped"] for row in rows), rows
    print(f"4. sweep: {len(rows)} settings, false-trip rate 0.0 on normal "
          "traces at every setting, burst never trips")

    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "cli.py"), "serve", "--port", "8794"],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                with urllib.request.urlopen("http://127.0.0.1:8794/health",
                                            timeout=1) as resp:
                    assert json.load(resp)["status"] == "ok"
                break
            except Exception:
                time.sleep(0.1)
        req = urllib.request.Request(
            "http://127.0.0.1:8794/evaluate",
            data=json.dumps({"trace": runaway}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=2) as resp:
            served = json.load(resp)
        assert served == json.loads(json.dumps(r, sort_keys=True)), \
            "served evaluate must match local evaluate exactly"
        print("5. serve round-trip: POST /evaluate matches local evaluate exactly")
    finally:
        proc.terminate()
    print("demo: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
