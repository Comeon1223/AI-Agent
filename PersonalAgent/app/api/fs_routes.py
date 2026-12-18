"""本地目录浏览 API（受控根目录）：会话文件夹关联本地目录时挑选目录用。

允许浏览的根目录由 `PA_FS_ROOTS`（os.pathsep 分隔的绝对路径）配置；
未配置时默认仅允许：当前用户主目录 + 项目根目录。任何越界路径（含符号链接逃逸）返回 403。
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, HTTPException

from ..config import ROOT


def allowed_roots() -> list[Path]:
    """当前允许浏览的根目录（解析后的绝对路径列表）。"""
    raw = os.environ.get("PA_FS_ROOTS", "").strip()
    roots: list[Path] = []
    if raw:
        for part in raw.split(os.pathsep):
            part = part.strip().strip("\"'")
            if not part:
                continue
            try:
                candidate = Path(part).expanduser().resolve()
            except OSError:
                continue
            if candidate.is_dir() and candidate not in roots:
                roots.append(candidate)
    if not roots:
        for candidate in (Path.home(), ROOT):
            try:
                resolved = candidate.expanduser().resolve()
            except OSError:
                continue
            if resolved.is_dir() and resolved not in roots:
                roots.append(resolved)
    return roots


def _within(path: Path, roots: list[Path]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def build_fs_router() -> APIRouter:
    router = APIRouter(tags=["fs"])

    def _resolve(raw: str, roots: list[Path]) -> Path:
        try:
            path = Path(raw).expanduser().resolve()
        except OSError as exc:
            raise HTTPException(400, f"路径无效：{raw}") from exc
        if not path.exists() or not path.is_dir():
            raise HTTPException(400, f"目录不存在：{raw}")
        if not _within(path, roots):
            raise HTTPException(403, "目录不在允许浏览的范围内（可在 .env 中配置 PA_FS_ROOTS）")
        return path

    @router.get("/api/fs/dirs")
    def list_dirs(path: str = "") -> dict:
        """列出某目录下的子目录；path 为空默认主目录（不在允许范围时取第一个允许根）。"""
        roots = allowed_roots()
        if not roots:
            raise HTTPException(500, "未配置可浏览的本地根目录（PA_FS_ROOTS）")

        if path.strip():
            current = _resolve(path.strip(), roots)
        else:
            home = Path.home().resolve()
            current = home if home.is_dir() and _within(home, roots) else roots[0]

        dirs: list[dict[str, str]] = []
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if not entry.is_dir():
                            continue
                        child = Path(entry.path).resolve()
                    except OSError:
                        continue
                    if not _within(child, roots):
                        continue  # 符号链接/挂载点越界，过滤
                    dirs.append({"name": entry.name, "path": str(child)})
        except OSError as exc:
            raise HTTPException(400, f"无法读取目录：{exc}") from exc
        dirs.sort(key=lambda item: item["name"].lower())

        parent = current.parent
        parent_str = str(parent) if parent != current and _within(parent, roots) else ""
        return {
            "path": str(current),
            "parent": parent_str,
            "dirs": dirs[:500],
            "roots": [str(root) for root in roots],
        }

    return router
