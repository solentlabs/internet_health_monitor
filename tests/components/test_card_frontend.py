"""The card's browser module, through Node's test runner (docs/DASHBOARD_CARD.md § Verification).

tests/card/internet-health-card.test.mjs runs the module against a stub of
the page. This runs it with the suite, so CI gates on it, and fails when
fewer than 95% of the module's lines run, the HA layer's threshold.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests" / "card" / "internet-health-card.test.mjs"
MODULE = "custom_components/internet_health_monitor/card/frontend/*.js"
LINES_MIN = 95


def test_card_module() -> None:
    """Every card module test passes, covering at least LINES_MIN% of its lines."""
    node = shutil.which("node")
    assert node, "Node.js 22 or newer is needed to test the card's module"
    command = [
        node,
        "--test",
        "--experimental-test-coverage",
        f"--test-coverage-include={MODULE}",
        f"--test-coverage-lines={LINES_MIN}",
        str(TESTS),
    ]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=120, check=False)  # noqa: S603
    assert result.returncode == 0, result.stdout + result.stderr
