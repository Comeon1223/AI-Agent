import os
from dotenv import load_dotenv
load_dotenv(override=True)
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
DEEPSEEK_API_KEY = os.getenv("RAG_LLM_API_KEY")           # DeepSeek API密钥
DEEPSEEK_BASE_URL = os.getenv("RAG_LLM_BASE_URL")        # DeepSeek API端点
MODEL_NAME = os.getenv("RAG_LLM_MODEL")            # DeepSeek 模型名称
# print("DEEPSEEK_API_KEY:", DEEPSEEK_API_KEY)

#模型llm调用
#方式一
llm = init_chat_model(
    model=MODEL_NAME,  #模型名称
    model_provider="deepseek",  # 模型厂商，兼容 OpenAI 格式
    base_url=DEEPSEEK_BASE_URL,  # DeepSeek API端点
    api_key=DEEPSEEK_API_KEY , #你的-api-key
)

deepseek_llm = init_chat_model(
    model=MODEL_NAME,  #模型名称
    model_provider="deepseek",  # 模型厂商，兼容 OpenAI 格式
    base_url=DEEPSEEK_BASE_URL,  # DeepSeek API端点
    api_key=DEEPSEEK_API_KEY , #你的-api-key
)

# basellm = init_chat_model(
#     model="deepseek-ai/DeepSeek-V4-Flash",
#     # model_provider="baselind",
#     base_url=os.getenv("BASE_URL"),
#     api_key=os.getenv("API_KEY"),
# )
#方式二
from langchain_openai import ChatOpenAI
# llm = ChatOpenAI(
#     model=MODEL_NAME,  # 模型名称
#     base_url=DEEPSEEK_BASE_URL,  # DeepSeek API端点
#     api_key=DEEPSEEK_API_KEY,  # 你的-api-key
# )

