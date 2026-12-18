"""多智能体工作流管理 API：多套工作流（库）+ 保存/新建/删除/激活/恢复默认/模板。"""

from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException

from ..security import protect_secret
from ..workflows.definition import (
    WorkflowDef,
    default_workflow,
    novel_workflow,
    parse_workflow,
    supervisor_workflow,
    template_list,
)
from .state import AppState, refresh_agents


def _masked_dump(workflow: WorkflowDef) -> dict:
    """返回给前端的定义：节点/主管 api_key 脱敏（只回 has_api_key）。"""
    data = workflow.model_dump()
    for node in data["nodes"]:
        model = node["model"]
        key = model.get("api_key") or ""
        model["api_key"] = ""
        model["has_api_key"] = bool(key)
    sup = data.get("supervisor") or {}
    sup_model = sup.get("model") or {}
    sup_key = sup_model.get("api_key") or ""
    sup_model["api_key"] = ""
    sup_model["has_api_key"] = bool(sup_key)
    sup["model"] = sup_model
    data["supervisor"] = sup
    return data


def _summary(state: AppState, workflow_id: str, workflow: WorkflowDef) -> dict:
    norm = workflow.normalized()
    layers = norm.layers()
    return {
        "id": workflow_id,
        "workflow": _masked_dump(norm),
        "orchestration": norm.orchestration,
        "node_count": len(norm.nodes),
        "edge_count": len(norm.edges) if norm.orchestration == "graph" else 0,
        "layers": [[{"id": n.id, "name": n.display_name()} for n in layer] for layer in layers],
    }


def _inherit_api_keys(new: WorkflowDef, old: WorkflowDef) -> WorkflowDef:
    """保存时节点/主管 api_key 留空 = 沿用已保存的 key。"""
    old_keys = {n.id: n.model.api_key for n in old.nodes if n.model.api_key}
    nodes = []
    for node in new.nodes:
        if not node.model.api_key and node.id in old_keys:
            node = node.model_copy(
                update={"model": node.model.model_copy(update={"api_key": old_keys[node.id]})}
            )
        nodes.append(node)
    sup = new.supervisor
    if not sup.model.api_key.strip() and old.supervisor.model.api_key.strip():
        sup = sup.model_copy(
            update={"model": sup.model.model_copy(update={"api_key": old.supervisor.model.api_key})}
        )
    return new.model_copy(update={"nodes": nodes, "supervisor": sup})


def _protect_secrets(workflow: WorkflowDef) -> WorkflowDef:
    """保存前把明文 api_key 换成 @env:NAME 引用，确保机密不落进 workflows.json。"""
    nodes = []
    for node in workflow.nodes:
        key = node.model.api_key.strip()
        if key:
            ref = protect_secret(key)
            if ref != node.model.api_key:
                node = node.model_copy(
                    update={"model": node.model.model_copy(update={"api_key": ref})}
                )
        nodes.append(node)
    sup = workflow.supervisor
    sup_key = sup.model.api_key.strip()
    if sup_key:
        ref = protect_secret(sup_key)
        if ref != sup.model.api_key:
            sup = sup.model_copy(
                update={"model": sup.model.model_copy(update={"api_key": ref})}
            )
    return workflow.model_copy(update={"nodes": nodes, "supervisor": sup})


def build_workflow_router(state: AppState) -> APIRouter:
    router = APIRouter(tags=["workflow"])

    def _check_tools(workflow: WorkflowDef) -> None:
        missing = [t for n in workflow.nodes for t in n.tools if state.registry.get(t) is None]
        if missing:
            names = "、".join(dict.fromkeys(missing))
            raise HTTPException(400, f"节点引用了未注册的工具：{names}（可先在「工具」页注册或连接 MCP）")

    def _exists(workflow_id: str) -> bool:
        return any(item["id"] == workflow_id for item in state.workflow_store.items())

    # ---------- 工作流库 ----------
    @router.get("/api/workflows")
    def list_workflows() -> dict:
        return {
            "items": state.workflow_store.items(),
            "active_id": state.workflow_store.active_id(),
        }

    @router.post("/api/workflows")
    def create_workflow(body: dict | None = Body(default=None)) -> dict:
        body = body or {}
        name = str(body.get("name") or "").strip() or "新工作流"
        template_id = str(body.get("template") or "").strip()
        template = {
            "research": default_workflow(),
            "novel": novel_workflow(),
            "supervisor": supervisor_workflow(),
        }.get(template_id)
        try:
            workflow_id, workflow = state.workflow_store.create(name=name, template=template)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        workflow = parse_workflow(workflow.model_dump())
        refresh_agents(state)
        return {"ok": True, **_summary(state, workflow_id, workflow)}

    @router.delete("/api/workflows/{workflow_id}")
    def delete_workflow(workflow_id: str) -> dict:
        try:
            state.workflow_store.delete(workflow_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        refresh_agents(state)
        return {
            "ok": True,
            "items": state.workflow_store.items(),
            "active_id": state.workflow_store.active_id(),
        }

    @router.post("/api/workflows/{workflow_id}/activate")
    def activate_workflow(workflow_id: str) -> dict:
        try:
            state.workflow_store.set_active(workflow_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        refresh_agents(state)
        return {"ok": True, "active_id": state.workflow_store.active_id()}

    # ---------- 单套工作流读写 ----------
    @router.get("/api/workflow")
    def get_workflow(id: str | None = None) -> dict:
        if id:
            try:
                workflow = state.workflow_store.load(id)
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc
            return _summary(state, id, workflow)
        return _summary(state, state.workflow_store.active_id(), state.workflow_store.load())

    @router.get("/api/workflow/templates")
    def list_templates() -> dict:
        return {"templates": template_list()}

    @router.put("/api/workflow")
    def update_workflow(body: dict) -> dict:
        workflow_id = str(body.get("id") or "").strip() or None
        if workflow_id and not _exists(workflow_id):
            raise HTTPException(404, f"工作流不存在：{workflow_id}")
        try:
            workflow = parse_workflow(body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        _check_tools(workflow)

        try:
            old = state.workflow_store.load(workflow_id)
        except KeyError:
            old = None
        if old is not None:
            workflow = _inherit_api_keys(workflow, old)
        try:
            workflow = _protect_secrets(workflow)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        try:
            saved_id = state.workflow_store.save(workflow, workflow_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        refresh_agents(state)
        return {"ok": True, **_summary(state, saved_id, workflow)}

    @router.post("/api/workflow/reset")
    def reset_workflow(id: str | None = None, body: dict | None = Body(default=None)) -> dict:
        target = id or str((body or {}).get("id") or "").strip() or None
        if target and not _exists(target):
            raise HTTPException(404, f"工作流不存在：{target}")
        try:
            workflow = state.workflow_store.reset(target)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        refresh_agents(state)
        return {"ok": True, **_summary(state, target or state.workflow_store.active_id(), workflow)}

    return router
