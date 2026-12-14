#!/usr/bin/env python3
"""AIUEBridge 自然语言 CLI（Ollama）— 使用共享 agent 模块。"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace

import httpx

from agent import ChatSession, check_ollama, check_ue
from config import CONFIG


def main() -> None:
    parser = argparse.ArgumentParser(description="AIUEBridge 自然语言 CLI（Ollama）")
    parser.add_argument("--model", default=CONFIG.ollama_model, help="Ollama 模型名")
    parser.add_argument("--ollama-url", default=CONFIG.ollama_url, help="Ollama API 地址")
    args = parser.parse_args()

    cfg = replace(CONFIG, ollama_model=args.model, ollama_url=args.ollama_url.rstrip("/"))

    session = ChatSession(config=cfg)

    print("=" * 56)
    print("  AIUEBridge 自然语言助手（Ollama CLI）")
    print("=" * 56)
    print(f"  Ollama : {cfg.ollama_url}  模型: {cfg.ollama_model}")
    print(f"  UE     : {cfg.ue_bridge_url}")
    print("  Web GUI: python web_app.py")
    print("  输入 quit / exit 退出")
    print("=" * 56)

    ue_status = check_ue(cfg)
    if not ue_status.get("ok"):
        print("\n[警告] UE 插件未连接。请先启动 UE 编辑器并加载 AIUEBridge 插件。\n")

    ollama_status = check_ollama(cfg)
    if not ollama_status.get("ok"):
        print(f"\n[错误] 无法连接 Ollama ({cfg.ollama_url})")
        print("       请先运行: ollama serve")
        print(f"       并拉取模型: ollama pull {cfg.ollama_model}")
        sys.exit(1)

    while True:
        try:
            user_input = input("\n你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            break

        if not user_input:
            continue
        if user_input.lower() in {"quit", "exit", "q"}:
            print("再见。")
            break

        try:
            result = session.chat(user_input)
            if result.error:
                print(f"\n[错误] {result.error}")
            else:
                for ex in result.tool_executions:
                    status = "成功" if ex.success else "失败"
                    print(f"\n[UE] {ex.tool} → {status}")
                print(f"\n助手> {result.reply}")
        except httpx.HTTPError as exc:
            print(f"\n[错误] 请求失败: {exc}")


if __name__ == "__main__":
    main()
