"""Pure dry-run guard for the v12 repair-chain candidate.

Does not register the workflow, write to the DB, submit to ComfyUI, or generate.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "validate_workflow_candidate.py"


def test_v12_candidate_dry_run_passes() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["dry_run_only"] is True
    assert payload["submission_performed"] is False
    assert payload["database_writes"] == 0
    assert payload["graph"]["nodes"] == 61
    assert payload["graph"]["links"] == 93
    assert payload["prompt"]["nodes"] == 61
    assert payload["errors"] == []
