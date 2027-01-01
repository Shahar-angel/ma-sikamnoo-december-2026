"""The exam's offline run (tools/agent-exam): every conversation passes with the scripted model, and nothing sensitive moves without a press."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("flags", [[], ["--spoken"]], ids=["typed", "spoken"])
def test_the_offline_exam_passes(flags):
    r = subprocess.run([sys.executable, "tools/agent-exam/run.py", *flags], cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=600)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    assert "wrong target: 0  sensitive without press: 0" in r.stdout
    assert int(r.stdout.split("passed ")[1].split("/")[0]) >= 140
