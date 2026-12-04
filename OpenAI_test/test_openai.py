import os

from openai import OpenAI
from agents import Runner,Agent
# 从环境变量读取密钥，不要硬编码在源码中
api_key = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("OPENAI_API_KEY")
if not api_key:
    raise RuntimeError("请先设置环境变量 DEEPSEEK_API_KEY（或 OPENAI_API_KEY）")

# 注意：OPENAI_API_URL 不是 openai SDK 识别的环境变量，必须显式传 base_url
# 否则 SDK 默认访问 https://api.openai.com/v1，在国内通常会连接超时
client = OpenAI(
    api_key=api_key,
    base_url="https://api.deepseek.com/v1",
    timeout=30.0,
)

completion = client.chat.completions.create(
    model="deepseek-v4-flash",
    messages=[
        {
            "role": "system",
            "content": "你是一个有用的助手。"
        },
        {
            "role": "user", # user   assistant(AI助手的消息)  system(系统代表给LLM的设定)
            "content": "你是谁？" #内容 
        },
        
    ],
    temperature=0.7, #0-2 值越大越不保守
    # stream = True, #流式输出
    
)

print(completion.choices[0].message.content)
# 逐步、增量输出内容
# for chunk in completion:
#     # if chunk.choices[0].delta.get("content"):
#     print(chunk.choices[0].delta.content, end="|", flush=True)
