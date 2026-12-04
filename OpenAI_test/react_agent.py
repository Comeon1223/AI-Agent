"""从零实现的 ReAct Agent，重点体现记忆管理。

参考：zuozewei《从零实现 ReAct Agent：完整技术实现指南》

相比博客原版，这里补了几处工程化处理：
  1. 记忆分三层：system 常驻 / 活跃消息 / 归档消息，超限不丢弃而是归档
  2. 推理轨迹（scratchpad）与长期对话记忆分离，历史消息保持干净
  3. JSON 持久化，重启进程后能恢复上下文
  4. 工具参数按签名类型自动转换，工具异常兜底成 Observation 而不是崩溃
  5. Action 解析支持多种格式，模型少写一个冒号也不至于崩
"""

import inspect
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import config
from tools import TOOL_EXAMPLES, TOOL_REGISTRY


# ---------- 记忆 ----------
class ConversationMemory:
    """对话记忆，三层结构。

    system   : 身份设定，每次调用都放在最前面，不参与淘汰
    messages : 活跃记忆，真正发给模型的历史
    archive  : 超出上限被挤出的旧消息，仍保留在磁盘上，只是不再发给模型
    """

    def __init__(self, max_messages=20, storage_path=None):
        self.max_messages = max_messages
        self.storage_path = Path(storage_path) if storage_path else None
        self.messages = []
        self.archive = []
        self._restore()

    def add(self, role, content):
        self.messages.append({"role": role, "content": content})
        self._trim()

    def add_user(self, content):
        self.add("user", content)

    def add_assistant(self, content):
        self.add("assistant", content)

    def _trim(self):
        """超出上限时把最早的对话移入归档，而不是直接删除。"""
        if self.max_messages <= 0 or len(self.messages) <= self.max_messages:
            return
        overflow = len(self.messages) - self.max_messages
        self.archive.extend(self.messages[:overflow])
        self.messages = self.messages[overflow:]

    def stats(self):
        return {
            "active": len(self.messages),
            "archived": len(self.archive),
            "limit": self.max_messages,
        }

    def clear(self, keep_archive=True):
        self.messages.clear()
        if not keep_archive:
            self.archive.clear()
        self.save()

    def save(self):
        if not self.storage_path:
            return
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "messages": self.messages,
            "archive": self.archive,
        }
        self.storage_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _restore(self):
        if not self.storage_path or not self.storage_path.exists():
            return
        try:
            payload = json.loads(self.storage_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        self.messages = payload.get("messages", [])
        self.archive = payload.get("archive", [])


# ---------- Prompt ----------
def build_react_prompt(tools):
    """把工具注册表拼成 ReAct 的 system prompt。"""
    lines = []
    for name, fn in tools.items():
        doc = (fn.__doc__ or "").strip().splitlines()[0] if fn.__doc__ else ""
        example = TOOL_EXAMPLES.get(name, "参数")
        lines.append(f"- {name}: {doc}")
        lines.append(f"  用法示例 -> Action: {name}: {example}")
    tool_text = "\n".join(lines)

    return f"""你是一个会使用工具的智能助手，按 ReAct 模式工作。

每一轮严格按下面的格式输出：

Thought: 说明你此刻的想法，还缺什么信息
Action: 工具名: 参数
PAUSE

收到 Observation 后继续下一轮。信息足够时，直接输出：

Answer: 给用户的最终回答

可用工具：
{tool_text}

规则：
1. 每轮只调用一个工具。
2. Action 必须严格写成 "Action: 工具名: 参数"，参数不要加引号或代码块。
3. 一旦输出 Answer 就停止，不要再输出 Action。
4. 工具返回错误时，读懂原因再决定重试还是直接给出 Answer。
5. 问题自己能回答就不必调用工具。
6. 记住对话历史里用户说过的信息，回答时直接用，不要重复询问。
"""


# ---------- 解析 ----------
ACTION_PATTERNS = [
    re.compile(r"^\s*Action:\s*(\w+)\s*:\s*(.+?)\s*$", re.MULTILINE),
    re.compile(r"^\s*Action:\s*(\w+)\s+(.+?)\s*$", re.MULTILINE),
]


def parse_action(text):
    """从模型输出里解析出 (工具名, 参数字符串)。"""
    for pattern in ACTION_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1), match.group(2).strip().strip("\"'`")
    return None


def extract_answer(text):
    """取 Answer: 之后的内容；没有 Answer 标记时返回原文。"""
    match = re.search(r"Answer:\s*(.*)", text, re.DOTALL)
    if match:
        return match.group(1).strip()
    return text.strip()


# ---------- ReAct 引擎 ----------
class ReActAgent:
    """Thought -> Action -> Observation 循环，带记忆。"""

    def __init__(self, tools=None, memory=None, max_turns=None, model=None, verbose=True):
        self.tools = tools or TOOL_REGISTRY
        self.max_turns = max_turns or config.REACT_MAX_TURNS
        self.model = model or config.DEFAULT_MODEL
        self.verbose = verbose
        self.client = config.create_client()
        self.system_prompt = build_react_prompt(self.tools)
        self.memory = memory or ConversationMemory(
            max_messages=config.MEMORY_MAX_MESSAGES,
            storage_path=config.MEMORY_PATH,
        )

    def run(self, query):
        """回答一个问题，内部可能经历多轮工具调用。"""
        self.memory.add_user(query)
        scratchpad = []  # 本次推理的临时轨迹，不写进长期记忆
        answer = None

        for turn in range(1, self.max_turns + 1):
            reply = self._think(scratchpad)
            scratchpad.append({"role": "assistant", "content": reply})

            if self.verbose:
                print(f"\n[第 {turn} 轮] {reply.strip()}")

            action = parse_action(reply)
            if not action:
                answer = extract_answer(reply)
                break

            tool_name, raw_args = action
            observation = self._execute(tool_name, raw_args)
            scratchpad.append(
                {"role": "user", "content": f"Observation: {observation}"}
            )

            if self.verbose:
                print(f"  -> 调用 {tool_name}({raw_args}) = {observation}")

        if answer is None:
            answer = self._force_answer(scratchpad)

        self.memory.add_assistant(answer)
        self.memory.save()
        return answer

    def _messages_with(self, scratchpad):
        """system + 长期记忆 + 本次推理轨迹。"""
        payload = [{"role": "system", "content": self.system_prompt}]
        payload.extend(self.memory.messages)
        payload.extend(scratchpad)
        return payload

    def _think(self, scratchpad):
        response = self.client.chat.completions.create(
            model=self.model,
            messages=self._messages_with(scratchpad),
            temperature=config.REACT_TEMPERATURE,
        )
        return response.choices[0].message.content or ""

    def _force_answer(self, scratchpad):
        """轮次用尽时，要求模型基于已有观察收尾。"""
        messages = self._messages_with(scratchpad)
        messages.append(
            {
                "role": "user",
                "content": "已达到最大推理轮次，请只输出一行以 Answer: 开头的结论。",
            }
        )
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=config.REACT_TEMPERATURE,
        )
        return extract_answer(response.choices[0].message.content or "")

    def _execute(self, name, raw_args):
        """查找工具并执行，任何异常都转成 Observation 文本。"""
        fn = self.tools.get(name)
        if fn is None:
            available = ", ".join(self.tools)
            return f"错误：不存在工具 {name}，可用工具：{available}"

        try:
            args = self._coerce_args(fn, raw_args)
            return str(fn(*args))
        except Exception as exc:
            return f"错误：{name} 执行失败（{type(exc).__name__}: {exc}）"

    @staticmethod
    def _coerce_args(fn, raw_args):
        """按函数签名把字符串参数转成对应的类型。"""
        params = list(inspect.signature(fn).parameters.values())
        if not params:
            return ()

        if len(params) == 1:
            raw_values = [raw_args]
        else:
            raw_values = [item.strip() for item in raw_args.split(",")]

        typed = []
        for param, value in zip(params, raw_values):
            annotation = param.annotation
            try:
                if annotation in (int, float, bool):
                    typed.append(annotation(value))
                else:
                    typed.append(value)
            except (TypeError, ValueError):
                typed.append(value)
        return tuple(typed)


if __name__ == "__main__":
    agent = ReActAgent()

    print("=" * 60)
    print("第 1 轮：需要多步推理的问题（顺便告知名字）")
    print("=" * 60)
    print(
        "\n最终回答：",
        agent.run("我叫小明。3公斤苹果和2公斤香蕉一共多少钱？"),
    )

    # print("\n" + "=" * 60)
    # print("第 2 轮：考察记忆（同一进程内，上一轮说过的话）")
    # print("=" * 60)
    # print("\n最终回答：", agent.run("我叫什么名字？"))

    print("\n记忆状态：", agent.memory.stats())
    print("归档消息：", len(agent.memory.archive), "条")
    print("记忆文件：", config.MEMORY_PATH)
