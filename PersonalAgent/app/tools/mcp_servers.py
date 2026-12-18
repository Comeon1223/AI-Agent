"""多 MCP 服务配置：定义、校验与持久化（storage/mcp_servers.json）。

首次创建时从旧 .env 的单组 PA_MCP_* 字段迁移出一个服务（兼容老配置）。
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel

TransportName = Literal["stdio", "sse", "streamable_http"]

_TRANSPORT_ALIASES = {
    "stdio": "stdio",
    "sse": "sse",
    "streamable_http": "streamable_http",
    "streamable-http": "streamable_http",
    "http": "streamable_http",
}
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _new_id() -> str:
    return "mcp_" + uuid.uuid4().hex[:6]


class MCPServerDef(BaseModel):
    """一个 MCP 服务配置。"""

    id: str = ""
    name: str = ""
    transport: TransportName = "streamable_http"
    command: str = ""  # stdio 用
    url: str = ""  # sse / streamable_http 用
    enabled: bool = True  # 启动时是否自动连接


def normalize_server(data: dict[str, Any], defaults: dict[str, Any] | None = None) -> MCPServerDef:
    """合并默认值并校验，返回规范化后的定义；不合法抛 ValueError（中文提示）。"""
    merged: dict[str, Any] = {**(defaults or {})}
    for key, value in (data or {}).items():
        if value is not None:
            merged[key] = value

    server_id = str(merged.get("id") or "").strip()
    if server_id and not _ID_RE.match(server_id):
        raise ValueError("MCP 服务 id 不合法（仅支持字母、数字、下划线、短横线，最长 64 位）")

    transport = _TRANSPORT_ALIASES.get(str(merged.get("transport") or "streamable_http").strip().lower())
    if transport is None:
        raise ValueError("MCP 传输方式只支持 stdio / sse / streamable_http")

    command = str(merged.get("command") or "").strip()
    url = str(merged.get("url") or "").strip()
    if transport == "stdio":
        url = ""
        if not command:
            raise ValueError("stdio 方式需要填写启动命令（command）")
    else:
        command = ""
        if not url:
            raise ValueError("远程 MCP 服务需要填写服务地址（url）")
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("MCP 服务地址需以 http:// 或 https:// 开头")

    name = str(merged.get("name") or "").strip()
    if not name:
        name = urlparse(url).netloc if url else f"MCP 服务（{command[:24]}）"
    return MCPServerDef(
        id=server_id,
        name=name[:60],
        transport=transport,  # type: ignore[arg-type]
        command=command,
        url=url,
        enabled=bool(merged.get("enabled", True)),
    )


class MCPServerStore:
    """MCP 服务列表持久化：storage/mcp_servers.json（{"items": [...]}）。"""

    def __init__(self, path: Path, legacy: Any | None = None) -> None:
        self._path = Path(path)
        self._legacy = legacy

    # ---------- 内部读写 ----------
    def _seed_items(self) -> list[MCPServerDef]:
        """首次初始化：把旧 .env 的单组 MCP 配置迁移成一个服务。"""
        legacy = self._legacy
        if legacy is None:
            return []
        transport = str(getattr(legacy, "mcp_transport", "") or "").strip().lower()
        if not transport:
            return []
        url = str(
            getattr(legacy, "mcp_http_url", "") if transport != "sse" else getattr(legacy, "mcp_sse_url", "") or ""
        ).strip()
        command = str(getattr(legacy, "mcp_stdio_command", "") or "").strip()
        try:
            server = normalize_server(
                {"id": "legacy", "transport": transport, "command": command, "url": url, "enabled": True}
            )
        except ValueError:
            return []
        return [server]

    def _read(self) -> list[MCPServerDef]:
        if self._path.exists():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                items: list[MCPServerDef] = []
                for index, item in enumerate(raw.get("items") or []):
                    try:
                        data = dict(item or {})
                        if not str(data.get("id") or "").strip():
                            data["id"] = _new_id()
                        items.append(normalize_server(data))
                    except Exception:
                        continue  # 坏条目跳过，不影响其他服务
                return items
            except Exception:
                pass
        items = self._seed_items()
        self._write(items)
        return items

    def _write(self, items: list[MCPServerDef]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        payload = {"items": [item.model_dump() for item in items]}
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._path)

    # ---------- 查询 ----------
    def list(self) -> list[MCPServerDef]:
        return self._read()

    def get(self, server_id: str) -> MCPServerDef | None:
        return next((item for item in self._read() if item.id == server_id), None)

    # ---------- 修改 ----------
    def add(self, data: dict[str, Any]) -> MCPServerDef:
        items = self._read()
        payload = dict(data or {})
        server_id = str(payload.get("id") or "").strip()
        if server_id:
            if any(item.id == server_id for item in items):
                raise ValueError(f"MCP 服务 id 已存在：{server_id}")
        else:
            payload["id"] = _new_id()
            while any(item.id == payload["id"] for item in items):
                payload["id"] = _new_id()
        server = normalize_server(payload)
        items.append(server)
        self._write(items)
        return server

    def update(self, server_id: str, patch: dict[str, Any]) -> MCPServerDef:
        items = self._read()
        existing = next((item for item in items if item.id == server_id), None)
        if existing is None:
            raise KeyError(f"MCP 服务不存在：{server_id}")
        merged = existing.model_dump()
        merged.update({k: v for k, v in (patch or {}).items() if v is not None})
        merged["id"] = server_id
        server = normalize_server(merged)
        self._write([server if item.id == server_id else item for item in items])
        return server

    def remove(self, server_id: str) -> bool:
        items = self._read()
        remaining = [item for item in items if item.id != server_id]
        if len(remaining) == len(items):
            return False
        self._write(remaining)
        return True
