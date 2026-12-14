"""Pure dry-run guard for img23d_pixal3d_only_experiment.

Does not register the workflow, write to the DB, submit to ComfyUI, or generate.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "validate_img23d_experiments.py"


def test_pixal3d_only_experiment_dry_run_passes() -> None:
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
    assert payload["workflow_registration_performed"] is False
    assert payload["production_safety"]["baselines_unchanged"] is True

    experiment = payload["experiments"]["pixal3d"]
    assert experiment["workflow_id"] == "img23d_pixal3d_only_experiment"
    assert experiment["graph"]["nodes"] == 34
    assert experiment["graph"]["links"] == 48
    assert experiment["prompt"]["nodes"] == 34
    assert experiment["prompt"]["unresolved_tokens"] == []
    assert experiment["isolation"] == {
        "forbidden_nodes_absent": True,
        "required_nodes_present": True,
        "no_broken_links": True,
    }
    assert "texture_size" not in experiment["tokens"]
    assert "texture_steps" not in experiment["tokens"]
    assert experiment["graph"]["model_3d_source"] == ["282", 0]
    assert payload["errors"] == []
