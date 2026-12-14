"""UVPS 提示词编译。只生成参数记录，不提交任务。"""

from uvps.compilers.engine import compile_plan, list_adapters

__all__ = ["compile_plan", "list_adapters"]
