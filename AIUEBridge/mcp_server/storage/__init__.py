"""SQLite 持久化层（标准库实现，无额外依赖）。"""

from .db import Database, init_database

__all__ = ["Database", "init_database"]
