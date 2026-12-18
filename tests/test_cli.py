import json
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
FIX = ROOT / "fixtures"
sys.path.insert(0, str(ROOT))
from breaker import BreakerConfig, evaluate_trace  # noqa: E402
from traces import load_trace_file  # noqa: E402


def cli(*argv):
    return subprocess.run([sys.executable, str(ROOT / "cli.py"), *argv],
                          capture_output=True, text=True, cwd=ROOT)


class TestCli(unittest.TestCase):
    def test_check_exit_codes(self):
        self.assertEqual(cli("check", "--input",
                             str(FIX / "normal_bundle.json")).returncode, 0)
        self.assertEqual(cli("check", "--input",
                             str(FIX / "runaway_bundle.json")).returncode, 1)
        self.assertEqual(cli("check", "--input",
                             str(FIX / "nope.json")).returncode, 2)

    def test_check_single_burst_trace_exits_0(self):
        self.assertEqual(cli("check", "--input",
                             str(FIX / "burst_trace.json")).returncode, 0)

    def test_report_prints_audit_log(self):
        out = cli("report", "--input", str(FIX / "runaway_trace.json"))
        self.assertEqual(out.returncode, 0)
        self.assertIn("trip", out.stdout)
        self.assertIn("overspend_before_trip=5.0", out.stdout)

    def test_report_missing_file_exits_2(self):
        self.assertEqual(cli("report", "--input",
                             str(FIX / "nope.json")).returncode, 2)

    def test_sweep_command(self):
        out = cli("sweep")
        self.assertEqual(out.returncode, 0)
        self.assertIn("overspend_$", out.stdout)

    def test_generate_is_byte_stable(self):
        before = (FIX / "runaway_trace.json").read_bytes()
        self.assertEqual(cli("generate").returncode, 0)
        self.assertEqual((FIX / "runaway_trace.json").read_bytes(), before)

    def test_serve_round_trip(self):
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "cli.py"), "serve",
             "--port", "8795"],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                try:
                    with urllib.request.urlopen(
                            "http://127.0.0.1:8795/health", timeout=1) as r:
                        self.assertEqual(json.load(r)["status"], "ok")
                    break
                except Exception:
                    time.sleep(0.1)
            trace = load_trace_file(str(FIX / "runaway_trace.json"))
            req = urllib.request.Request(
                "http://127.0.0.1:8795/evaluate",
                data=json.dumps({"trace": trace}).encode(),
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=2) as r:
                served = json.load(r)
            local = evaluate_trace(trace, BreakerConfig())
            self.assertEqual(served,
                             json.loads(json.dumps(local, sort_keys=True)))
        finally:
            proc.terminate()


if __name__ == "__main__":
    unittest.main()
