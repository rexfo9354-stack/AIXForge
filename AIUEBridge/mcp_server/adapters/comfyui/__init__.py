"""ComfyUI Adapter：健康探测、工作流注册、提交/跟踪/中断、输出收集与校验。"""

from adapters.comfyui.adapter import ComfyUIAdapter
from adapters.comfyui.client import (
    ComfyUIClient,
    ComfyUIExecutionFailed,
    ComfyUIRejected,
    ComfyUIUnavailable,
    ComfyUIUnknownOutcome,
)
from adapters.comfyui.executor import ComfyUIExecutor
from adapters.comfyui.registry import ComfyWorkflowRegistry, WorkflowSpec

__all__ = [
    "ComfyUIAdapter",
    "ComfyUIClient",
    "ComfyUIExecutionFailed",
    "ComfyUIExecutor",
    "ComfyUIRejected",
    "ComfyUIUnavailable",
    "ComfyUIUnknownOutcome",
    "ComfyWorkflowRegistry",
    "WorkflowSpec",
]
