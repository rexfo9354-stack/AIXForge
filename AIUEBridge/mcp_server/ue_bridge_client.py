"""AIUEBridge HTTP 客户端 — 与 UE 编辑器插件通信。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

DEFAULT_BASE_URL = os.environ.get("UE_BRIDGE_URL", "http://127.0.0.1:8765")
DEFAULT_TIMEOUT = float(os.environ.get("UE_BRIDGE_TIMEOUT", "60"))


class UEBridgeClient:
    def __init__(self, base_url: str = DEFAULT_BASE_URL, timeout: float = DEFAULT_TIMEOUT):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def health(self) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout, trust_env=False) as client:
            resp = client.get(f"{self.base_url}/api/health")
            resp.raise_for_status()
            return resp.json()

    def list_tools(self) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout, trust_env=False) as client:
            resp = client.get(f"{self.base_url}/api/tools")
            resp.raise_for_status()
            return resp.json()

    def execute(self, tool: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        from security.approvals import restore_blocked

        blocked = restore_blocked(tool, params)
        if blocked is not None:
            return blocked
        payload = {"tool": tool, "params": params or {}}
        with httpx.Client(timeout=self.timeout, trust_env=False) as client:
            resp = client.post(
                f"{self.base_url}/api/tool/execute",
                json=payload,
                headers={"Content-Type": "application/json"},
            )
            try:
                body = resp.json()
            except json.JSONDecodeError:
                body = {"success": False, "message": resp.text}

            if resp.status_code >= 400 and "success" not in body:
                body = {"success": False, "message": resp.text, "status_code": resp.status_code}
            return body

    def is_available(self) -> bool:
        try:
            data = self.health()
            return data.get("status") == "ok"
        except (httpx.HTTPError, json.JSONDecodeError):
            return False
