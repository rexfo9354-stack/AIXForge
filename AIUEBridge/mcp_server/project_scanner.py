"""UE 项目磁盘扫描 — 供 Web 项目浏览器使用。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SKIP_DIR_NAMES = {
    "Intermediate",
    "DerivedDataCache",
    "Binaries",
    "Saved",
    ".vs",
    ".git",
    ".idea",
    "__pycache__",
    "node_modules",
}

TEXT_EXTENSIONS = {
    ".cpp",
    ".h",
    ".hpp",
    ".c",
    ".cs",
    ".ini",
    ".json",
    ".uproject",
    ".uplugin",
    ".txt",
    ".md",
    ".xml",
    ".yaml",
    ".yml",
    ".build",
    ".target",
    ".md",
}

UE_ASSET_EXTENSIONS = {".uasset", ".umap"}

TOP_GROUPS = (
    ("content", "内容", "Content"),
    ("source", "C++ 类", "Source"),
    ("plugins", "Plugins", "Plugins"),
    ("config", "Config", "Config"),
    ("saved_config", "Saved 配置", "__saved_config__"),
)


@dataclass
class ProjectScannerConfig:
    allow_roots: tuple[Path, ...]
    max_file_bytes: int


class ProjectScannerError(ValueError):
    pass


def _parse_allow_roots(raw: str) -> tuple[Path, ...]:
    if not raw.strip():
        return ()
    roots: list[Path] = []
    for part in raw.replace(";", "\n").splitlines():
        part = part.strip()
        if part:
            roots.append(Path(part).resolve())
    return tuple(roots)


def scanner_config_from_env(
    allow_roots_raw: str = "",
    max_file_bytes: int = 524_288,
) -> ProjectScannerConfig:
    return ProjectScannerConfig(
        allow_roots=_parse_allow_roots(allow_roots_raw),
        max_file_bytes=max_file_bytes,
    )


def validate_project_root(path: str | Path, cfg: ProjectScannerConfig) -> Path:
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise ProjectScannerError(f"不是有效目录: {root}")

    if cfg.allow_roots:
        allowed = any(root == allow or allow in root.parents for allow in cfg.allow_roots)
        if not allowed:
            allowed_list = ", ".join(str(p) for p in cfg.allow_roots)
            raise ProjectScannerError(f"路径不在允许范围内（PROJECT_ALLOW_ROOTS）: {allowed_list}")

    uproject_files = list(root.glob("*.uproject"))
    if not uproject_files:
        raise ProjectScannerError(f"目录下未找到 .uproject 文件: {root}")
    if len(uproject_files) > 1:
        raise ProjectScannerError(
            "目录下有多个 .uproject，请指定具体项目子目录: "
            + ", ".join(p.name for p in uproject_files)
        )
    return root


def resolve_safe_path(root: Path, relative: str) -> Path:
    rel = relative.replace("\\", "/").strip().lstrip("/")
    if not rel or rel in {".", ".."} or ".." in rel.split("/"):
        raise ProjectScannerError("非法相对路径")
    target = (root / rel).resolve()
    root_resolved = root.resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError as exc:
        raise ProjectScannerError("路径超出项目根目录") from exc
    return target


def read_uproject_meta(root: Path) -> dict[str, Any]:
    uproject = next(root.glob("*.uproject"))
    try:
        data = json.loads(uproject.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectScannerError(f"无法读取 {uproject.name}") from exc
    modules = [m.get("Name", "") for m in data.get("Modules", []) if isinstance(m, dict)]
    return {
        "uproject": uproject.name,
        "engine": data.get("EngineAssociation", ""),
        "modules": modules,
    }


def _scan_dir(abs_dir: Path, rel_prefix: str) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    try:
        entries = sorted(abs_dir.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError:
        return nodes

    for entry in entries:
        name = entry.name
        if entry.is_dir() and name in SKIP_DIR_NAMES:
            continue
        rel = f"{rel_prefix}/{name}" if rel_prefix else name
        if entry.is_dir():
            children = _scan_dir(entry, rel)
            nodes.append(
                {
                    "name": name,
                    "rel": rel.replace("\\", "/"),
                    "kind": "dir",
                    "children": children,
                }
            )
        else:
            ext = entry.suffix.lower()
            try:
                size = entry.stat().st_size
            except OSError:
                size = 0
            file_kind = "text"
            if ext in UE_ASSET_EXTENSIONS:
                file_kind = "ue-asset"
            elif ext not in TEXT_EXTENSIONS:
                file_kind = "binary"
            nodes.append(
                {
                    "name": name,
                    "rel": rel.replace("\\", "/"),
                    "kind": "file",
                    "ext": ext,
                    "file_kind": file_kind,
                    "size": size,
                }
            )
    return nodes


def _scan_saved_config(root: Path) -> list[dict[str, Any]]:
    """仅扫描 Saved/Config（编辑器 .ini），跳过 Saved/Logs 等大目录。"""
    saved_cfg = root / "Saved" / "Config"
    if not saved_cfg.is_dir():
        return []
    nodes: list[dict[str, Any]] = []
    try:
        entries = sorted(saved_cfg.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError:
        return nodes
    for entry in entries:
        rel_prefix = f"Saved/Config/{entry.name}"
        if entry.is_dir():
            children = _scan_dir(entry, rel_prefix)
            if children:
                nodes.append(
                    {
                        "name": entry.name,
                        "rel": rel_prefix,
                        "kind": "dir",
                        "children": children,
                    }
                )
        else:
            ext = entry.suffix.lower()
            if ext != ".ini":
                continue
            try:
                size = entry.stat().st_size
            except OSError:
                size = 0
            nodes.append(
                {
                    "name": entry.name,
                    "rel": rel_prefix,
                    "kind": "file",
                    "ext": ext,
                    "file_kind": "text",
                    "size": size,
                }
            )
    return nodes


def scan_project_tree(root: Path) -> dict[str, Any]:
    meta = read_uproject_meta(root)
    groups: list[dict[str, Any]] = []

    for group_id, label, folder_name in TOP_GROUPS:
        if folder_name == "__saved_config__":
            children = _scan_saved_config(root)
            if not children:
                continue
            groups.append(
                {
                    "id": group_id,
                    "label": label,
                    "rel": "Saved/Config",
                    "kind": "dir",
                    "children": children,
                }
            )
            continue
        folder = root / folder_name
        if not folder.is_dir():
            continue
        groups.append(
            {
                "id": group_id,
                "label": label,
                "rel": folder_name,
                "kind": "dir",
                "children": _scan_dir(folder, folder_name),
            }
        )

    root_files: list[dict[str, Any]] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_dir() or entry.name.startswith("."):
            continue
        ext = entry.suffix.lower()
        if ext not in TEXT_EXTENSIONS and ext not in {".sln"}:
            continue
        try:
            size = entry.stat().st_size
        except OSError:
            size = 0
        fk = "text" if ext in TEXT_EXTENSIONS or ext == ".sln" else "binary"
        root_files.append(
            {
                "name": entry.name,
                "rel": entry.name,
                "kind": "file",
                "ext": ext,
                "file_kind": fk,
                "size": size,
            }
        )

    return {
        "name": root.name,
        "root": str(root),
        "uproject": meta["uproject"],
        "engine": meta["engine"],
        "modules": meta["modules"],
        "groups": groups,
        "root_files": root_files,
    }


def content_rel_to_game_path(relative: str) -> str | None:
    rel = relative.replace("\\", "/")
    if not rel.lower().startswith("content/"):
        return None
    asset_rel = rel[len("Content/") :]
    if not asset_rel.lower().endswith((".uasset", ".umap")):
        return None
    package = "/Game/" + asset_rel.rsplit(".", 1)[0]
    asset_name = package.split("/")[-1]
    return f"{package}.{asset_name}"


def read_project_text_file(root: Path, relative: str, cfg: ProjectScannerConfig) -> dict[str, Any]:
    target = resolve_safe_path(root, relative)
    if not target.is_file():
        raise ProjectScannerError(f"文件不存在: {relative}")

    ext = target.suffix.lower()
    if ext in UE_ASSET_EXTENSIONS:
        game_path = content_rel_to_game_path(relative)
        raise ProjectScannerError(
            f"UE 资产为二进制文件，请通过 UE 插件读取"
            + (f"（/Game 路径: {game_path}）" if game_path else "")
        )
    if ext not in TEXT_EXTENSIONS:
        raise ProjectScannerError(f"不支持预览的文件类型: {ext or '(无扩展名)'}")

    size = target.stat().st_size
    if size > cfg.max_file_bytes:
        raise ProjectScannerError(
            f"文件过大（{size} 字节），上限 {cfg.max_file_bytes} 字节"
        )

    for encoding in ("utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "gbk", "latin-1"):
        try:
            content = target.read_text(encoding=encoding)
            return {
                "rel": relative.replace("\\", "/"),
                "name": target.name,
                "ext": ext,
                "size": size,
                "encoding": encoding,
                "content": content,
            }
        except UnicodeDecodeError:
            continue
    raise ProjectScannerError("无法解码文件内容")
