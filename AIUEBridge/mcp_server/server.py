#!/usr/bin/env python3
"""
AIUEBridge MCP Server

将 UE 插件的 15 个 Tool 暴露为标准 MCP 协议（stdio）。
可用于 Cursor，也可用于任何支持 MCP 的客户端。

用法:
  python server.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from tools_schema import BACKEND_TOOL_NAMES, to_mcp_tools
from ue_bridge_client import UEBridgeClient

app = Server("aiue-bridge")
client = UEBridgeClient()

# 后端工具（ComfyUI / Blender 批处理 / Blender 实时桥）由 8080 的 AIUEBridge 服务执行
AIUEBRIDGE_URL = os.environ.get(
    "AIUEBRIDGE_URL",
    f"http://127.0.0.1:{os.environ.get('WEB_PORT', '8080')}",
).rstrip("/")
BACKEND_TOOL_TIMEOUT = float(os.environ.get("AIUEBRIDGE_TOOL_TIMEOUT", "1200"))


def _format_result(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False, indent=2)


def _execute_backend(tool: str, params: dict[str, Any]) -> dict[str, Any]:
    """调用 8080 的后端工具入口；渲染/导出可能很慢，超时单独放宽。"""
    try:
        with httpx.Client(timeout=BACKEND_TOOL_TIMEOUT, trust_env=False) as http:
            response = http.post(
                f"{AIUEBRIDGE_URL}/api/backend/tool/execute",
                json={"tool": tool, "params": params},
            )
    except httpx.HTTPError as exc:
        return {
            "success": False,
            "error_code": "BACKEND_UNAVAILABLE",
            "error": f"无法连接 AIUEBridge（{AIUEBRIDGE_URL}）：{exc}",
        }
    try:
        body = response.json()
    except json.JSONDecodeError:
        body = {"success": False, "error": response.text[:2000]}
    if response.status_code >= 400 and "success" not in body:
        return {"success": False, "error": response.text[:2000], "status_code": response.status_code}
    return body


@app.list_tools()
async def list_tools() -> list[Tool]:
    mcp_tools = []
    for t in to_mcp_tools():
        mcp_tools.append(
            Tool(
                name=t["name"],
                description=t["description"],
                inputSchema=t["inputSchema"],
            )
        )
    return mcp_tools


@app.call_tool()
async def call_tool(name: str, arguments: dict[str, Any] | None) -> list[TextContent]:
    if name in BACKEND_TOOL_NAMES:
        result = await asyncio.to_thread(_execute_backend, name, arguments or {})
        return [TextContent(type="text", text=_format_result(result))]

    if not client.is_available():
        error = {
            "success": False,
            "message": (
                "无法连接 AIUEBridge。请确认 UE 编辑器已启动且插件 HTTP 服务运行在 "
                f"{client.base_url}"
            ),
        }
        return [TextContent(type="text", text=_format_result(error))]

    result = client.execute(name, arguments or {})
    return [TextContent(type="text", text=_format_result(result))]


async def main() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
