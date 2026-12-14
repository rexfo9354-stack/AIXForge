"""短剧文档读取。权威数据是 drama_project_docs，不是前端 window.WJ。"""

from __future__ import annotations

from typing import Any

from drama.repository import DramaProjectRepo
from storage.db import Database
from uvps.exceptions import UvpsError


class DramaProjectReader:
    def __init__(self, db: Database) -> None:
        self.repo = DramaProjectRepo(db)

    def read(self, project_id: str) -> dict[str, Any]:
        doc = self.repo.get_doc(project_id)
        if doc is None:
            raise UvpsError(404, "PROJECT_NOT_FOUND", "短剧项目不存在")
        return doc
