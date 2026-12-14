"""Pure dry-run guard for img2img_bg_replace_multi.

Does not register the workflow, write to the DB, submit to ComfyUI, or generate.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


MCP_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = MCP_ROOT / "scripts" / "validate_img2img_bg_replace_multi.py"
STATIC_DIR = MCP_ROOT / "static"


def test_multi_image_bg_replace_dry_run_passes() -> None:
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
    assert payload["errors"] == []
    assert payload["workflow_id"] == "img2img_bg_replace_multi"
    assert payload["dry_run_only"] is True
    assert payload["submission_performed"] is False
    assert payload["database_writes"] == 0
    assert payload["baselines_unchanged"] is True
    assert payload["image_counts_checked"] == [1, 2, 7]


def test_multi_image_bg_replace_has_ui_entries() -> None:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert 'data-compose-mode="bgeditMulti"' in html
    assert 'data-model="qwenImageEditMulti"' in html
    assert 'data-gmode="img2img_bg_replace_multi"' in html
