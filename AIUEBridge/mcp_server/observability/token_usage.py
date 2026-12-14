"""LLM token 用量台账：记录 Ollama /api/chat 每次调用的输入/输出 token。

统计口径（与 Ollama 返回字段一致，精确值而非估算）：
- prompt_tokens = prompt_eval_count（输入：system 提示 + 工具 Schema + 全部历史消息）
- output_tokens = eval_count（输出：模型生成的 token）
- 多轮工具调用的 Agent 循环中每一轮请求单独计一次，历史消息按每轮重复计入输入。
- prompt_ms / eval_ms 由 prompt_eval_duration / eval_duration（纳秒）换算，可推 tokens/s。
- 按 model 分组；/api/ollama/model 切换模型后各自独立累计。

扩散模型（ComfyUI：Z-Image / RealVisXL / MiniMax H3 / TRELLIS 等）不消耗 token，
其用量按生成任务数统计，见 /api/v1/system/token-usage 的 generation 段。
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

_lock = threading.Lock()
_store: "TokenUsageStore | None" = None
_store_lock = threading.Lock()


class TokenUsageStore:
    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS token_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    model TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'chat',
                    session_id TEXT NOT NULL DEFAULT '',
                    round_index INTEGER NOT NULL DEFAULT 0,
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    prompt_ms REAL NOT NULL DEFAULT 0,
                    eval_ms REAL NOT NULL DEFAULT 0,
                    total_ms REAL NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_token_usage_model
                    ON token_usage(model, id);
                CREATE INDEX IF NOT EXISTS idx_token_usage_ts
                    ON token_usage(ts);
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def record(
        self,
        *,
        model: str,
        source: str = "chat",
        session_id: str = "",
        round_index: int = 0,
        prompt_tokens: int = 0,
        output_tokens: int = 0,
        prompt_ms: float = 0.0,
        eval_ms: float = 0.0,
        total_ms: float = 0.0,
    ) -> None:
        """追加一条用量记录；任何失败都不影响聊天主流程。"""
        ts = datetime.now().isoformat(timespec="seconds")
        try:
            with _lock, self._connect() as conn:
                conn.execute(
                    "INSERT INTO token_usage"
                    " (ts, model, source, session_id, round_index,"
                    "  prompt_tokens, output_tokens, prompt_ms, eval_ms, total_ms)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        ts,
                        model,
                        source,
                        session_id,
                        int(round_index),
                        int(prompt_tokens),
                        int(output_tokens),
                        float(prompt_ms),
                        float(eval_ms),
                        float(total_ms),
                    ),
                )
                conn.commit()
        except Exception:  # noqa: BLE001 - 台账失败静默降级
            pass

    def summary(self, *, days: int = 30) -> dict[str, Any]:
        """按模型聚合 + 按日趋势 + 最近明细。days 取最近 N 天（含今天）。"""
        since = (datetime.now() - timedelta(days=max(1, days) - 1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat(timespec="seconds")
        with self._connect() as conn:
            model_rows = conn.execute(
                "SELECT model,"
                " COUNT(*) AS calls,"
                " SUM(prompt_tokens) AS prompt_tokens,"
                " SUM(output_tokens) AS output_tokens,"
                " SUM(eval_ms) AS eval_ms,"
                " MAX(ts) AS last_used"
                " FROM token_usage WHERE ts >= ?"
                " GROUP BY model"
                " ORDER BY prompt_tokens + output_tokens DESC",
                (since,),
            ).fetchall()
            source_rows = conn.execute(
                "SELECT model, source, COUNT(*) AS calls"
                " FROM token_usage WHERE ts >= ?"
                " GROUP BY model, source",
                (since,),
            ).fetchall()
            daily_rows = conn.execute(
                "SELECT substr(ts, 1, 10) AS day,"
                " COUNT(*) AS calls,"
                " SUM(prompt_tokens) AS prompt_tokens,"
                " SUM(output_tokens) AS output_tokens"
                " FROM token_usage WHERE ts >= ?"
                " GROUP BY day ORDER BY day",
                (since,),
            ).fetchall()
            recent_rows = conn.execute(
                "SELECT ts, model, source, prompt_tokens, output_tokens, total_ms"
                " FROM token_usage ORDER BY id DESC LIMIT 30"
            ).fetchall()

        sources_by_model: dict[str, dict[str, int]] = {}
        for row in source_rows:
            sources_by_model.setdefault(row["model"], {})[row["source"]] = int(row["calls"])

        models: list[dict[str, Any]] = []
        totals = {"calls": 0, "prompt_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        for row in model_rows:
            prompt = int(row["prompt_tokens"] or 0)
            output = int(row["output_tokens"] or 0)
            eval_ms = float(row["eval_ms"] or 0)
            calls = int(row["calls"] or 0)
            tps = round(output / (eval_ms / 1000.0), 1) if eval_ms > 0 else None
            models.append(
                {
                    "model": row["model"],
                    "calls": calls,
                    "prompt_tokens": prompt,
                    "output_tokens": output,
                    "total_tokens": prompt + output,
                    "output_tps": tps,
                    "last_used": row["last_used"],
                    "sources": sources_by_model.get(row["model"], {}),
                }
            )
            totals["calls"] += calls
            totals["prompt_tokens"] += prompt
            totals["output_tokens"] += output
            totals["total_tokens"] += prompt + output

        return {
            "days": days,
            "since": since,
            "totals": totals,
            "models": models,
            "daily": [dict(r) for r in daily_rows],
            "recent": [dict(r) for r in recent_rows],
        }


def get_token_store() -> TokenUsageStore:
    """懒加载单例：token_usage.db 落在 data_root 下（与 chat_history.db 同级）。"""
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                from config import get_config

                _store = TokenUsageStore(Path(get_config().data_root) / "token_usage.db")
    return _store


__all__ = ["TokenUsageStore", "get_token_store"]
