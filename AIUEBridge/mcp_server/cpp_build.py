"""把受控的 Actor 类写入游戏模块，并调用固定的 UBT 命令编译编辑器目标。

不接受调用方传入的编译命令、编译参数或任意路径。写入范围只限
`Source/AIUEBridgeTest`。`confirm` 不是 true 时不写文件、不启动编译。
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from observability.errors import AppError

_CLASS_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9]{1,40}$")
_MODULE_NAME = "AIUEBridgeTest"
_BUILD_TARGET = "AIUEBridgeTestEditor"


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def module_dir(root: Path | None = None) -> Path:
    base = (root or project_root()).resolve()
    folder = (base / "Source" / _MODULE_NAME).resolve()
    try:
        folder.relative_to(base)
    except ValueError as exc:
        raise AppError(400, "PATH_OUTSIDE_CONTENT", "模块目录超出项目根") from exc
    if not folder.is_dir():
        raise AppError(400, "PATH_OUTSIDE_CONTENT", f"游戏模块不存在: {folder}")
    return folder


def _require_confirm(confirm: bool, action: str) -> None:
    if confirm is not True:
        raise AppError(400, "CONFIRM_REQUIRED", f"{action} 会改动工程；需要 confirm=true")


def _class_name(class_name: str) -> str:
    name = (class_name or "").strip()
    if not _CLASS_NAME.match(name):
        raise AppError(400, "VALIDATION_ERROR", "class_name 只能是字母开头的标识符")
    return name


def _render(class_name: str) -> tuple[str, str]:
    ue_class = f"A{class_name}"
    header = f"""#pragma once

#include "GameFramework/Actor.h"
#include "{class_name}.generated.h"

UCLASS()
class AIUEBRIDGETEST_API {ue_class} : public AActor
{{
	GENERATED_BODY()

public:
	{ue_class}();
}};
"""
    source = f"""#include "{class_name}.h"

{ue_class}::{ue_class}()
{{
	PrimaryActorTick.bCanEverTick = false;
}}
"""
    return header, source


def write_actor_class(
    class_name: str,
    *,
    confirm: bool,
    overwrite: bool = False,
    root: Path | None = None,
) -> dict[str, Any]:
    """写入 `{class_name}.h/.cpp`。文件已存在且 overwrite 不为 true 时拒绝。"""
    _require_confirm(confirm, "写入 C++")
    name = _class_name(class_name)
    folder = module_dir(root)
    header_path = (folder / f"{name}.h").resolve()
    source_path = (folder / f"{name}.cpp").resolve()
    header_path.relative_to(folder)
    source_path.relative_to(folder)
    existing = [path.name for path in (header_path, source_path) if path.exists()]
    if existing and not overwrite:
        raise AppError(
            409,
            "ASSET_EXISTS",
            f"文件已存在: {', '.join(existing)}；需要 overwrite=true",
        )
    header, source = _render(name)
    header_path.write_text(header, encoding="utf-8", newline="\n")
    source_path.write_text(source, encoding="utf-8", newline="\n")
    return {
        "class_name": name,
        "ue_class": f"A{name}",
        "header": str(header_path),
        "source": str(source_path),
        "overwrite": bool(existing),
    }


def build_editor_target(*, confirm: bool, root: Path | None = None) -> dict[str, Any]:
    """用固定参数编译 AIUEBridgeTestEditor。不拼接调用方提供的命令。"""
    _require_confirm(confirm, "触发 UBT")
    base = (root or project_root()).resolve()
    project = base / "AIUEBridgeTest.uproject"
    if not project.is_file():
        raise AppError(400, "PROJECT_NOT_LOADED", f"找不到项目文件: {project}")
    bat = Path(os.environ.get(
        "UE_BUILD_BAT",
        r"D:\ProgramFiles\Epic Games\UE_5.3\Engine\Build\BatchFiles\Build.bat",
    ))
    if not bat.is_file():
        raise AppError(400, "BUILD_TOOL_MISSING", f"找不到 Build.bat: {bat}")
    command = [
        str(bat),
        _BUILD_TARGET,
        "Win64",
        "Development",
        f"-Project={project}",
        "-WaitMutex",
    ]
    completed = subprocess.run(
        command,
        cwd=str(base),
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    output = ((completed.stdout or "") + (completed.stderr or ""))[-4000:]
    if completed.returncode != 0:
        raise AppError(
            500,
            "BUILD_FAILED",
            f"UBT 退出码 {completed.returncode}",
            details={"returncode": completed.returncode, "output": output},
        )
    return {"target": _BUILD_TARGET, "returncode": 0, "output": output}
