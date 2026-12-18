"""密钥治理：项目配置只保存环境变量引用（@env:NAME），不落明文密钥。

职责：
- protect_secret(raw)   明文密钥 → "@env:NAME"：能匹配已有环境变量则复用，
                        否则生成 PA_WF_KEY_<hash> 写入项目 .env（权限 0600）并返回引用
- resolve_secret(ref)   引用 → 明文密钥（仅在构造模型客户端时解析）
- redact(text)          错误信息/日志脱敏（已知密钥值 + sk- 形态兜底）
- scan_for_secrets(root) 扫描源码里的疑似明文密钥（CLI 见 scripts/scan_secrets.py）
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from .config import save_env

_REF_PREFIX = "@env:"
_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_SECRET_ENV_NAME_RE = re.compile(r"(API_KEY|TOKEN|SECRET|PASSWORD)$", re.I)
_SK_PATTERN_RE = re.compile(r"sk-[A-Za-z0-9_-]{8,}")
_SK_SCAN_RE = re.compile(r"sk-[A-Za-z0-9_-]{20,}")
_PREFERRED_ENV_NAMES = ("RAG_LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY")

_SCAN_SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "__pycache__",
    "storage",
    ".workbuddy",
    ".idea",
    ".vscode",
}
_SCAN_SKIP_SUFFIXES = {
    ".lock",
    ".log",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".pdf",
    ".jar",
    ".pyc",
    ".zip",
    ".map",
    ".woff",
    ".woff2",
    ".ttf",
}


def is_secret_ref(value: str) -> bool:
    return str(value or "").strip().startswith(_REF_PREFIX)


def mask_secret(value: str) -> str:
    """展示用脱敏：引用原样返回；明文只保留首 4 尾 4。"""
    raw = str(value or "").strip()
    if not raw:
        return ""
    if raw.startswith(_REF_PREFIX):
        return raw
    if len(raw) <= 8:
        return "*" * len(raw)
    return f"{raw[:4]}****{raw[-4:]}"


def _matching_env_name(secret: str) -> str:
    """找已有环境变量中值等于 secret 的密钥类变量（优先常见名称）。"""
    matches = [
        name
        for name, value in sorted(os.environ.items())
        if name
        and not name.startswith("PA_WF_KEY_")
        and value
        and value.strip() == secret
        and _SECRET_ENV_NAME_RE.search(name)
    ]
    for name in _PREFERRED_ENV_NAMES:
        if name in matches:
            return name
    return matches[0] if matches else ""


def protect_secret(value: str, *, prefix: str = "PA_WF_KEY") -> str:
    """明文 → @env:NAME；空值返回空串；已有引用规范化后原样返回。"""
    raw = str(value or "").strip()
    if not raw:
        return ""
    if raw.startswith(_REF_PREFIX):
        name = raw[len(_REF_PREFIX) :].strip()
        if not _ENV_NAME_RE.match(name):
            raise ValueError(f"密钥引用格式不合法：{raw}（应为 @env:大写变量名）")
        return f"{_REF_PREFIX}{name}"
    existing = _matching_env_name(raw)
    if existing:
        return f"{_REF_PREFIX}{existing}"
    env_name = f"{prefix}_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:12].upper()}"
    if os.environ.get(env_name, "") != raw:
        save_env({env_name: raw})
    return f"{_REF_PREFIX}{env_name}"


def resolve_secret(value: str) -> str:
    """引用 → 密钥明文；兼容尚未迁移的历史明文值。"""
    raw = str(value or "").strip()
    if not raw:
        return ""
    if raw.startswith(_REF_PREFIX):
        name = raw[len(_REF_PREFIX) :].strip()
        if not _ENV_NAME_RE.match(name):
            return ""
        return os.environ.get(name, "")
    return raw


def redact(text: str) -> str:
    """把文本里出现的已知密钥与 sk- 形态串替换成脱敏形式。"""
    out = str(text or "")
    if not out:
        return out
    secrets: set[str] = set()
    for name, value in os.environ.items():
        val = str(value or "").strip()
        if len(val) < 12:
            continue
        if name.startswith("PA_WF_KEY_") or _SECRET_ENV_NAME_RE.search(name):
            secrets.add(val)
    for secret in sorted(secrets, key=len, reverse=True):
        if secret in out:
            out = out.replace(secret, mask_secret(secret))
    return _SK_PATTERN_RE.sub(lambda m: mask_secret(m.group(0)), out)


def scan_for_secrets(root: Path) -> list[dict]:
    """扫描 root 下源码中的疑似明文密钥；跳过 .env / 依赖 / 构建产物 / 存储。"""
    base = Path(root).resolve()
    if not base.exists():
        return []
    findings: list[dict] = []
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(base)
        if any(part in _SCAN_SKIP_DIRS for part in rel.parts):
            continue
        if path.name == ".env" or path.name.startswith(".env."):
            continue
        if path.suffix.lower() in _SCAN_SKIP_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for match in _SK_SCAN_RE.finditer(line):
                findings.append(
                    {
                        "path": str(rel),
                        "line": lineno,
                        "match": mask_secret(match.group(0)),
                    }
                )
    return findings
