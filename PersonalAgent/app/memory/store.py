"""长期记忆存储：storage/memory.json（用户画像 + 记忆条目）。

- profile：用户画像 / 长期偏好（Markdown 文本，可手动编辑，也可由抽取追加）
- items：结构化记忆条目（preference / fact / decision / event / note）
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

KINDS = ("preference", "fact", "decision", "event", "note")
SOURCES = ("manual", "explicit", "auto")
_TEXT_MAX = 500


def _now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


class MemoryStore:
    """长期记忆文件存储（原子写入）。"""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def path(self) -> Path:
        return self._path

    # ---------- 内部读写 ----------
    def _read(self) -> dict[str, Any]:
        if self._path.exists():
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("profile", "")
                    if not isinstance(data.get("items"), list):
                        data["items"] = []
                    return data
            except Exception:
                pass
        return {"profile": "", "items": []}

    def _write(self, data: dict[str, Any]) -> None:
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._path)

    # ---------- 画像 ----------
    def snapshot(self) -> dict[str, Any]:
        data = self._read()
        return {"profile": str(data.get("profile") or ""), "items": list(data.get("items") or [])}

    def get_profile(self) -> str:
        return str(self._read().get("profile") or "")

    def set_profile(self, text: str) -> str:
        data = self._read()
        data["profile"] = str(text or "").strip()[:4000]
        data["updated_at"] = _now()
        self._write(data)
        return data["profile"]

    # ---------- 条目 ----------
    def list_items(self, kind: str | None = None) -> list[dict[str, Any]]:
        items = [item for item in self._read().get("items") or [] if isinstance(item, dict)]
        if kind:
            items = [item for item in items if item.get("kind") == kind]
        return items

    def add_item(
        self,
        text: str,
        *,
        kind: str = "note",
        importance: int = 3,
        source: str = "manual",
        session_id: str = "",
    ) -> dict[str, Any]:
        clean = re.sub(r"\s+", " ", str(text or "")).strip()
        if not clean:
            raise ValueError("记忆内容不能为空")
        clean = clean[:_TEXT_MAX]
        try:
            imp = int(importance)
        except (TypeError, ValueError):
            imp = 3
        data = self._read()
        item = {
            "id": "mem_" + uuid.uuid4().hex[:8],
            "text": clean,
            "kind": kind if kind in KINDS else "note",
            "importance": max(1, min(5, imp)),
            "source": source if source in SOURCES else "manual",
            "session_id": str(session_id or ""),
            "created_at": _now(),
            "updated_at": _now(),
            "last_used_at": "",
        }
        data["items"].append(item)
        self._write(data)
        return item

    def update_item(self, item_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        data = self._read()
        target = next((it for it in data.get("items") or [] if isinstance(it, dict) and it.get("id") == item_id), None)
        if target is None:
            return None
        if patch.get("text") is not None:
            clean = re.sub(r"\s+", " ", str(patch["text"])).strip()
            if not clean:
                raise ValueError("记忆内容不能为空")
            target["text"] = clean[:_TEXT_MAX]
        if patch.get("kind") is not None:
            if patch["kind"] not in KINDS:
                raise ValueError("记忆类型不合法")
            target["kind"] = patch["kind"]
        if patch.get("importance") is not None:
            try:
                imp = int(patch["importance"])
            except (TypeError, ValueError):
                imp = target.get("importance", 3)
            target["importance"] = max(1, min(5, imp))
        target["updated_at"] = _now()
        self._write(data)
        return target

    def delete_item(self, item_id: str) -> bool:
        data = self._read()
        remaining = [it for it in data.get("items") or [] if not (isinstance(it, dict) and it.get("id") == item_id)]
        if len(remaining) == len(data.get("items") or []):
            return False
        data["items"] = remaining
        self._write(data)
        return True

    def clear_items(self) -> int:
        data = self._read()
        count = len(data.get("items") or [])
        data["items"] = []
        self._write(data)
        return count

    def touch(self, item_ids: list[str]) -> None:
        """记录记忆被检索命中的时间（last_used_at）。"""
        wanted = {item_id for item_id in item_ids if item_id}
        if not wanted:
            return
        data = self._read()
        changed = False
        now = _now()
        for item in data.get("items") or []:
            if isinstance(item, dict) and item.get("id") in wanted:
                item["last_used_at"] = now
                changed = True
        if changed:
            self._write(data)
