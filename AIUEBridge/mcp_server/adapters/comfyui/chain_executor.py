"""video_chain 步骤执行器：3×8s 尾帧串联 + ffmpeg 拼接，产出 24s 成片。

一次发送自动完成：
  段1 生成 → 抽尾帧 → 上传为段2首帧 → 段2 生成 → 抽尾帧 → 段3 → concat 成片

step.input 期望（由 /api/v1/generate 的 video_chain24 模式组装）：
  chain_mode:   "auto"（上一段真实尾帧接缝，像素级无缝） | "keyframe"（首尾帧双控）
  prompts:      [段1提示词, 段2提示词, 段3提示词]
  first_image:  auto 模式开场首帧（ComfyUI input 文件名）
  keyframes:    keyframe 模式 4 张共享接缝 [K0,K1,K2,K3]（K1/K2 相邻段共用）
                或 6 张独立首尾帧 [S1首,S1尾,S2首,S2尾,S3首,S3尾]（ComfyUI input 文件名）
  duration / width / height / steps / lora_strength / seed：逐段参数（seed 依次 +101）
  workflow_auto:     auto 模式段工作流（默认 img2vid_minimax_h3）
  workflow_keyframe: keyframe 模式段工作流（默认 minimax_h3_firstlast）

内部直接调用 ComfyUIAdapter.run 逐段执行（不创建子任务，保持单任务状态机）；
产物写入 staging，交给下游 asset_register 步骤登记进资产库。
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from adapters.comfyui.adapter import ComfyUIAdapter
from observability.errors import AppError
from security.paths import ensure_within, safe_filename
from tasks.scheduler import StepExecutorError

logger = logging.getLogger("aiuebridge.adapters.comfyui.chain")

DEFAULT_WORKFLOW_AUTO = "img2vid_minimax_h3"
DEFAULT_WORKFLOW_KEYFRAME = "minimax_h3_firstlast"
RETRYABLE_CODES = frozenset(
    {
        "DEPENDENCY_UNAVAILABLE",
        "COMFYUI_UNREACHABLE",
        "COMFYUI_EXECUTION_FAILED",
        "UNKNOWN_EXECUTION_OUTCOME",
    }
)


def _ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise StepExecutorError(
            "DEPENDENCY_UNAVAILABLE",
            "未找到 ffmpeg，请把 ffmpeg 加入 PATH 后重试",
            retryable=False,
        )
    return exe


class ChainExecutor:
    """把「3×8s 尾帧串联」接到调度器：一个步骤跑完三段并拼接。"""

    STEP_TYPES = frozenset({"video_chain"})

    def __init__(
        self,
        adapter: ComfyUIAdapter,
        cancel_check: Callable[[str], bool] | None = None,
    ) -> None:
        self.adapter = adapter
        # 段间取消检查：单 worker 调度器里串联一跑 30-60 分钟，若任务在
        # 段执行期间被取消，必须在下一段开始前退出，否则 worker 被占死。
        self.cancel_check = cancel_check

    # ------------------------------------------------------------ 入口
    def execute(self, step: dict[str, Any], task: dict[str, Any]) -> dict[str, Any] | None:
        if str(step.get("step_type") or "") != "video_chain":
            return None
        step_input = step.get("input") if isinstance(step.get("input"), dict) else {}
        chain = step_input.get("chain") if isinstance(step_input.get("chain"), dict) else {}

        task_id = str(task.get("task_id") or "") or "manual"
        try:
            plan = self._build_plan(chain)
        except StepExecutorError:
            raise
        started = time.monotonic()
        segments: list[dict[str, Any]] = []

        work_dir = ensure_within(
            self.adapter.staging_root,
            self.adapter.staging_root
            / safe_filename(task_id, fallback="manual")
            / ("chain-" + uuid.uuid4().hex[:8]),
        )
        work_dir.mkdir(parents=True, exist_ok=True)

        current_first: str | None = plan.get("first_image")
        for index, prompt_text in enumerate(plan["prompts"]):
            seg_no = index + 1
            if self._is_cancelled(task_id):
                raise StepExecutorError(
                    "CANCELLED",
                    f"任务已取消，串联在段{seg_no}开始前中止",
                    retryable=False,
                )
            params: dict[str, Any] = {
                "prompt": prompt_text,
                "width": plan["width"],
                "height": plan["height"],
                "duration": plan["duration"],
                "steps": plan["steps"],
                "lora_strength": plan["lora_strength"],
                "seed": plan["seed"] + 101 * index,
            }
            if plan["chain_mode"] == "auto":
                if not current_first:
                    raise StepExecutorError(
                        "VALIDATION_ERROR",
                        f"段{seg_no}缺少首帧（接缝帧未就绪）",
                        retryable=False,
                    )
                params["image"] = current_first
                workflow_id = plan["workflow_auto"]
            else:
                # 4 张 = K0-K3 相邻段共享接缝（K1=段1尾/段2首，K2=段2尾/段3首）；
                # 6 张 = 每段独立首尾帧（S1首/S1尾/S2首/S2尾/S3首/S3尾）。
                if plan["keyframe_style"] == "independent":
                    first_key, last_key = (
                        plan["keyframes"][index * 2],
                        plan["keyframes"][index * 2 + 1],
                    )
                else:
                    first_key, last_key = plan["keyframes"][index], plan["keyframes"][index + 1]
                params["first_image"] = first_key
                params["last_image"] = last_key
                workflow_id = plan["workflow_keyframe"]

            logger.info("chain %s: segment %d/%d via %s", task_id, seg_no, 3, workflow_id)
            result = self._run_segment(
                workflow_id=workflow_id,
                parameters=params,
                task_id=f"{task_id}-seg{seg_no}",
                timeout_seconds=step_input.get("timeout_seconds"),
            )
            video_path = self._segment_video(result, task_id, seg_no)
            segments.append(
                {
                    "segment": seg_no,
                    "workflow_id": workflow_id,
                    "prompt_id": result.get("prompt_id"),
                    "video_path": video_path,
                    "seed": params["seed"],
                }
            )

            # auto 模式：抽本段尾帧上传为下一段首帧（最后一段无需抽帧）
            if plan["chain_mode"] == "auto" and seg_no < 3:
                seam_png = work_dir / f"seg{seg_no}_last.png"
                self._extract_last_frame(Path(video_path), seam_png)
                current_first = self._upload_image(seam_png)
                logger.info("chain %s: seam frame seg%d -> %s", task_id, seg_no, current_first)

        if self._is_cancelled(task_id):
            raise StepExecutorError(
                "CANCELLED", "任务已取消，跳过成片拼接", retryable=False
            )
        final_path = self._concat(
            [Path(item["video_path"]) for item in segments],
            work_dir / "final_24s.mp4",
        )
        meta = final_path.stat()
        if meta.st_size > self.adapter.max_bytes:
            raise StepExecutorError(
                "OUTPUT_VALIDATION_FAILED",
                f"成片超过大小上限（{meta.st_size} bytes）",
                retryable=False,
            )

        return {
            "workflow_id": "video_chain24",
            "staging_dir": str(work_dir),
            "outputs": [
                {
                    "filename": final_path.name,
                    "stored_path": str(final_path),
                    "kind": "video",
                    "mime_type": "video/mp4",
                    "bytes": meta.st_size,
                    "chain_mode": plan["chain_mode"],
                }
            ],
            "segments": [
                {k: v for k, v in seg.items() if k != "video_path"} for seg in segments
            ],
            "duration_seconds": round(time.monotonic() - started, 3),
        }

    # ------------------------------------------------------------ 计划
    def _is_cancelled(self, task_id: str) -> bool:
        if self.cancel_check is None:
            return False
        try:
            return bool(self.cancel_check(task_id))
        except Exception:  # noqa: BLE001 - 取消检查失败不阻塞正常执行
            return False

    def _build_plan(self, chain: dict[str, Any]) -> dict[str, Any]:
        chain_mode = str(chain.get("chain_mode") or "auto")
        if chain_mode not in {"auto", "keyframe"}:
            raise StepExecutorError(
                "VALIDATION_ERROR", f"不支持的串联模式: {chain_mode}", retryable=False
            )
        prompts = chain.get("prompts")
        if (
            not isinstance(prompts, list)
            or len(prompts) != 3
            or not all(isinstance(p, str) and p.strip() for p in prompts)
        ):
            raise StepExecutorError(
                "VALIDATION_ERROR",
                "三段串联需要正好 3 段非空提示词（prompts）",
                retryable=False,
            )

        plan: dict[str, Any] = {
            "chain_mode": chain_mode,
            "prompts": [str(p).strip() for p in prompts],
            "duration": self._number(chain.get("duration"), 8.0, 1.0, 12.0),
            "width": self._integer(chain.get("width"), 480, 256, 2048),
            "height": self._integer(chain.get("height"), 864, 256, 2048),
            "steps": self._integer(chain.get("steps"), 8, 1, 50),
            "lora_strength": self._number(chain.get("lora_strength"), 0.75, 0.0, 2.0),
            "seed": self._integer(chain.get("seed"), 1001, 0, 4294967295),
            "workflow_auto": str(chain.get("workflow_auto") or DEFAULT_WORKFLOW_AUTO),
            "workflow_keyframe": str(
                chain.get("workflow_keyframe") or DEFAULT_WORKFLOW_KEYFRAME
            ),
        }
        if chain_mode == "auto":
            first = str(chain.get("first_image") or "").strip()
            if not first:
                raise StepExecutorError(
                    "VALIDATION_ERROR",
                    "auto 串联需要开场首帧（first_image）",
                    retryable=False,
                )
            plan["first_image"] = first
        else:
            keys = chain.get("keyframes")
            if (
                not isinstance(keys, list)
                or len(keys) not in (4, 6)
                or not all(isinstance(k, str) and k.strip() for k in keys)
            ):
                raise StepExecutorError(
                    "VALIDATION_ERROR",
                    "keyframe 串联需要 4 张共享接缝关键帧（K0-K3）或 6 张独立首尾帧（每段各一对）",
                    retryable=False,
                )
            plan["keyframes"] = [str(k).strip() for k in keys]
            plan["keyframe_style"] = "shared" if len(keys) == 4 else "independent"
        return plan

    @staticmethod
    def _number(value: Any, default: float, lo: float, hi: float) -> float:
        try:
            num = float(value)
        except (TypeError, ValueError):
            return default
        return min(max(num, lo), hi)

    @staticmethod
    def _integer(value: Any, default: int, lo: int, hi: int) -> int:
        try:
            num = int(value)
        except (TypeError, ValueError):
            return default
        return min(max(num, lo), hi)

    # ------------------------------------------------------------ 段执行
    def _run_segment(
        self,
        *,
        workflow_id: str,
        parameters: dict[str, Any],
        task_id: str,
        timeout_seconds: Any = None,
    ) -> dict[str, Any]:
        try:
            return self.adapter.run(
                workflow_id=workflow_id,
                parameters=parameters,
                task_id=task_id,
                timeout=float(timeout_seconds) if timeout_seconds else None,
            )
        except AppError as exc:
            logger.warning(
                "chain segment failed: %s (%s) task=%s", exc.message, exc.error_code, task_id
            )
            raise StepExecutorError(
                exc.error_code,
                f"串联段执行失败: {exc.message}",
                retryable=exc.error_code in RETRYABLE_CODES,
            ) from exc

    def _segment_video(self, result: dict[str, Any], task_id: str, seg_no: int) -> str:
        for item in result.get("outputs") or []:
            stored = str(item.get("stored_path") or "")
            if stored.lower().endswith((".mp4", ".webm", ".mov")):
                return stored
        raise StepExecutorError(
            "OUTPUT_VALIDATION_FAILED",
            f"任务 {task_id} 段{seg_no}未产出视频文件",
            retryable=False,
        )

    # ------------------------------------------------------------ ffmpeg
    def _extract_last_frame(self, video: Path, target: Path) -> Path:
        target.parent.mkdir(parents=True, exist_ok=True)
        exe = _ffmpeg_exe()
        cmd = [
            exe, "-y", "-sseof", "-0.5", "-i", str(video),
            "-vsync", "0", "-update", "1", "-q:v", "2", str(target),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if not target.exists():
            # 兜底：部分编码不支持 -sseof，顺序解码取最后一帧
            cmd = [exe, "-y", "-i", str(video), "-update", "1", "-q:v", "2", str(target)]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if not target.exists():
            raise StepExecutorError(
                "EXECUTION_FAILED",
                f"抽取段尾帧失败: {(result.stderr or '')[-500:]}",
                retryable=False,
            )
        return target

    def _upload_image(self, image_path: Path) -> str:
        detail = self.adapter.client.upload_image(image_path.name, image_path.read_bytes())
        name = str(detail.get("name") or image_path.name)
        logger.info("seam frame uploaded: %s", name)
        return name

    def _concat(self, videos: list[Path], target: Path) -> Path:
        target.parent.mkdir(parents=True, exist_ok=True)
        list_file = target.with_suffix(".concat.txt")
        lines = []
        for item in videos:
            posix = str(item.resolve()).replace("\\", "/").replace("'", r"'\''")
            lines.append(f"file '{posix}'")
        list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        exe = _ffmpeg_exe()
        base = [exe, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file)]
        result = subprocess.run(
            base + ["-c", "copy", "-movflags", "+faststart", str(target)],
            capture_output=True, text=True, timeout=600,
        )
        if result.returncode != 0 or not target.exists():
            logger.warning("stream concat failed, falling back to re-encode")
            result = subprocess.run(
                base + [
                    "-c:v", "libx264", "-preset", "medium", "-crf", "16",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", str(target),
                ],
                capture_output=True, text=True, timeout=1800,
            )
        if result.returncode != 0 or not target.exists():
            raise StepExecutorError(
                "EXECUTION_FAILED",
                f"拼接 24s 成片失败: {(result.stderr or '')[-800:]}",
                retryable=False,
            )
        list_file.unlink(missing_ok=True)
        return target


__all__ = ["ChainExecutor"]
