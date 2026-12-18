"""对话会话持久化（SQLite，WAL）：storage/sessions/sessions.db。

- 表结构：sessions（完整会话 JSON 放 data，索引列 id/title/created_at/updated_at）、
  folders（会话文件夹）、session_folder（会话→文件夹归属）、meta（迁移标记）。
- 首次打开自动迁移旧版 `storage/sessions/*.json` 与 `_folders.json`。
- 写操作使用 `BEGIN IMMEDIATE` 事务 + busy_timeout，多标签页并发读写不会互相覆盖。
- 兼容旧接口：list / get / append_turn / update_summary / rename / delete + 文件夹 CRUD。
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_TITLE_MAX = 36
_FOLDER_NAME_MAX = 30
_DB_NAME = "sessions.db"
_MIGRATION_KEY = "legacy_migrated"


def _now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def make_title(text: str) -> str:
    """用首条问题生成会话标题：压缩空白，超长截断。"""
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return "新会话"
    return clean if len(clean) <= _TITLE_MAX else clean[: _TITLE_MAX - 1] + "…"


class SessionStore:
    """会话存储（SQLite）：列表、读取、追加问答、重命名、删除、文件夹分组。"""

    def __init__(self, root: Path) -> None:
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)
        self._db_path = self._root / _DB_NAME
        self._init_schema()
        self._migrate_legacy()

    # ---------- 数据库基础 ----------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def _read_conn(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '新会话',
                    created_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT '',
                    data TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at);
                CREATE TABLE IF NOT EXISTS folders (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    local_path TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS session_folder (
                    session_id TEXT PRIMARY KEY,
                    folder_id TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_session_folder_folder ON session_folder(folder_id);
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT ''
                );
                """
            )
            conn.commit()
        finally:
            conn.close()

    # ---------- 旧版 JSON 迁移（一次性） ----------
    def _migrate_legacy(self) -> None:
        conn = self._connect()
        try:
            done = conn.execute(
                "SELECT value FROM meta WHERE key = ?", (_MIGRATION_KEY,)
            ).fetchone()
            if done is not None:
                return
            migrated = 0
            for path in sorted(self._root.glob("*.json")):
                if path.name.startswith("_"):
                    continue
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                sid = str(data.get("id") or path.stem)
                if not _ID_RE.match(sid):
                    continue
                data.setdefault("id", sid)
                data.setdefault("title", "新会话")
                data.setdefault("created_at", "")
                data.setdefault("updated_at", "")
                conn.execute(
                    "INSERT OR IGNORE INTO sessions(id, title, created_at, updated_at, data) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        sid,
                        str(data.get("title") or "新会话"),
                        str(data.get("created_at") or ""),
                        str(data.get("updated_at") or ""),
                        json.dumps(data, ensure_ascii=False),
                    ),
                )
                migrated += 1

            legacy_folders = self._root / "_folders.json"
            if legacy_folders.exists():
                try:
                    payload = json.loads(legacy_folders.read_text(encoding="utf-8"))
                except Exception:
                    payload = {}
                folders = payload.get("folders") if isinstance(payload, dict) else None
                assignments = payload.get("assignments") if isinstance(payload, dict) else None
                valid_ids: set[str] = set()
                for folder in folders or []:
                    if not isinstance(folder, dict) or not str(folder.get("id") or "").strip():
                        continue
                    fid = str(folder["id"])
                    valid_ids.add(fid)
                    conn.execute(
                        "INSERT OR IGNORE INTO folders(id, name, local_path, created_at) "
                        "VALUES (?, ?, ?, ?)",
                        (
                            fid,
                            str(folder.get("name") or fid)[:_FOLDER_NAME_MAX],
                            str(folder.get("local_path") or ""),
                            str(folder.get("created_at") or ""),
                        ),
                    )
                for sid, fid in (assignments or {}).items():
                    if str(fid) in valid_ids:
                        conn.execute(
                            "INSERT OR IGNORE INTO session_folder(session_id, folder_id) VALUES (?, ?)",
                            (str(sid), str(fid)),
                        )
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                (_MIGRATION_KEY, str(migrated)),
            )
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _upsert_session(conn: sqlite3.Connection, data: dict[str, Any]) -> None:
        sid = str(data.get("id") or "")
        conn.execute(
            "INSERT INTO sessions(id, title, created_at, updated_at, data) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET title = excluded.title, created_at = excluded.created_at, "
            "updated_at = excluded.updated_at, data = excluded.data",
            (
                sid,
                str(data.get("title") or "新会话"),
                str(data.get("created_at") or ""),
                str(data.get("updated_at") or ""),
                json.dumps(data, ensure_ascii=False),
            ),
        )

    @staticmethod
    def _load_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        try:
            data = json.loads(row["data"])
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        data.setdefault("id", row["id"])
        data.setdefault("title", row["title"])
        return data

    def _read_with(self, conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
        if not _ID_RE.match(session_id or ""):
            return None
        row = conn.execute(
            "SELECT id, title, data FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        return self._load_row(row)

    # ---------- 文件夹（会话分组） ----------
    @staticmethod
    def _clean_folder_name(name: str) -> str:
        clean = re.sub(r"\s+", " ", str(name or "")).strip()
        if not clean:
            raise ValueError("文件夹名称不能为空")
        return clean[:_FOLDER_NAME_MAX]

    @staticmethod
    def _clean_local_path(local_path: str | None) -> str:
        """规范化关联的本地文件夹路径；留空 = 不关联。"""
        raw = str(local_path or "").strip().strip('"\'')
        if not raw:
            return ""
        path = Path(raw).expanduser()
        if not path.is_absolute():
            raise ValueError("关联的本地文件夹需填写绝对路径")
        try:
            resolved = path.resolve()
        except OSError as exc:
            raise ValueError(f"本地文件夹路径无效：{raw}") from exc
        if not resolved.exists() or not resolved.is_dir():
            raise ValueError(f"本地文件夹不存在：{raw}")
        return str(resolved)

    def list_folders(self) -> list[dict[str, Any]]:
        """文件夹列表（按创建顺序），带各文件夹内会话数量与关联本地文件夹路径。"""
        with self._read_conn() as conn:
            rows = conn.execute(
                "SELECT id, name, local_path, created_at FROM folders ORDER BY rowid"
            ).fetchall()
            counts = {
                str(row["folder_id"]): int(row["cnt"])
                for row in conn.execute(
                    "SELECT sf.folder_id AS folder_id, COUNT(*) AS cnt "
                    "FROM session_folder sf JOIN sessions s ON s.id = sf.session_id "
                    "GROUP BY sf.folder_id"
                ).fetchall()
            }
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "local_path": row["local_path"] or "",
                "created_at": row["created_at"],
                "count": counts.get(str(row["id"]), 0),
            }
            for row in rows
        ]

    def create_folder(self, name: str, local_path: str = "") -> dict[str, Any]:
        clean = self._clean_folder_name(name)
        clean_path = self._clean_local_path(local_path)
        folder = {
            "id": "fld_" + uuid.uuid4().hex[:8],
            "name": clean,
            "local_path": clean_path,
            "created_at": _now(),
        }
        with self._tx() as conn:
            exists = conn.execute(
                "SELECT 1 FROM folders WHERE TRIM(name) = ?", (clean,)
            ).fetchone()
            if exists is not None:
                raise ValueError(f"已存在同名文件夹「{clean}」")
            conn.execute(
                "INSERT INTO folders(id, name, local_path, created_at) VALUES (?, ?, ?, ?)",
                (folder["id"], folder["name"], folder["local_path"], folder["created_at"]),
            )
        return folder

    def update_folder(
        self,
        folder_id: str,
        *,
        name: str | None = None,
        local_path: str | None = None,
    ) -> dict[str, Any]:
        """编辑文件夹：name / local_path 哪个传了就更新哪个（local_path 传空串表示取消关联）。"""
        clean_name = self._clean_folder_name(name) if name is not None else None
        clean_path = self._clean_local_path(local_path) if local_path is not None else None
        with self._tx() as conn:
            row = conn.execute(
                "SELECT id, name, local_path, created_at FROM folders WHERE id = ?",
                (folder_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"文件夹不存在：{folder_id}")
            new_name = row["name"]
            new_path = row["local_path"] or ""
            if clean_name is not None:
                dup = conn.execute(
                    "SELECT 1 FROM folders WHERE TRIM(name) = ? AND id != ?",
                    (clean_name, folder_id),
                ).fetchone()
                if dup is not None:
                    raise ValueError(f"已存在同名文件夹「{clean_name}」")
                new_name = clean_name
            if clean_path is not None:
                new_path = clean_path
            conn.execute(
                "UPDATE folders SET name = ?, local_path = ? WHERE id = ?",
                (new_name, new_path, folder_id),
            )
        return {
            "id": folder_id,
            "name": new_name,
            "local_path": new_path,
            "created_at": row["created_at"],
        }

    def rename_folder(self, folder_id: str, name: str) -> dict[str, Any]:
        return self.update_folder(folder_id, name=name)

    def get_folder(self, folder_id: str) -> dict[str, Any] | None:
        with self._read_conn() as conn:
            row = conn.execute(
                "SELECT id, name, local_path, created_at FROM folders WHERE id = ?",
                (folder_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "local_path": row["local_path"] or "",
            "created_at": row["created_at"],
        }

    def delete_folder(self, folder_id: str) -> bool:
        with self._tx() as conn:
            row = conn.execute("SELECT 1 FROM folders WHERE id = ?", (folder_id,)).fetchone()
            if row is None:
                raise KeyError(f"文件夹不存在：{folder_id}")
            conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
            conn.execute("DELETE FROM session_folder WHERE folder_id = ?", (folder_id,))
        return True

    def assign_folder(self, session_id: str, folder_id: str | None) -> None:
        """把会话移到文件夹；folder_id 为空 = 移出文件夹（未分组）。"""
        fid = str(folder_id or "").strip()
        with self._tx() as conn:
            if fid:
                exists = conn.execute("SELECT 1 FROM folders WHERE id = ?", (fid,)).fetchone()
                if exists is None:
                    raise KeyError(f"文件夹不存在：{fid}")
                conn.execute(
                    "INSERT INTO session_folder(session_id, folder_id) VALUES (?, ?) "
                    "ON CONFLICT(session_id) DO UPDATE SET folder_id = excluded.folder_id",
                    (session_id, fid),
                )
            else:
                conn.execute("DELETE FROM session_folder WHERE session_id = ?", (session_id,))

    def folder_of(self, session_id: str) -> str:
        with self._read_conn() as conn:
            row = conn.execute(
                "SELECT f.id AS id FROM session_folder sf JOIN folders f ON f.id = sf.folder_id "
                "WHERE sf.session_id = ?",
                (session_id,),
            ).fetchone()
        return str(row["id"]) if row else ""

    # ---------- 查询 ----------
    def list(self) -> list[dict[str, Any]]:
        """会话摘要列表（按最近更新时间倒序），附带所属文件夹 folder_id。"""
        with self._read_conn() as conn:
            rows = conn.execute("SELECT data FROM sessions").fetchall()
            valid_folders = {
                str(r["id"]) for r in conn.execute("SELECT id FROM folders").fetchall()
            }
            assignments = {
                str(r["session_id"]): str(r["folder_id"])
                for r in conn.execute(
                    "SELECT session_id, folder_id FROM session_folder"
                ).fetchall()
            }
        items: list[dict[str, Any]] = []
        for row in rows:
            try:
                data = json.loads(row["data"])
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            messages = data.get("messages") or []
            sid = str(data.get("id") or "")
            fid = assignments.get(sid, "")
            items.append(
                {
                    "id": sid,
                    "title": data.get("title") or "新会话",
                    "created_at": data.get("created_at") or "",
                    "updated_at": data.get("updated_at") or "",
                    "message_count": len(messages),
                    "preview": self._preview(messages),
                    "folder_id": fid if fid in valid_folders else "",
                }
            )
        items.sort(key=lambda item: item["updated_at"], reverse=True)
        return items

    @staticmethod
    def _preview(messages: list[Any]) -> str:
        for message in reversed(messages):
            if isinstance(message, dict) and message.get("role") == "assistant":
                text = str(message.get("content") or "").strip()
                if text:
                    return re.sub(r"\s+", " ", text)[:80]
        return ""

    def get(self, session_id: str) -> dict[str, Any] | None:
        with self._read_conn() as conn:
            return self._read_with(conn, session_id)

    # ---------- 修改 ----------
    def append_turn(
        self,
        session_id: str,
        *,
        user_content: str,
        assistant: dict[str, Any],
        agent: str = "",
        workflow_id: str = "",
    ) -> dict[str, Any] | None:
        """追加一轮问答；会话不存在则自动创建（标题取首条问题）。id 非法返回 None。"""
        if not _ID_RE.match(session_id or ""):
            return None
        now = _now()
        with self._tx() as conn:
            data = self._read_with(conn, session_id) or {
                "id": session_id,
                "title": make_title(user_content),
                "agent": agent,
                "workflow_id": workflow_id,
                "created_at": now,
                "updated_at": now,
                "messages": [],
            }
            data.setdefault("messages", [])
            data["messages"].append({"role": "user", "content": user_content, "created_at": now})
            data["messages"].append({"role": "assistant", "created_at": now, **assistant})
            data["updated_at"] = now
            if agent:
                data["agent"] = agent
            if workflow_id:
                data["workflow_id"] = workflow_id
            self._upsert_session(conn, data)
        return data

    def update_summary(self, session_id: str, *, text: str, covered: int) -> dict[str, Any] | None:
        """保存滚动摘要：covered 表示前 covered 条消息已被摘要覆盖（原始消息仍保留）。"""
        if not _ID_RE.match(session_id or ""):
            return None
        with self._tx() as conn:
            data = self._read_with(conn, session_id)
            if data is None:
                return None
            data["summary"] = {
                "text": str(text or "").strip(),
                "covered": max(0, int(covered)),
                "updated_at": _now(),
            }
            self._upsert_session(conn, data)
        return data

    def rename(self, session_id: str, title: str) -> dict[str, Any] | None:
        if not _ID_RE.match(session_id or ""):
            return None
        with self._tx() as conn:
            data = self._read_with(conn, session_id)
            if data is None:
                return None
            clean = re.sub(r"\s+", " ", str(title or "")).strip()
            if clean:
                data["title"] = clean[:_TITLE_MAX]
                self._upsert_session(conn, data)
        return data

    def delete(self, session_id: str) -> bool:
        if not _ID_RE.match(session_id or ""):
            return False
        with self._tx() as conn:
            row = conn.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if row is None:
                return False
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            conn.execute("DELETE FROM session_folder WHERE session_id = ?", (session_id,))
        return True
