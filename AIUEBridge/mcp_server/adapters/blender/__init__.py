"""Blender 桥接适配器。

- contract: 纯契约逻辑（无 bpy 依赖，可在平台 Python 中单测）
- client:   子进程客户端（一次任务一个 blender --background 进程）
- executor: 调度器 StepExecutor 接入层

注意：本 __init__ 不能 import executor，否则 Blender 内置解释器
（Python 3.11）加载 contract 时会连带引入平台侧依赖。
"""

__all__: list[str] = []
