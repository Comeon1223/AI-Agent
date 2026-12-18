"""模型调用 token 用量统计。

通过 LangChain 回调收集每次 LLM 调用的 usage（含 DeepSeek 的缓存命中字段），
一次请求的所有模型调用（工作流各节点、节点内工具子 Agent、简单智能体）累加汇总。
"""

from __future__ import annotations

from typing import Any

from langchain_core.callbacks import BaseCallbackHandler


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


class TokenBudgetExceeded(RuntimeError):
    """单次请求超过 token / 模型调用上限。"""


class UsageTracker(BaseCallbackHandler):
    """收集一次请求内所有 LLM 调用的 token 用量，并可选执行预算护栏。

    max_tokens / max_calls 为 0 表示不限制；超限时抛出 TokenBudgetExceeded
    （`raise_error = True` 让回调异常穿透 LangChain 回调管理器中止执行）。
    """

    raise_error = True

    def __init__(self, *, max_tokens: int = 0, max_calls: int = 0) -> None:
        self.input_tokens = 0
        self.output_tokens = 0
        self.cache_hit_tokens = 0
        self.calls = 0
        self.max_tokens = max(0, int(max_tokens or 0))
        self.max_calls = max(0, int(max_calls or 0))

    def on_llm_end(self, response: Any, **kwargs: Any) -> None:  # noqa: D401
        input_tokens = output_tokens = cache_hit = 0
        found = False

        llm_output = getattr(response, "llm_output", None) or {}
        raw_usage: dict = {}
        if isinstance(llm_output, dict):
            raw_usage = llm_output.get("token_usage") or llm_output.get("usage") or {}

        for generation_list in getattr(response, "generations", None) or []:
            for generation in generation_list or []:
                message = getattr(generation, "message", None)
                meta = getattr(message, "usage_metadata", None) or {}
                response_meta = getattr(message, "response_metadata", None) or {}
                raw = raw_usage or response_meta.get("token_usage") or response_meta.get("usage") or {}

                if meta:
                    found = True
                    input_tokens += _as_int(meta.get("input_tokens"))
                    output_tokens += _as_int(meta.get("output_tokens"))
                    details = meta.get("input_token_details") or {}
                    hit = _as_int(details.get("cache_read"))
                    if not hit and isinstance(raw, dict):
                        # DeepSeek 原始字段：prompt_cache_hit_tokens / prompt_tokens_details.cached_tokens
                        hit = _as_int(
                            raw.get("prompt_cache_hit_tokens")
                            or (raw.get("prompt_tokens_details") or {}).get("cached_tokens")
                        )
                    cache_hit += hit
                elif isinstance(raw, dict) and raw:
                    found = True
                    input_tokens += _as_int(raw.get("prompt_tokens"))
                    output_tokens += _as_int(raw.get("completion_tokens"))
                    cache_hit += _as_int(
                        raw.get("prompt_cache_hit_tokens")
                        or (raw.get("prompt_tokens_details") or {}).get("cached_tokens")
                    )

        if not found:
            return
        self.calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.cache_hit_tokens += min(cache_hit, input_tokens) if input_tokens else cache_hit
        if self.max_calls and self.calls > self.max_calls:
            raise TokenBudgetExceeded(
                f"模型调用次数超过单次请求上限（上限 {self.max_calls} 次）"
            )
        total = self.input_tokens + self.output_tokens
        if self.max_tokens and total > self.max_tokens:
            raise TokenBudgetExceeded(
                f"单次请求 token 用量超过预算（已用 {total}，上限 {self.max_tokens}）"
            )

    def summary(self) -> dict[str, int]:
        """汇总结果；没有拿到任何用量时返回空 dict。"""
        if self.calls <= 0:
            return {}
        cache_hit = min(self.cache_hit_tokens, self.input_tokens)
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_hit_tokens": cache_hit,
            "cache_miss_tokens": max(0, self.input_tokens - cache_hit),
            "total_tokens": self.input_tokens + self.output_tokens,
            "calls": self.calls,
        }
