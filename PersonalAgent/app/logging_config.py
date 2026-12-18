"""应用日志：控制台 + storage/logs/app.log 轮转，输出统一脱敏。"""

from __future__ import annotations

import logging
import logging.handlers
import os
from pathlib import Path

from .config import ROOT
from .security import redact


class _RedactingFormatter(logging.Formatter):
    """格式化后再统一脱敏（避免异常堆栈/消息里泄露密钥）。"""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(root: Path | None = None) -> None:
    """初始化根日志（幂等）。日志级别由 PA_LOG_LEVEL 控制，默认 INFO。"""
    level_name = os.environ.get("PA_LOG_LEVEL", "INFO").strip().upper()
    level = getattr(logging, level_name, logging.INFO)
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    if any(getattr(handler, "_pa_handler", False) for handler in root_logger.handlers):
        return

    base = Path(root) if root is not None else ROOT
    formatter = _RedactingFormatter("%(asctime)s %(levelname)s %(name)s - %(message)s")

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    stream_handler._pa_handler = True  # type: ignore[attr-defined]
    root_logger.addHandler(stream_handler)

    try:
        log_dir = base / "storage" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_dir / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        file_handler._pa_handler = True  # type: ignore[attr-defined]
        root_logger.addHandler(file_handler)
    except OSError:
        pass  # 日志目录不可写时只保留控制台输出

    # 降噪：httpx 每次请求都会打 INFO 日志
    logging.getLogger("httpx").setLevel(logging.WARNING)
