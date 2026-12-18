import socket
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
FIX = ROOT / "fixtures"


def no_network():
    raise AssertionError("network access is forbidden in tests")


class NoNetwork:
    def __enter__(self):
        self._orig = socket.socket.connect
        socket.socket.connect = lambda *a, **k: no_network()
        return self

    def __exit__(self, *exc):
        socket.socket.connect = self._orig
