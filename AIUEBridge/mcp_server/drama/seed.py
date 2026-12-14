"""短剧项目种子数据：服务启动时幂等灌入。

数据来源为静态原型 project-data.js 的离线快照（drama/seed/*.json），
仅在 drama_project_docs 为空时写入，避免覆盖用户后续编辑。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from drama.repository import DramaProjectRepo
from storage.db import Database

logger = logging.getLogger("aiuebridge.drama")

SEED_DIR = Path(__file__).parent / "seed"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_project_row(conn, project: dict[str, Any]) -> None:
    """同步一条 drama_projects 记录，便于后续按项目做关联查询。"""
    project_id = project.get("id")
    if not project_id:
        return
    stamp = _now()
    conn.execute(
        """
        INSERT INTO drama_projects (id, code, name, synopsis, emotion_line, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            synopsis = excluded.synopsis,
            emotion_line = excluded.emotion_line,
            status = excluded.status,
            updated_at = excluded.updated_at
        """,
        (
            project_id,
            project.get("code") or project_id,
            project.get("name") or project_id,
            project.get("synopsis"),
            project.get("emotion"),
            project.get("status") or "draft",
            stamp,
            stamp,
        ),
    )


def ensure_seed(db: Database, seed_dir: Path | None = None) -> int:
    """空库时灌入项目种子数据，返回写入条数。"""
    repo = DramaProjectRepo(db)
    if repo.count() > 0:
        return 0

    directory = seed_dir or SEED_DIR
    if not directory.is_dir():
        return 0

    written = 0
    for path in sorted(directory.glob("*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("跳过短剧种子文件 %s：%s", path.name, exc)
            continue
        project = doc.get("project") or {}
        project_id = project.get("id")
        if not project_id:
            continue
        repo.upsert_doc(project_id, doc)
        with db.cursor() as conn:
            _ensure_project_row(conn, project)
            conn.commit()
        written += 1
        logger.info("已灌入短剧项目种子：%s（%s）", project.get("name"), project_id)
    return written
