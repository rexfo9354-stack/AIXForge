"""ComfyUI Adapter 门面：加载注册工作流 → 提交 → 跟踪 → 收集 → 校验 → staging。"""

from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path
from typing import Any

from adapters.comfyui.client import WS_PROXY_CLIENT_ID, ComfyUIClient, ComfyUIUnavailable
from adapters.comfyui.outputs import extract_output_files
from adapters.comfyui.registry import ComfyWorkflowRegistry
from adapters.comfyui.validator import validate_output
from observability.errors import AppError
from security.paths import ensure_within, safe_filename, write_bytes_atomic

DEFAULT_MAX_BYTES = 50 * 1024 * 1024


class ComfyUIAdapter:
    """串起一次完整生成；不做资产登记（登记属资产服务职责）。"""

    def __init__(
        self,
        *,
        registry: ComfyWorkflowRegistry,
        client: ComfyUIClient,
        staging_root: str | Path,
        max_bytes: int = DEFAULT_MAX_BYTES,
        track_timeout: float = 300.0,
        poll_interval: float = 1.0,
    ) -> None:
        self.registry = registry
        self.client = client
        self.staging_root = Path(staging_root)
        self.max_bytes = int(max_bytes)
        self.track_timeout = float(track_timeout)
        self.poll_interval = float(poll_interval)
        # 最近提交的 prompt 快照，供进度查询按业务 task_id 反查 prompt_id
        self._prompts: dict[str, dict[str, Any]] = {}
        self._prompts_lock = threading.Lock()

    def probe(self) -> dict[str, Any]:
        return self.client.probe()

    def run(
        self,
        *,
        workflow_id: str,
        parameters: dict[str, Any] | None = None,
        task_id: str | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """执行一次生成；输出写入 staging（不直接写入资产库）。"""
        spec = self.registry.load(workflow_id)
        if spec.dependencies:
            missing = self._missing_dependencies(spec)
            if missing:
                raise AppError(
                    503,
                    "DEPENDENCY_UNAVAILABLE",
                    f"工作流 {workflow_id} 缺少依赖: {', '.join(missing)}",
                    details={"workflow_id": workflow_id, "missing": missing},
                )

        prompt, applied = self.registry.build_prompt(spec, parameters)
        started = time.monotonic()
        # 使用与 8080 WebSocket 代理相同的 clientId，ComfyUI 才会把实时进度事件发给代理。
        submission = self.client.submit(prompt, client_id=WS_PROXY_CLIENT_ID)
        prompt_id = submission["prompt_id"]
        key = str(task_id) if task_id else None
        if key is not None:
            self._record_prompt(
                key,
                {
                    "task_id": key,
                    "workflow_id": spec.workflow_id,
                    "prompt_id": prompt_id,
                    "started_at": time.time(),
                    "timeout_seconds": float(
                        self.track_timeout if timeout is None else float(timeout)
                    ),
                    "state": "running",
                },
            )

        try:
            entry = self.client.track(
                prompt_id,
                timeout=self.track_timeout if timeout is None else float(timeout),
                poll_interval=self.poll_interval,
            )

            files = extract_output_files(entry, node_ids=spec.output_nodes)
            if not files:
                raise AppError(
                    422,
                    "OUTPUT_VALIDATION_FAILED",
                    "ComfyUI 未返回任何输出文件",
                    details={"prompt_id": prompt_id, "workflow_id": workflow_id},
                )

            staging_dir = ensure_within(
                self.staging_root,
                self.staging_root
                / safe_filename(task_id or "manual", fallback="manual")
                / uuid.uuid4().hex[:8],
            )
            outputs: list[dict[str, Any]] = []
            for item in files:
                data = self.client.view(
                    item["filename"],
                    subfolder=item["subfolder"],
                    folder_type=item["type"],
                )
                meta = validate_output(
                    item["filename"],
                    data,
                    max_bytes=self.max_bytes,
                    limits=spec.limits,
                )
                target = ensure_within(
                    staging_dir, staging_dir / safe_filename(item["filename"], fallback="output.png")
                )
                write_bytes_atomic(target, data)
                outputs.append(
                    {
                        **meta,
                        "node_id": item["node_id"],
                        "filename": item["filename"],
                        "kind": item.get("kind", "images"),
                        "stored_path": str(target),
                        "prompt_id": prompt_id,
                    }
                )
        except Exception:
            self._finish_prompt(key, "failed")
            raise

        self._finish_prompt(key, "completed")
        return {
            "workflow_id": spec.workflow_id,
            "version": spec.version,
            "resource_class": spec.resource_class,
            "checksum": spec.checksum,
            "prompt_id": prompt_id,
            "parameters_applied": applied,
            "staging_dir": str(staging_dir),
            "outputs": outputs,
            "duration_seconds": round(time.monotonic() - started, 3),
        }

    # ------------------------------------------------------------------ 进度
    def _record_prompt(self, key: str, record: dict[str, Any]) -> None:
        with self._prompts_lock:
            self._prompts[key] = record
            if len(self._prompts) > 200:
                ordered = sorted(
                    self._prompts.items(),
                    key=lambda item: float(
                        item[1].get("finished_at") or item[1].get("started_at") or 0.0
                    ),
                )
                for stale_key, _ in ordered[: len(self._prompts) - 200]:
                    self._prompts.pop(stale_key, None)

    def _finish_prompt(self, key: str | None, state: str) -> None:
        if key is None:
            return
        with self._prompts_lock:
            record = self._prompts.get(key)
            if record is not None:
                record["state"] = state
                record["finished_at"] = time.time()

    def progress_for_task(self, task_id: str) -> dict[str, Any] | None:
        """按业务任务 ID 返回 ComfyUI 侧进度；未提交过则返回 None。"""
        if not task_id:
            return None
        with self._prompts_lock:
            record = dict(self._prompts.get(str(task_id)) or {})
        if not record:
            return None

        error: str | None = None
        try:
            detail = self.client.progress(record["prompt_id"])
        except ComfyUIUnavailable as exc:
            detail = {"state": "unknown", "queue_position": None, "completed": False, "images": []}
            error = str(exc)

        state = record.get("state", "running")
        if detail.get("state") in {"completed", "failed"}:
            state = detail["state"]
        started_at = float(record.get("started_at") or time.time())
        end_at = float(record.get("finished_at") or time.time())
        return {
            "backend": "comfyui",
            "task_id": record.get("task_id"),
            "workflow_id": record.get("workflow_id"),
            "prompt_id": record.get("prompt_id"),
            "state": state,
            "queue_position": detail.get("queue_position"),
            "completed": bool(detail.get("completed")),
            "images": detail.get("images") or [],
            "started_at": record.get("started_at"),
            "elapsed_seconds": round(max(0.0, end_at - started_at), 1),
            "timeout_seconds": record.get("timeout_seconds"),
            "error": error,
        }

    def _missing_dependencies(self, spec: Any) -> list[str]:
        """仅核对 ComfyUI 侧可见的模型；自定义节点存在性交由 ComfyUI 提交报错。"""
        models = spec.dependencies.get("models")
        if not isinstance(models, list) or not models:
            return []
        try:
            info = self.client.object_info()
        except Exception:  # noqa: BLE001 - 探测失败时不阻断，交给提交阶段报错
            return []
        available: set[str] = set()
        checked = False
        loaders = {
            "CheckpointLoaderSimple": "ckpt_name",
            "CheckpointLoader": "config_name",
            "UNETLoader": "unet_name",
            "LoraLoader": "lora_name",
            "CLIPLoader": "clip_name",
            "DualCLIPLoader": "clip_name1",
            "VAELoader": "vae_name",
            "CLIPVisionLoader": "clip_name",
            "LoadBackgroundRemovalModel": "bg_removal_name",
        }
        for node_name, field in loaders.items():
            node = info.get(node_name) if isinstance(info, dict) else None
            if not isinstance(node, dict):
                continue
            required = (node.get("input") or {}).get("required") or {}
            choices = required.get(field)
            if not isinstance(choices, (list, tuple)) or not choices:
                continue
            # 普通下拉：choices[0] 是选项列表；COMBO 形式：选项在 choices[1]["options"]。
            if isinstance(choices[0], list):
                checked = True
                available.update(str(item) for item in choices[0])
            elif (
                choices[0] == "COMBO"
                and len(choices) > 1
                and isinstance(choices[1], dict)
                and isinstance(choices[1].get("options"), list)
            ):
                checked = True
                available.update(str(item) for item in choices[1]["options"])
        if not checked:
            # 无法读取模型清单时不误报缺失，交由提交阶段报错。
            return []
        return [str(model) for model in models if str(model) not in available]


__all__ = ["ComfyUIAdapter"]
