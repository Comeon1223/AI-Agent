"""模型工厂：统一创建聊天模型（模型提供商可切换）。"""

from __future__ import annotations

from typing import Any, Protocol


class ChatModel(Protocol):
    """聊天模型接口（对 LangChain BaseChatModel 的最小抽象）。

    任何有 invoke / stream 的模型对象都满足这个协议——
    Agent 只依赖这个协议，不绑定具体模型提供商。
    """

    def invoke(self, messages: Any) -> Any: ...

    def stream(self, messages: Any) -> Any: ...


class InitChatModel:
    """模型工厂。"""

    @staticmethod
    def from_provider(
        provider: str = "openai",
        model: str = "",
        base_url: str = "",
        api_key: str = "",
        **kwargs: Any,
    ):
        """按 provider 创建 LangChain 聊天模型。

        provider="openai" 兼容所有 OpenAI 格式接口（DeepSeek 等）。
        """
        from langchain.chat_models import init_chat_model

        if provider == "openai":
            # 流式调用也返回 token 用量（DeepSeek/OpenAI 兼容接口需 stream_options.include_usage）
            kwargs.setdefault("stream_usage", True)
        return init_chat_model(
            model=model or "deepseek-chat",
            model_provider=provider,
            base_url=base_url or None,
            api_key=api_key or None,
            **kwargs,
        )


def build_model(settings) -> Any:
    """按配置创建模型实例。"""
    return InitChatModel.from_provider(
        provider="openai",
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
    )
