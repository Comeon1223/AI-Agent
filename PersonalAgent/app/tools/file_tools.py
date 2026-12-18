"""内置文件操作工具：直接用 LangChain 的 FileManagementToolkit。

提供 read_file / write_file / list_directory / copy_file / move_file / file_delete / file_search，
统一限制在沙箱根目录内（settings.file_root，默认 <项目>/workspace，可用 PA_FILE_ROOT 覆盖）。
"""

from __future__ import annotations

from pathlib import Path

from langchain_community.agent_toolkits.file_management.toolkit import FileManagementToolkit
from langchain_core.tools import BaseTool


def make_file_tools(root_dir: Path) -> list[BaseTool]:
    """构建文件管理工具；根目录不存在会自动创建，且所有路径都被限制在根目录内。"""
    root = Path(root_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return list(FileManagementToolkit(root_dir=str(root)).get_tools())
