"""自定义工具：手工配置的 HTTP 工具。

在「工具」页面填 name / description / method / url，包装成 LangChain 工具，
注册进 ToolRegistry 后 SimpleAgent 可直接调用、WorkflowAgent 可当节点用。
配置持久化到 storage/custom_tools.json，下次启动自动加载。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
from langchain_core.tools import StructuredTool

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class CustomToolError(ValueError):
    """自定义工具配置非法。"""


def validate_spec(spec: dict) -> dict:
    """校验并规范化一份自定义工具配置。"""
    name = str(spec.get("name", "")).strip()
    if not _NAME_RE.match(name):
        raise CustomToolError("工具名只能用字母/数字/下划线，且不能以数字开头")

    url = str(spec.get("url", "")).strip()
    if not url.startswith(("http://", "https://")):
        raise CustomToolError("url 必须是以 http:// 或 https:// 开头")

    method = str(spec.get("method", "GET") or "GET").upper()
    if method not in ("GET", "POST"):
        raise CustomToolError("method 只支持 GET / POST")

    param = str(spec.get("param", "query") or "query").strip() or "query"
    description = str(spec.get("description", "")).strip() or f"调用 {url}"
    return {"name": name, "description": description, "method": method, "url": url, "param": param}


def make_http_tool(spec: dict) -> StructuredTool:
    """把一份 HTTP 工具配置包装成 LangChain 工具。"""
    spec = validate_spec(spec)
    name, description = spec["name"], spec["description"]
    method, url, param = spec["method"], spec["url"], spec["param"]

    def _call(query: str) -> str:
        try:
            if method == "GET":
                resp = httpx.get(url, params={param: query}, timeout=20.0)
            else:
                resp = httpx.post(url, json={param: query}, timeout=20.0)
            resp.raise_for_status()
            return (resp.text or "")[:4000] or "(空响应)"
        except Exception as exc:  # 工具失败不让 Agent 崩掉
            return f"HTTP 工具 {name} 调用失败：{exc}"

    return StructuredTool.from_function(func=_call, name=name, description=description)


class CustomToolStore:
    """自定义工具配置的持久化存储（storage/custom_tools.json）。"""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def load(self) -> list[dict]:
        if not self._path.exists():
            return []
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save(self, specs: list[dict]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(specs, ensure_ascii=False, indent=2), encoding="utf-8")

    def add(self, spec: dict) -> dict:
        spec = validate_spec(spec)
        specs = [s for s in self.load() if s.get("name") != spec["name"]]
        specs.append(spec)
        self._save(specs)
        return spec

    def remove(self, name: str) -> bool:
        specs = self.load()
        kept = [s for s in specs if s.get("name") != name]
        if len(kept) == len(specs):
            return False
        self._save(kept)
        return True

    def get(self, name: str) -> dict | None:
        for spec in self.load():
            if spec.get("name") == name:
                return spec
        return None
