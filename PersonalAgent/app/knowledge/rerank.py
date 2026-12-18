"""轻量混合重排：向量相似度 + 关键词覆盖 + 短语命中。

不引入额外模型依赖；对中文用二元字组、英文用单词切词，按权重与向量分融合。
"""

from __future__ import annotations

import re

from .models import SearchHit

_WORD_RE = re.compile(r"[A-Za-z0-9_]{2,}")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")


def _terms(text: str) -> set[str]:
    lowered = (text or "").lower()
    terms = set(_WORD_RE.findall(lowered))
    for run in _CJK_RE.findall(lowered):
        if len(run) == 1:
            terms.add(run)
        else:
            terms.update(run[i : i + 2] for i in range(len(run) - 1))
    return terms


def rerank_hits(query: str, hits: list[SearchHit], *, weight: float = 0.25) -> list[SearchHit]:
    """按混合分重排候选命中；返回新 SearchHit（score 已替换为融合分）。"""
    if not hits:
        return []
    weight = max(0.0, min(1.0, float(weight)))
    terms = _terms(query)
    if not terms:
        return sorted(hits, key=lambda hit: hit.score, reverse=True)

    phrase = re.sub(r"\s+", " ", (query or "").strip().lower())
    scored: list[tuple[float, SearchHit]] = []
    for hit in hits:
        content = hit.chunk.content or ""
        coverage = len(terms & _terms(content)) / max(1, len(terms))
        phrase_bonus = 0.05 if len(phrase) >= 2 and phrase in content.lower() else 0.0
        vector_score = max(0.0, min(1.0, float(hit.score)))
        combined = min(1.0, (1.0 - weight) * vector_score + weight * coverage + phrase_bonus)
        scored.append((combined, hit))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [SearchHit(chunk=hit.chunk, score=round(score, 4)) for score, hit in scored]
