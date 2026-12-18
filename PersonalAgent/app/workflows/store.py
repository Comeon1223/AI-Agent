"""工作流库的持久化存储（storage/workflows.json，兼容旧的 storage/workflow.json）。

一个库 = 多套工作流 + 当前激活 id；首次启动自动迁移旧单工作流文件，并附带默认「研究与写作」与「小说创作」两套示例。
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from .definition import (
    WorkflowDef,
    WorkflowNodeDef,
    default_workflow,
    novel_workflow,
    parse_workflow,
)

_ACTIVE = "active_id"


def _new_id() -> str:
    return "wf_" + uuid.uuid4().hex[:8]


class WorkflowStore:
    """多智能体工作流库：多套工作流 + 当前激活 id。"""

    def __init__(self, path: Path, legacy_path: Path | None = None) -> None:
        self._path = Path(path)
        self._legacy = Path(legacy_path) if legacy_path else None

    # ---------- 内部读写 ----------
    def _seed(self) -> dict:
        """首次初始化：内置两套模板（研究/小说）。

        旧的单工作流文件 workflow.json：内容匹配某个模板 → 覆盖对应模板（保留用户改动）；否则追加为自定义工作流。
        """
        research_tpl = default_workflow()
        novel_tpl = novel_workflow()
        items = [
            {"id": "research", "workflow": research_tpl.model_dump()},
            {"id": "novel", "workflow": novel_tpl.model_dump()},
        ]
        active = "research"
        if self._legacy and self._legacy.exists():
            try:
                old = parse_workflow(json.loads(self._legacy.read_text(encoding="utf-8")))
            except Exception:
                old = None
            if old is not None:
                if old.name == novel_tpl.name:
                    items[1]["workflow"] = old.model_dump()
                    active = "novel"
                elif old.name == research_tpl.name:
                    items[0]["workflow"] = old.model_dump()
                else:
                    items.append({"id": _new_id(), "workflow": old.model_dump()})
        return {_ACTIVE: active, "items": items}

    def _read(self) -> dict:
        if self._path.exists():
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("items"), list) and data["items"]:
                    return data
            except Exception:
                pass
        data = self._seed()
        self._write(data)
        return data

    def _write(self, data: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _find(data: dict, workflow_id: str | None) -> dict | None:
        items = data.get("items") or []
        if workflow_id:
            return next((item for item in items if item.get("id") == workflow_id), None)
        active = data.get(_ACTIVE)
        for item in items:
            if item.get("id") == active:
                return item
        return items[0] if items else None

    # ---------- 查询 ----------
    def items(self) -> list[dict]:
        """工作流列表（给前端下拉/选择用）。"""
        data = self._read()
        active = data.get(_ACTIVE)
        result: list[dict] = []
        for item in data.get("items") or []:
            try:
                wf = parse_workflow(item.get("workflow") or {})
            except Exception:
                continue
            result.append(
                {
                    "id": item.get("id"),
                    "name": wf.name,
                    "orchestration": wf.orchestration,
                    "node_count": len(wf.nodes),
                    # 主管编排不使用连线：即使保留了切换模式前的旧连线，也不对外算作有效连线
                    "edge_count": len(wf.edges) if wf.orchestration == "graph" else 0,
                    "active": item.get("id") == active,
                }
            )
        return result

    def active_id(self) -> str:
        item = self._find(self._read(), None)
        return str(item["id"]) if item else "research"

    def load(self, workflow_id: str | None = None) -> WorkflowDef:
        """读取指定/激活的工作流；指定 id 不存在抛 KeyError；内容坏了回落默认。"""
        data = self._read()
        item = self._find(data, workflow_id)
        if item is None:
            if workflow_id:
                raise KeyError(f"工作流不存在：{workflow_id}")
            return default_workflow()
        try:
            return parse_workflow(item.get("workflow") or {})
        except Exception:
            return default_workflow()

    # ---------- 修改 ----------
    @staticmethod
    def _ensure_unique_name(data: dict, name: str, self_id: str | None = None) -> None:
        """同名检查：除自己外，不允许与库中其它工作流同名（避免下拉里出现两个同名流程）。"""
        clean = (name or "").strip()
        if not clean:
            return
        for item in data.get("items") or []:
            if item.get("id") == self_id:
                continue
            other = str((item.get("workflow") or {}).get("name") or "").strip()
            if other == clean:
                raise ValueError(f"已存在同名工作流「{clean}」，请修改名称后再保存")

    def save(self, workflow: WorkflowDef, workflow_id: str | None = None) -> str:
        """保存到指定 id（缺省为激活 id；不存在则新建）。返回 id。同名会抛 ValueError。"""
        data = self._read()
        target = self._find(data, workflow_id)
        target_id = str(target["id"]) if target else str(workflow_id or _new_id())
        self._ensure_unique_name(data, workflow.name, target_id)
        if target is None:
            target = {"id": target_id, "workflow": {}}
            data.setdefault("items", []).append(target)
        target["workflow"] = workflow.model_dump()
        if not data.get(_ACTIVE):
            data[_ACTIVE] = target["id"]
        self._write(data)
        return target_id

    def create(self, name: str = "新工作流", template: WorkflowDef | None = None) -> tuple[str, WorkflowDef]:
        """新建工作流（默认单节点可运行；可指定模板）。不切换激活。同名会抛 ValueError。"""
        data = self._read()
        new_id = _new_id()
        clean_name = (name or "").strip() or (template.name if template is not None else "新工作流")
        self._ensure_unique_name(data, clean_name, None)
        if template is None:
            node_id = "node_" + uuid.uuid4().hex[:6]
            workflow = WorkflowDef(
                name=clean_name,
                nodes=[WorkflowNodeDef(id=node_id, name="节点1")],
                starts=[node_id],
            ).normalized()
        else:
            workflow = template.model_copy(update={"name": clean_name}).normalized()
        data.setdefault("items", []).append({"id": new_id, "workflow": workflow.model_dump()})
        self._write(data)
        return new_id, workflow

    def delete(self, workflow_id: str) -> None:
        data = self._read()
        items = data.get("items") or []
        if not any(item.get("id") == workflow_id for item in items):
            raise KeyError(f"工作流不存在：{workflow_id}")
        if len(items) <= 1:
            raise ValueError("至少保留一个工作流")
        data["items"] = [item for item in items if item.get("id") != workflow_id]
        if data.get(_ACTIVE) == workflow_id:
            data[_ACTIVE] = data["items"][0]["id"]
        self._write(data)

    def set_active(self, workflow_id: str) -> None:
        data = self._read()
        if not any(item.get("id") == workflow_id for item in data.get("items") or []):
            raise KeyError(f"工作流不存在：{workflow_id}")
        data[_ACTIVE] = workflow_id
        self._write(data)

    def reset(self, workflow_id: str | None = None) -> WorkflowDef:
        """恢复默认：小说模板恢复小说，其它恢复研究与写作模板。"""
        target_id = workflow_id or self.active_id()
        workflow = novel_workflow() if target_id == "novel" else default_workflow()
        self.save(workflow, target_id)
        return workflow
