"""集中管理 API 接入与模型配置，供各脚本复用。"""

import os
from pathlib import Path

from dotenv import load_dotenv

# 固定加载 config.py 同目录的 .env，避免从其他目录运行脚本时找不到
load_dotenv(Path(__file__).with_name(".env"))

# ---------- API 接入 ----------
API_KEY = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("OPENAI_API_KEY")
if not API_KEY:
    raise RuntimeError("未找到 API Key，请在 .env 中配置 DEEPSEEK_API_KEY 或 OPENAI_API_KEY")

BASE_URL = "https://api.deepseek.com/v1"

# 单次请求超时（秒）。设了它，网络异常时会快速报错，而不是一直卡住
TIMEOUT = 30.0

# ---------- 模型 ----------
# 以 /v1/models 实际返回为准
MODELS = [
    "deepseek-flash",   # 轻量快速
    # "deepseek-v4-pro",  # 能力更强
]

DEFAULT_MODEL = "deepseek-flash"

# 各模型最大输出 token；None 表示使用服务端默认值，需要时按官方文档填
MODEL_TO_MAX_TOKENS = {
    "deepseek-flash": None,
    # "deepseek-v4-pro": None,
}

# ---------- 生成参数 ----------
# temperature 越高越发散/随机，越低越稳定/确定（常用 0~2）
TEMPERATURE = 0.7

# top_p 核采样阈值，通常和 temperature 二选一调整
TOP_P = 1.0

# 惩罚项：抑制重复用词 / 鼓励引入新内容
FREQUENCY_PENALTY = 0.0
PRESENCE_PENALTY = 0.0

# 跟随当前模型的最大输出上限，None 表示服务端默认
MAX_TOKENS = MODEL_TO_MAX_TOKENS.get(DEFAULT_MODEL)

# ---------- ReAct Agent ----------
# 推理场景用 0：保证工具名和参数稳定，避免模型自由发挥
REACT_TEMPERATURE = 0.0

# 最大推理轮次，防止工具调用陷入死循环
REACT_MAX_TURNS = 8

# 活跃记忆上限，超出的消息移入归档（不丢弃，只是不再发给模型）
MEMORY_MAX_MESSAGES = 20

# 记忆持久化文件，重启进程后可恢复
MEMORY_PATH = Path(__file__).with_name("memory_store.json")


def model_settings():
    """回答的开放程度、长度、重复度等生成参数。"""
    from agents import ModelSettings

    return ModelSettings(
        temperature=TEMPERATURE,
        top_p=TOP_P,
        frequency_penalty=FREQUENCY_PENALTY,
        presence_penalty=PRESENCE_PENALTY,
        max_tokens=MAX_TOKENS,
    )


# ---------- 客户端 / SDK 初始化 ----------
def create_client(async_client: bool = False):
    """创建指向 DeepSeek 的 OpenAI 客户端。"""
    if async_client:
        from openai import AsyncOpenAI

        return AsyncOpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=TIMEOUT)

    from openai import OpenAI

    return OpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=TIMEOUT)


def setup_agents() -> None:
    """把 agents SDK 指向 DeepSeek。

    - 关闭 tracing：否则后台上报 OpenAI 会拖慢甚至卡住启动
    - 指定 chat_completions：DeepSeek 不支持 Responses API
    """
    from agents import (
        set_default_openai_api,
        set_default_openai_client,
        set_tracing_disabled,
    )

    set_tracing_disabled(True)
    set_default_openai_client(create_client(async_client=True), use_for_tracing=False)
    set_default_openai_api("chat_completions")
