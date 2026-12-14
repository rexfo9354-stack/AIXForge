"""MiniMax H3 24 秒（3×8s）尾帧串联执行器。

两种串联方式：
  auto     —— 每段用上一段真实尾帧作为下一段首帧（像素级无缝，推荐）
  keyframe —— 首尾帧都指定（K0→K1→K2→K3），构图可控，接缝由模型逼近

用法示例（auto）：
  python scripts/minimax_h3_chain24.py --mode auto \
      --first D:/keys/k0.png \
      --prompts-file D:/keys/prompts.txt \
      --out D:/output/final_24s.mp4

用法示例（keyframe）：
  python scripts/minimax_h3_chain24.py --mode keyframe \
      --keyframes D:/keys/k0.png D:/keys/k1.png D:/keys/k2.png D:/keys/k3.png \
      --prompts-file D:/keys/prompts.txt \
      --out D:/output/final_24s.mp4

prompts.txt：三段提示词（UTF-8）。每段可多行，段与段之间用单独一行 "---" 分隔；
若不含 "---"，则退回旧行为：一行一段。
脚本只调用 8080 的公开 API，不直接操作数据库。
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

DEFAULT_API = "http://127.0.0.1:8080"
SEG_WORKFLOW_AUTO = "img2vid_minimax_h3"
SEG_WORKFLOW_KEYFRAME = "minimax_h3_firstlast"
TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED", "NEEDS_RECONCILIATION", "UNKNOWN_OUTCOME"}


# --------------------------------------------------------------------------- HTTP


def _request(url: str, *, method: str = "GET", data: bytes | None = None, headers: dict | None = None):
    req = urllib.request.Request(url, data=data, method=method)
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"{method} {url} -> HTTP {exc.code}: {detail[:500]}") from exc
    if not raw:
        return None
    return json.loads(raw.decode("utf-8"))


def _upload_image(api: str, path: Path) -> str:
    """把本地图片上传到 ComfyUI input，返回文件名。"""
    boundary = "----aieb" + uuid.uuid4().hex
    ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
        f"Content-Type: {ctype}\r\n\r\n"
    ).encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    data = _request(
        f"{api}/api/v1/comfyui/input-images",
        method="POST",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    items = (data or {}).get("detail") or data or {}
    name = items.get("filename") or items.get("name")
    if not name:
        raise RuntimeError(f"上传图片未返回文件名: {json.dumps(data, ensure_ascii=False)[:300]}")
    return str(name)


def _submit_segment(api: str, *, workflow_id: str, params: dict) -> str:
    payload = {
        "mode": "img2vid" if workflow_id == SEG_WORKFLOW_AUTO else "text2vid",
        "workflow_id": workflow_id,
        "parameters": params,
        "auto_approve": True,
    }
    data = _request(
        f"{api}/api/v1/generate",
        method="POST",
        data=json.dumps(payload, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json"},
    )
    task_id = (data or {}).get("task_id")
    if not task_id:
        raise RuntimeError(f"提交生成任务失败: {json.dumps(data, ensure_ascii=False)[:300]}")
    return str(task_id)


def _wait_task(api: str, task_id: str, *, timeout_seconds: int = 3600) -> dict:
    started = time.time()
    last = ""
    while time.time() - started < timeout_seconds:
        data = _request(f"{api}/api/v1/tasks/{task_id}")
        task = (data or {}).get("task") or data or {}
        status = str(task.get("status") or "")
        if status != last:
            print(f"    [{task_id}] {status}", flush=True)
            last = status
        if status in TERMINAL:
            return task
        time.sleep(5)
    raise TimeoutError(f"任务 {task_id} 超过 {timeout_seconds}s 未结束")


def _segment_video(task: dict) -> Path:
    """从任务步骤输出里找到这一段的 MP4。"""
    for step in task.get("steps") or []:
        output = step.get("output") or {}
        stored = output.get("stored_path")
        if stored and str(stored).lower().endswith((".mp4", ".webm", ".mov")):
            return Path(stored)
        for item in output.get("outputs") or []:
            path = item.get("stored_path")
            if path and str(path).lower().endswith((".mp4", ".webm", ".mov")):
                return Path(path)
    raise RuntimeError(f"任务 {task.get('task_id')} 未找到视频产物")


# --------------------------------------------------------------------------- ffmpeg


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("未找到 ffmpeg，请把 ffmpeg 加入 PATH")
    return exe


def _extract_last_frame(video: Path, target: Path) -> Path:
    """取视频最后一帧（先退一小段定位，再取该位置后的第一帧）。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        _ffmpeg(), "-y", "-sseof", "-0.5", "-i", str(video),
        "-vsync", "0", "-update", "1", "-q:v", "2", str(target),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if not target.exists():
        # 兜底：部分编码不支持 -sseof，直接取整个视频的最后一帧
        cmd = [_ffmpeg(), "-y", "-i", str(video), "-update", "1", "-q:v", "2", str(target)]
        result = subprocess.run(cmd, capture_output=True, text=True)
    if not target.exists():
        raise RuntimeError(f"抽尾帧失败: {result.stderr[-500:]}")
    return target


def _probe(video: Path) -> dict:
    exe = shutil.which("ffprobe")
    if not exe:
        return {}
    out = subprocess.run(
        [exe, "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=nb_read_frames,r_frame_rate,width,height",
         "-show_entries", "format=duration", "-of", "json", str(video)],
        capture_output=True, text=True,
    )
    try:
        return json.loads(out.stdout)
    except Exception:
        return {}


def _concat(videos: list[Path], target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    list_file = target.with_suffix(".concat.txt")
    lines = []
    for item in videos:
        posix = str(item.resolve()).replace("\\", "/").replace("'", r"'\''")
        lines.append(f"file '{posix}'")
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    base = [_ffmpeg(), "-y", "-f", "concat", "-safe", "0", "-i", str(list_file)]
    copy_cmd = base + ["-c", "copy", "-movflags", "+faststart", str(target)]
    result = subprocess.run(copy_cmd, capture_output=True, text=True)
    if result.returncode != 0 or not target.exists():
        print("  · 无损拼接失败，改用统一重编码（可能损失少量画质）", flush=True)
        reencode = base + [
            "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(target),
        ]
        result = subprocess.run(reencode, capture_output=True, text=True)
    if result.returncode != 0 or not target.exists():
        raise RuntimeError(f"拼接失败: {result.stderr[-800:]}")
    list_file.unlink(missing_ok=True)
    return target


# --------------------------------------------------------------------------- main


def _read_prompts(args) -> list[str]:
    if args.prompts_file:
        raw = Path(args.prompts_file).read_text(encoding="utf-8")
        if "\n---" in raw or raw.startswith("---"):
            # 多行模式：段与段之间用单独一行 "---" 分隔
            import re as _re
            blocks = _re.split(r"^---\s*$", raw, flags=_re.M)
            prompts = []
            for block in blocks:
                text = "\n".join(
                    ln for ln in (ln.strip() for ln in block.splitlines())
                    if ln and not ln.startswith("#")
                ).strip()
                if text:
                    prompts.append(text)
        else:
            lines = [ln.strip() for ln in raw.splitlines()]
            prompts = [ln for ln in lines if ln and not ln.startswith("#")]
    else:
        prompts = [args.prompt1, args.prompt2, args.prompt3]
    if len(prompts) != 3 or not all(prompts):
        raise SystemExit("需要正好 3 段提示词（--prompts-file 三行，或 --prompt1/2/3）")
    return prompts


def main() -> int:
    parser = argparse.ArgumentParser(description="MiniMax H3 24 秒三段尾帧串联")
    parser.add_argument("--api", default=os.environ.get("AIUE_API", DEFAULT_API))
    parser.add_argument("--mode", choices=["auto", "keyframe"], default="auto")
    parser.add_argument("--first", help="auto 模式：开场关键帧（本地图片）")
    parser.add_argument("--keyframes", nargs=4, help="keyframe 模式：K0 K1 K2 K3 四张本地图片")
    parser.add_argument("--prompts-file")
    parser.add_argument("--prompt1")
    parser.add_argument("--prompt2")
    parser.add_argument("--prompt3")
    parser.add_argument("--duration", type=float, default=8.0, help="每段秒数，默认 8（=192 帧）")
    parser.add_argument("--width", type=int, default=480)
    parser.add_argument("--height", type=int, default=864)
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--lora-strength", type=float, default=0.75)
    parser.add_argument("--seed", type=int, default=1001, help="基础种子，三段依次 +101")
    parser.add_argument("--out", required=True, help="最终 24 秒视频路径")
    parser.add_argument("--work-dir", default=None, help="中间产物目录，默认与 --out 同级的 _chain")
    parser.add_argument("--dry-run", action="store_true", help="只校验参数与文件，不提交生成")
    args = parser.parse_args()

    prompts = _read_prompts(args)
    out_path = Path(args.out)
    work = Path(args.work_dir) if args.work_dir else out_path.parent / "_chain"
    work.mkdir(parents=True, exist_ok=True)

    if args.mode == "auto":
        if not args.first:
            raise SystemExit("auto 模式需要 --first 开场关键帧")
        first = Path(args.first)
        if not first.exists():
            raise SystemExit(f"找不到首帧文件: {first}")
        workflow_id = SEG_WORKFLOW_AUTO
        print(f"模式 auto：{workflow_id}，首帧 {first.name}")
    else:
        if not args.keyframes:
            raise SystemExit("keyframe 模式需要 --keyframes K0 K1 K2 K3")
        keys = [Path(p) for p in args.keyframes]
        for item in keys:
            if not item.exists():
                raise SystemExit(f"找不到关键帧: {item}")
        workflow_id = SEG_WORKFLOW_KEYFRAME
        print(f"模式 keyframe：{workflow_id}，关键帧 {[p.name for p in keys]}")

    for idx, text in enumerate(prompts, start=1):
        print(f"  段{idx} 提示词：{text[:60]}{'…' if len(text) > 60 else ''}")
    if args.dry_run:
        print("dry-run：参数与文件校验通过，未提交生成任务。")
        return 0

    videos: list[Path] = []
    current_first_name: str | None = None

    if args.mode == "auto":
        current_first_name = _upload_image(args.api, Path(args.first))
        print(f"· 首帧已上传：{current_first_name}")

    for idx in range(3):
        print(f"\n=== 第 {idx + 1}/3 段 ===", flush=True)
        params = {
            "prompt": prompts[idx],
            "duration": args.duration,
            "width": args.width,
            "height": args.height,
            "steps": args.steps,
            "lora_strength": args.lora_strength,
            "seed": args.seed + 101 * idx,
        }
        if args.mode == "auto":
            params["image"] = current_first_name
        else:
            first_key, last_key = Path(args.keyframes[idx]), Path(args.keyframes[idx + 1])
            params["first_image"] = _upload_image(args.api, first_key)
            params["last_image"] = _upload_image(args.api, last_key)
            print(f"· 首帧 {first_key.name} / 尾帧 {last_key.name} 已上传", flush=True)

        task_id = _submit_segment(args.api, workflow_id=workflow_id, params=params)
        print(f"· 已提交 {task_id}", flush=True)
        task = _wait_task(args.api, task_id)
        if task.get("status") != "SUCCEEDED":
            message = task.get("error_message") or task.get("status")
            print(f"!! 第 {idx + 1} 段失败：{message}", file=sys.stderr)
            return 2

        video = _segment_video(task)
        segment_path = work / f"seg{idx + 1}.mp4"
        shutil.copyfile(video, segment_path)
        videos.append(segment_path)
        info = _probe(segment_path)
        stream = (info.get("streams") or [{}])[0]
        print(
            f"· 段{idx + 1} 完成：{segment_path} "
            f"({stream.get('nb_read_frames', '?')} 帧, {stream.get('width', '?')}x{stream.get('height', '?')})",
            flush=True,
        )

        if args.mode == "auto" and idx < 2:
            last_png = work / f"seg{idx + 1}_last.png"
            _extract_last_frame(segment_path, last_png)
            current_first_name = _upload_image(args.api, last_png)
            print(f"· 段{idx + 1} 尾帧已抽回并上传：{current_first_name}", flush=True)

    final = _concat(videos, out_path)
    info = _probe(final)
    stream = (info.get("streams") or [{}])[0]
    duration = float((info.get("format") or {}).get("duration") or 0)
    fps = stream.get("r_frame_rate") or "24/1"
    print("\n=== 完成 ===")
    print(f"成片：{final}")
    print(f"帧数：{stream.get('nb_read_frames', '?')}  时长：{duration:.2f}s  分辨率：{stream.get('width')}x{stream.get('height')}  帧率：{fps}")
    print(f"中间产物：{work}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
