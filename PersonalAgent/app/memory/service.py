"""对话记忆服务：会话摘要（短期压缩）+ 长期记忆（画像、条目、语义检索、自动抽取）。

设计：
- 工作记忆：每次请求由 Controller 通过 `build_context()` 显式组装「最近对话 + 摘要 + 长期记忆」，
  不再依赖进程内的 LangGraph 检查点，重启后仍可恢复上下文
- 会话摘要：超过保留轮数后，后台把较早对话合并进 `summary`（存回会话文件），滚动更新
- 长期记忆：`storage/memory.json` 的画像与条目；按当前问题做向量相似度检索注入（Top-K + 阈值）
- 自动抽取：回答结束后后台从本轮问答抽取 0~3 条稳定偏好/事实/决定写入长期记忆，并去重
"""

from __future__ import annotations

import asyncio
import json
import math
import re
from pathlib import Path
from typing import Any, Callable

from langchain_core.messages import HumanMessage, SystemMessage

from .store import KINDS, MemoryStore

SUMMARY_SYSTEM = (
    "你是对话记忆摘要器。请把「已有摘要」与「新增对话」合并为更新后的滚动摘要，不超过 300 字。"
    "必须保留：用户的目标与背景、明确偏好/约束、关键事实、已经做出的决定与未完成事项；"
    "忽略寒暄、重复内容和一次性细节。不要编造，不要输出标题或列表格式前缀，直接输出摘要正文（中文）。"
)

EXTRACT_SYSTEM = (
    "你是长期记忆抽取器。从本轮对话中抽取值得长期记住的用户信息，只输出 JSON 数组，不要任何其他文字。\n"
    '数组元素格式：{"kind": "preference|fact|decision|event", "text": "用第三人称陈述的简洁记忆", "importance": 1-5 的整数}。\n'
    "只抽取用户明确表达且跨会话有价值的信息：稳定偏好/风格、用户背景或身份事实、长期目标、重要决定、明确要求记住的事。\n"
    "不要抽取：一次性问题、临时任务细节、助手自己生成的内容或推测、可能误解用户意思的猜测、"
    "密码/密钥/证件号等敏感凭据。\n"
    "如果没有值得记住的信息，输出 []。"
)

_SENSITIVE_RE = re.compile(
    r"(sk-[A-Za-z0-9]{6,}|密码\s*(是|为|:|：)|密钥\s*(是|为|:|：)|身份证号|银行卡号|信用卡号|api[_ ]?key\s*(是|为|:|：))",
    re.I,
)
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)


def _norm_text(text: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", str(text or "").lower())


def _parse_json_array(text: str) -> list[Any] | None:
    """从模型回复里尽量解析出 JSON 数组（支持代码块 / 夹带文字 / {"items": [...]}）。"""
    if not text or not text.strip():
        return None
    candidates: list[str] = []
    fence = _FENCE_RE.search(text)
    if fence:
        candidates.append(fence.group(1))
    candidates.append(text)
    start, end = text.find("["), text.rfind("]")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            data = json.loads(candidate.strip())
        except Exception:
            continue
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"]
    return None


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    na = math.sqrt(sum(a * a for a in left))
    nb = math.sqrt(sum(b * b for b in right))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


class MemoryService:
    """记忆服务：组上下文、滚动摘要、长期记忆检索与自动抽取。"""

    def __init__(
        self,
        session_store: Any,
        memory_store: MemoryStore,
        embedder: Any = None,
        settings: Any = None,
        model_builder: Callable[[], Any] | None = None,
    ) -> None:
        self._sessions = session_store
        self.store = memory_store
        self._embedder = embedder
        self._settings = settings
        self._model_builder = model_builder
        self._model: Any = None
        self._tasks: set[asyncio.Task] = set()
        self._summarizing: set[str] = set()
        self._locks: dict[str, asyncio.Lock] = {}  # 同一会话的后台摘要/抽取串行执行，避免交错
        self._vectors_path = Path(memory_store.path).with_name("memory_vectors.json")
        self._vectors: dict[str, dict[str, Any]] | None = None

    # ---------- 配置 ----------
    def _cfg(self, name: str, default: Any) -> Any:
        if self._settings is None:
            return default
        return getattr(self._settings, name, default)

    def enabled(self) -> bool:
        return bool(self._cfg("memory_enabled", True))

    # ---------- 模型 ----------
    def _get_model(self) -> Any:
        if self._model is None and self._model_builder is not None:
            try:
                self._model = self._model_builder()
            except Exception:
                return None
        return self._model

    async def _chat(self, system: str, user: str) -> str:
        model = self._get_model()
        if model is None:
            return ""
        try:
            reply = await model.ainvoke([SystemMessage(content=system), HumanMessage(content=user)])
        except Exception:
            return ""
        content = reply.content if isinstance(reply.content, str) else str(reply.content)
        return (content or "").strip()

    # ---------- 向量缓存（长期记忆条目语义检索用） ----------
    def _load_vectors(self) -> dict[str, dict[str, Any]]:
        if self._vectors is not None:
            return self._vectors
        self._vectors = {}
        if self._vectors_path.exists():
            try:
                raw = json.loads(self._vectors_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._vectors = {str(k): v for k, v in raw.items() if isinstance(v, dict)}
            except Exception:
                pass
        return self._vectors

    def _save_vectors(self, cache: dict[str, dict[str, Any]]) -> None:
        try:
            tmp = self._vectors_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self._vectors_path)
        except Exception:
            pass

    async def _ensure_vectors(self, items: list[dict[str, Any]]) -> dict[str, list[float]]:
        """确保每个记忆条目都有最新向量；缺失/变更的批量补算并落盘。"""
        if self._embedder is None:
            return {}
        cache = self._load_vectors()
        stale = [
            item
            for item in items
            if not (
                isinstance(cache.get(item["id"]), dict)
                and cache[item["id"]].get("updated_at") == item.get("updated_at")
            )
        ]
        if stale:
            vectors = await asyncio.to_thread(self._embedder.embed_documents, [it["text"] for it in stale])
            for item, vector in zip(stale, vectors):
                cache[item["id"]] = {"updated_at": item.get("updated_at", ""), "vector": list(vector)}
            current_ids = {item["id"] for item in items}
            for key in list(cache):
                if key not in current_ids:
                    cache.pop(key, None)
            await asyncio.to_thread(self._save_vectors, cache)
        return {
            item["id"]: list(cache[item["id"]]["vector"])
            for item in items
            if isinstance(cache.get(item["id"]), dict) and cache[item["id"]].get("vector")
        }

    # ---------- 上下文组装 ----------
    async def build_context(
        self, session_id: str, query: str, *, use_long_term: bool = True
    ) -> tuple[list[dict[str, str]], str]:
        """返回 (最近历史消息, 上下文块文本)。"""
        record = self._sessions.get(session_id) if self._sessions is not None else None
        messages = list((record or {}).get("messages") or [])
        summary_data = (record or {}).get("summary") or {}
        summary_text = str(summary_data.get("text") or "").strip()
        try:
            covered = int(summary_data.get("covered", 0) or 0)
        except (TypeError, ValueError):
            covered = 0
        history = self._recent_history(messages, covered)

        profile = ""
        memories: list[dict[str, Any]] = []
        if use_long_term and self.enabled():
            try:
                profile = self.store.get_profile().strip()
            except Exception:
                profile = ""
            try:
                memories = await self.retrieve(query, min_score=None)
            except Exception:
                memories = []

        block = self._format_context(profile, memories, summary_text)
        return history, block

    def _recent_history(self, messages: list[Any], covered: int) -> list[dict[str, str]]:
        keep = max(2, int(self._cfg("memory_history_turns", 4)) * 2)
        start = covered if 0 <= covered <= len(messages) else 0
        sliced = messages[start:][-keep:]
        out: list[dict[str, str]] = []
        for item in sliced:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = str(item.get("content") or "").strip()
            if role not in ("user", "assistant") or not content:
                continue
            if len(content) > 2000:
                content = content[:2000] + "…"
            out.append({"role": role, "content": content})
        return out

    @staticmethod
    def _format_context(profile: str, memories: list[dict[str, Any]], summary: str) -> str:
        sections: list[str] = []
        if profile:
            sections.append("### 用户画像与长期偏好\n" + profile[:800])
        if memories:
            lines = [f"- [{m.get('kind', 'note')}] {str(m.get('text') or '')[:240]}" for m in memories]
            sections.append("### 与当前问题相关的长期记忆\n" + "\n".join(lines))
        if summary:
            sections.append("### 之前的对话摘要\n" + summary[:800])
        if not sections:
            return ""
        body = "\n\n".join(sections)
        if len(body) > 2000:
            body = body[:2000] + "…"
        return "【记忆上下文（来自系统保存的用户记忆与早前对话，可能过时；若与用户当前明确要求冲突，以当前要求为准）】\n" + body

    # ---------- 长期记忆检索 ----------
    async def retrieve(
        self, query: str, *, top_k: int | None = None, min_score: float | None = None
    ) -> list[dict[str, Any]]:
        """按语义相似度取 Top-K 长期记忆；embedding 不可用或未达阈值时返回空。"""
        if not str(query or "").strip():
            return []
        items = self.store.list_items()
        if not items:
            return []
        if self._embedder is None:
            return []
        top_k = int(top_k or self._cfg("memory_top_k", 4))
        threshold = float(self._cfg("memory_min_score", 0.35)) if min_score is None else float(min_score)
        try:
            query_vec = await asyncio.to_thread(self._embedder.embed_query, query)
            vectors = await self._ensure_vectors(items)
        except Exception:
            return []
        scored: list[tuple[float, dict[str, Any]]] = []
        for item in items:
            vector = vectors.get(item["id"])
            if not vector:
                continue
            score = _cosine(query_vec, vector)
            if score >= threshold:
                scored.append((score, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        picked = scored[:top_k]
        if picked and min_score is None:
            try:
                self.store.touch([item["id"] for _, item in picked])
            except Exception:
                pass
        return [{"score": round(score, 4), **item} for score, item in picked]

    async def search_memories(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        """管理页语义搜索：返回带分数条目（不设阈值过滤）。"""
        return await self.retrieve(query, top_k=top_k, min_score=-1.0)

    # ---------- 会话滚动摘要 ----------
    async def summarize_session(self, session_id: str) -> bool:
        """把超出保留窗口的旧消息合并进滚动摘要并写回会话文件。"""
        if self._sessions is None or session_id in self._summarizing:
            return False
        record = self._sessions.get(session_id)
        if not record:
            return False
        messages = list(record.get("messages") or [])
        keep = max(2, int(self._cfg("memory_history_turns", 4)) * 2)
        summary = record.get("summary") or {}
        try:
            covered = int(summary.get("covered", 0) or 0)
        except (TypeError, ValueError):
            covered = 0
        if covered < 0 or covered > len(messages):
            covered = 0
        if len(messages) - covered <= keep:
            return False
        new_covered = len(messages) - keep
        chunk = messages[covered:new_covered]
        convo = self._format_turns(chunk)
        if not convo:
            self._sessions.update_summary(session_id, text=str(summary.get("text") or ""), covered=new_covered)
            return False

        self._summarizing.add(session_id)
        try:
            old_summary = str(summary.get("text") or "").strip()
            prompt = (
                f"已有摘要：\n{old_summary or '（无）'}\n\n"
                f"新增对话：\n{convo}\n\n"
                "请输出合并更新后的摘要正文。"
            )
            text = await self._chat(SUMMARY_SYSTEM, prompt)
            if not text:
                return False
            text = re.sub(r"\s+", " ", text).strip()[: int(self._cfg("memory_summary_chars", 600))]
            # 摘要必须是自然语言正文；模型误输出 JSON/代码块时视为失败（保留旧摘要，下轮再试）
            if not text or len(text) < 4 or text[0] in "[{" or text.startswith("```"):
                return False
            self._sessions.update_summary(session_id, text=text, covered=new_covered)
            return True
        except Exception:
            return False
        finally:
            self._summarizing.discard(session_id)

    @staticmethod
    def _format_turns(messages: list[Any], limit: int = 1200) -> str:
        lines: list[str] = []
        for item in messages:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = str(item.get("content") or "").strip()
            if role not in ("user", "assistant") or not content:
                continue
            if len(content) > limit:
                content = content[:limit] + "…"
            lines.append(("用户：" if role == "user" else "助手：") + content)
        return "\n".join(lines)

    # ---------- 长期记忆自动抽取 ----------
    async def extract_memories(
        self, user_text: str, answer: str, session_id: str = "", max_items: int = 3
    ) -> list[dict[str, Any]]:
        """从一轮问答里抽取值得长期保留的用户信息；失败返回空列表。"""
        if not self.enabled() or self._get_model() is None:
            return []
        user_text = str(user_text or "").strip()
        answer = str(answer or "").strip()
        if len(user_text) < 6 or not answer:
            return []
        convo = f"用户：{user_text[:1200]}\n\n助手：{answer[:800]}"
        text = await self._chat(EXTRACT_SYSTEM, convo)
        raw_items = _parse_json_array(text)
        if not raw_items:
            return []

        existing = self.store.list_items()
        existing_norm = {_norm_text(it.get("text") or "") for it in existing}
        candidates: list[dict[str, Any]] = []
        for raw in raw_items[:8]:
            if not isinstance(raw, dict):
                continue
            clean = re.sub(r"\s+", " ", str(raw.get("text") or "")).strip()
            if not clean or len(clean) > 300 or _SENSITIVE_RE.search(clean):
                continue
            kind = raw.get("kind") if raw.get("kind") in KINDS else "fact"
            try:
                importance = max(1, min(5, int(raw.get("importance") or 3)))
            except (TypeError, ValueError):
                importance = 3
            if importance < 3:
                continue
            if _norm_text(clean) in existing_norm:
                continue
            existing_norm.add(_norm_text(clean))
            candidates.append({"kind": kind, "text": clean, "importance": importance})
        if not candidates:
            return []

        # 语义去重：与已有记忆过于相似的不重复写入
        if self._embedder is not None and existing:
            try:
                vectors = await self._ensure_vectors(existing)
                existing_vecs = [vec for vec in vectors.values() if vec]
                new_vecs = await asyncio.to_thread(
                    self._embedder.embed_documents, [c["text"] for c in candidates]
                )
                kept: list[dict[str, Any]] = []
                for candidate, vec in zip(candidates, new_vecs):
                    if any(_cosine(vec, existing_vec) > 0.88 for existing_vec in existing_vecs):
                        continue
                    kept.append(candidate)
                    existing_vecs.append(vec)
                candidates = kept
            except Exception:
                pass

        added: list[dict[str, Any]] = []
        limit = max(0, max_items)
        for candidate in sorted(candidates, key=lambda c: -c["importance"])[:limit]:
            if len(self.store.list_items()) >= 500:
                break
            try:
                added.append(
                    self.store.add_item(
                        candidate["text"],
                        kind=candidate["kind"],
                        importance=candidate["importance"],
                        source="auto",
                        session_id=session_id,
                    )
                )
            except Exception:
                continue
        return added

    # ---------- 每轮结束后的后台任务 ----------
    async def after_turn(
        self,
        *,
        session_id: str,
        user_text: str,
        answer: str,
        use_memory: bool = True,
        error: str = "",
    ) -> None:
        # 同一会话串行执行：上一轮的后台任务未完成时，本轮等待，避免摘要/抽取与写入交错
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            try:
                await self.summarize_session(session_id)
            except Exception:
                pass
            if not use_memory or error or not self.enabled():
                return
            if not bool(self._cfg("memory_auto_extract", True)):
                return
            try:
                await self.extract_memories(user_text, answer or "", session_id)
            except Exception:
                pass

    def schedule_after_turn(self, **kwargs: Any) -> None:
        """把摘要/抽取放到后台执行，不阻塞回答；无运行中事件循环时直接跳过。"""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self.after_turn(**kwargs))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ---------- 管理接口用的包装 ----------
    def add_memory(
        self, text: str, *, kind: str = "note", importance: int = 3, source: str = "manual", session_id: str = ""
    ) -> dict[str, Any]:
        return self.store.add_item(text, kind=kind, importance=importance, source=source, session_id=session_id)

    def update_memory(self, item_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        return self.store.update_item(item_id, patch)

    def delete_memory(self, item_id: str) -> bool:
        return self.store.delete_item(item_id)

    def clear_memories(self) -> int:
        return self.store.clear_items()
