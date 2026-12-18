"""FastAPI 应用工厂。"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from ..config import ROOT
from ..logging_config import setup_logging
from .config_routes import build_config_router
from .controller import ChatController
from .fs_routes import build_fs_router
from .knowledge_routes import build_knowledge_router
from .memory_routes import build_memory_router
from .mcp_routes import build_mcp_router
from .session_routes import build_session_router
from .state import AppState
from .tools_routes import build_tools_router
from .workflow_routes import build_workflow_router

_ASSETS_DIR = ROOT / "frontend" / "dist" / "assets"
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _install_request_guard(app: FastAPI) -> None:
    """本机接口防护：

    - 所有 /api/* 写操作必须带 `X-PA-Client: 1`（跨站表单/普通跨域 fetch 无法伪造该头，
      且无 CORS 预检，浏览器跨站请求会被拦截）
    - 若浏览器带 Origin / Sec-Fetch-Site，必须同源
    """

    @app.middleware("http")
    async def api_guard(request, call_next):
        if request.method in _UNSAFE_METHODS and request.url.path.startswith("/api/"):
            if request.headers.get("x-pa-client") != "1":
                return JSONResponse(
                    status_code=403,
                    content={"detail": "缺少本地客户端标识（X-PA-Client: 1），已拒绝请求"},
                )
            sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
            if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
                return JSONResponse(status_code=403, content={"detail": "拒绝跨站请求"})
            origin = (request.headers.get("origin") or "").strip()
            if origin:
                host = (request.headers.get("host") or "").strip().lower()
                origin_host = origin.split("://", 1)[-1].split("/", 1)[0].lower()
                if origin_host != host:
                    return JSONResponse(status_code=403, content={"detail": "拒绝跨源请求"})
        return await call_next(request)


def create_app(state: AppState) -> FastAPI:
    """用运行时状态创建 FastAPI 应用。"""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # 启动时连接所有启用的 MCP 服务（单个失败不影响其它服务），退出时逐个关闭
        manager = state.mcp_manager
        if manager is not None:
            await manager.connect_enabled()
        try:
            yield
        finally:
            if manager is not None:
                await manager.close_all()

    setup_logging(ROOT)
    app = FastAPI(title="PersonalAgent", version="1.0.0", lifespan=lifespan)
    app.state.ctx = state
    _install_request_guard(app)

    app.include_router(ChatController(state.router, state).router)
    app.include_router(build_session_router(state))
    app.include_router(build_fs_router())
    app.include_router(build_memory_router(state))
    app.include_router(build_workflow_router(state))
    app.include_router(build_knowledge_router(state))
    app.include_router(build_tools_router(state))
    app.include_router(build_mcp_router(state))
    app.include_router(build_config_router(state))

    # 前端构建产物（Vite）——构建过才挂载
    if _ASSETS_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="assets")
    return app
