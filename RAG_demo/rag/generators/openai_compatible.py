"""OpenAI 兼容接口的生成器。

DeepSeek、通义、Moonshot、vLLM 等都用 OpenAI 兼容协议，
换服务商只需要改 base_url 和 model，不需要新写一个类。
"""

from __future__ import annotations

from ..models import SearchHit
from ..registry import registry
from .base import BaseGenerator

SYSTEM_PROMPT = (
    "你是一个严谨的知识库问答助手。"
    "只能依据给出的参考资料作答，不要引入资料之外的信息。"
    "如果参考资料不足以回答，就直接说明「根据现有资料无法回答」。"
    "回答末尾用 [1][2] 这样的编号标注依据。"
)


@registry.generator("openai_compatible")
class OpenAICompatibleGenerator(BaseGenerator):
    """兼容 OpenAI Chat Completions 协议的生成器。"""

    def __init__(
        self,
        api_key: str,
        base_url: str | None = None,
        model: str = "deepseek-chat",
        temperature: float = 0.2,
        timeout: float = 60.0,
        max_contexts: int = 5,
    ) -> None:
        if not api_key:
            raise ValueError("api_key 不能为空")

        from openai import OpenAI

        self._client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout)
        self._model = model
        self._temperature = temperature
        self._max_contexts = max_contexts

    def generate(self, question: str, contexts: list[SearchHit]) -> str:
        used = contexts[: self._max_contexts]
        if not used:
            return "知识库中没有检索到相关内容。"

        reference_block = "\n\n".join(
            f"[{index}] {hit.chunk.content}" for index, hit in enumerate(used, start=1)
        )
        user_prompt = (
            f"参考资料：\n{reference_block}\n\n"
            f"问题：{question}\n\n"
            "请依据参考资料作答，并标注引用编号。"
        )

        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=self._temperature,
        )
        return (response.choices[0].message.content or "").strip()
