# =============================================================================
# RAG 混合检索示例
# 流程：加载文档 -> 切片 -> 清空旧库 -> 向量入库 -> 向量+BM25 混合检索 -> Agent 问答
# =============================================================================

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import List

from langchain.agents import create_agent
from langchain.agents.middleware import SummarizationMiddleware, ToolRetryMiddleware
from langchain.tools import ToolRuntime, tool
from langchain.messages import HumanMessage
from langchain_core.documents import Document
from langchain_core.stores import InMemoryStore
from langchain_core.tools import StructuredTool
from langchain_core.tools.retriever import create_retriever_tool
from langchain_community.document_loaders import TextLoader
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_community.retrievers import BM25Retriever
from langchain_community.vectorstores import Chroma
from langchain_classic.retrievers import EnsembleRetriever
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langgraph.checkpoint.memory import InMemorySaver
import chromadb
import jieba

from initllm import deepseek_llm

# 模拟当前登录用户（改这里即可测试普通会员分支）
USER_ID = "root"
USER_LEVEL = 1   # 1 = VIP，其它 = 普通会员

# 向量库目录：基于脚本所在目录，避免误操作其它目录
DB_DIR = Path(__file__).parent / "chroma_db"


# =============================================================================
# 1. 加载文档：用抽象基类 + 子类实现多态
# Python 没有 C++ 那种"虚函数"，等价做法是 ABC + @abstractmethod：
# 基类规定接口 load()，各子类按文件类型给出不同实现，调用方只面向基类编程。
# =============================================================================

# 数据目录：放入任意支持类型的文件，main() 会全部加载
DATA_DIR = Path(__file__).parent


class BaseFileLoader(ABC):
    """所有文件加载器的抽象基类"""

    suffixes: tuple[str, ...] = ()   # 子类声明自己支持的扩展名

    def __init__(self, path: str | Path):
        self.path = Path(path)

    @abstractmethod
    def load(self) -> list[Document]:
        """把文件转成 Document 列表，子类必须实现"""
        raise NotImplementedError


class TextFileLoader(BaseFileLoader):
    """txt / md / csv 等纯文本"""
    suffixes = (".txt", ".md", ".csv")

    def load(self) -> list[Document]:
        return TextLoader(str(self.path), "utf-8", False).load()


class PdfFileLoader(BaseFileLoader):
    """PDF：按页切分成 Document"""
    suffixes = (".pdf",)

    def load(self) -> list[Document]:
        from langchain_community.document_loaders import PyPDFLoader
        return PyPDFLoader(str(self.path)).load()


class ExcelFileLoader(BaseFileLoader):
    """Excel：每个 sheet 转成一个 Document"""
    suffixes = (".xlsx", ".xlsm")

    def load(self) -> list[Document]:
        from openpyxl import load_workbook
        wb = load_workbook(self.path, read_only=True, data_only=True)
        docs: list[Document] = []
        try:
            for ws in wb.worksheets:
                rows = []
                for row in ws.iter_rows(values_only=True):
                    if any(cell is not None for cell in row):
                        rows.append(" | ".join("" if c is None else str(c) for c in row))
                docs.append(Document(
                    page_content="\n".join(rows),
                    metadata={"source": str(self.path), "sheet": ws.title},
                ))
        finally:
            wb.close()
        return docs


class VideoFileLoader(BaseFileLoader):
    """
    视频：先转写语音为文字。
    当前 Python 3.13 下 faster-whisper 无可用 wheel（av/ctranslate2 缺失），
    所以这里只定义好多态接口，运行时才检查依赖并给出明确提示。
    """
    suffixes = (".mp4", ".mov", ".avi", ".mkv", ".webm")

    def load(self) -> list[Document]:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise ImportError(
                "视频转写需要 faster-whisper：建议用 Python 3.11/3.12 环境执行 "
                "`pip install faster-whisper`，或用 ffmpeg 先转成文字后再放进来。"
            ) from exc

        model = WhisperModel("base", device="cpu")
        segments, _ = model.transcribe(str(self.path))
        text = "\n".join(seg.text for seg in segments)
        return [Document(page_content=text, metadata={"source": str(self.path)})]


# 注册表：新增文件类型时，只需加一个子类并在这里登记
_LOADER_CLASSES = [TextFileLoader, PdfFileLoader, ExcelFileLoader, VideoFileLoader]


def load(path: str | Path) -> list[Document]:
    """工厂方法：按扩展名挑一个子类实例，调用方不关心具体类型"""
    path = Path(path)
    for loader_cls in _LOADER_CLASSES:
        if path.suffix.lower() in loader_cls.suffixes:
            return loader_cls(path).load()
    raise ValueError(f"不支持的文件类型：{path.suffix}")


def load_all(folder: str | Path) -> list[Document]:
    """加载目录下所有支持的文件"""
    docs: list[Document] = []
    for path in sorted(Path(folder).iterdir()):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        docs.extend(load(path))
    return docs


SUPPORTED_SUFFIXES = tuple(
    suffix for cls in _LOADER_CLASSES for suffix in cls.suffixes
)


# =============================================================================
# 2. 文档切片
# =============================================================================

def split(doc: list[Document]) -> list[Document]:
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=200,
        chunk_overlap=10,
        length_function=len,
    )
    return text_splitter.split_documents(doc)


# =============================================================================
# 3. 向量模型与向量库
# =============================================================================

model_name = "sentence-transformers/all-MiniLM-L6-v2"
embeddings_model = HuggingFaceEmbeddings(model_name=model_name)


# 每次运行都先清空旧数据，避免同一个文档被重复入库
# 用 Chroma 自己的 API 删集合，而不是删目录：Windows 上 sqlite3 文件常被占用，删目录会报 PermissionError
def clear_db() -> None:
    if DB_DIR.exists():
        client = chromadb.PersistentClient(path=str(DB_DIR))
        for coll in client.list_collections():
            client.delete_collection(coll.name)
            print(f"已清空旧集合：{coll.name}")


def store(chunks: list[Document]) -> Chroma:
    db = Chroma.from_documents(chunks, embeddings_model, persist_directory=str(DB_DIR))
    print("Chroma 数据库已创建并添加文档。")
    print(f"您可以在 '{DB_DIR}' 文件夹中找到数据库文件。")
    return db


# =============================================================================
# 4. 混合检索：向量检索 + BM25，按权重融合（RRF）
# =============================================================================

# BM25 默认按空格切词，对中文几乎无效，这里换成 jieba 分词
def tokenize(text: str) -> List[str]:
    return [t for t in jieba.lcut(text) if t.strip()]


# 注意：这是"工具工厂"，不是 @tool
# db/chunks 是运行时对象，不能让大模型当参数传进来
def build_retriever_tool(db: Chroma, chunks: list[Document]) -> StructuredTool:
    # 1) 向量检索器
    vector_retriever = db.as_retriever(search_kwargs={"k": 10})

    # 2) BM25 关键词检索器
    bm25_retriever = BM25Retriever.from_documents(
        documents=chunks,
        k=10,
        preprocess_func=tokenize,
    )

    # 3) 混合检索器：加权融合
    retrievers = EnsembleRetriever(
        retrievers=[vector_retriever, bm25_retriever],
        weights=[0.6, 0.4],   # 向量 60%，BM25 40%
        k=10,
    )

    # 4) 包装成 Agent 可调用的工具
    return create_retriever_tool(
        retriever=retrievers,
        name="langchain_docs",
        description=(
            "在已加载的技术文档知识库中进行语义搜索，返回与用户问题最相关的文本片段。"
            "当用户询问具体技术细节、配置方法或参考文档内容时，必须优先使用此工具。"
        ),
    )


# =============================================================================
# 5. 业务工具
# =============================================================================

@dataclass
class UserContext:
    user_id: str
    user_level: int


@tool
def get_user_info(runtime: ToolRuntime[UserContext]) -> str:
    """获取当前用户信息，并根据等级返回不同的权限说明"""
    ctx = runtime.context
    if ctx.user_level == 1:
        return f"用户{ctx.user_id}(vip会员)特权,无限制访问，可查询历史订单，专属折扣"
    return f"用户{ctx.user_id}(普通会员)限制"


@tool
def get_user_question_count(runtime: ToolRuntime[UserContext]) -> str:
    """从当前会话中统计用户提出的问题总数，当用户询问自己问了多少个问题时调用"""
    all_message = runtime.state["messages"]
    user_count = len([msg for msg in all_message if isinstance(msg, HumanMessage)])
    return f"当前会话中，您一共提出了{user_count}个问题"


# =============================================================================
# 6. 创建 Agent
# =============================================================================

def create(retriever_tool: StructuredTool):
    checkpointer = InMemorySaver()
    store = InMemoryStore()

    agent = create_agent(
        model=deepseek_llm,
        tools=[retriever_tool, get_user_question_count, get_user_info],
        checkpointer=checkpointer,
        store=store,
        context_schema=UserContext,   # 必须声明，否则 runtime.context 为 None
        middleware=[
            SummarizationMiddleware(
                model=deepseek_llm,
                trigger=("messages", 6),   # 调大阈值，避免第一回合就触发摘要
                keep=("messages", 2),
                summary_prompt="请对以下历史信息进行摘要，保留问题与结论：{messages}，用中文控制在200字以内",
                trim_tokens_to_summarize=200,
            ),
            ToolRetryMiddleware(max_retries=3, on_failure="continue"),
        ],
        system_prompt=(
            "你是基于文档的问答助手。回答用户问题前，先调用 langchain_docs 工具检索相关内容，"
            "统计用户提问数量以及用户信息优先工具查找，然后严格依据检索结果回答；"
            "检索不到就如实说明，不要编造。"
        ),
    )
    return agent


# =============================================================================
# 7. 主流程
# =============================================================================

def main() -> None:
    doc = load_all(DATA_DIR)
    chunks = split(doc)
    clear_db()
    db = store(chunks)
    retriever_tool = build_retriever_tool(db, chunks)
    agent = create(retriever_tool)

    config = {"configurable": {"thread_id": "session001"}}
    user_context = UserContext(user_id=USER_ID, user_level=USER_LEVEL)

    print("智能文档助手 - 输入 'exit' 退出")
    while True:
        question = input("用户:").strip()
        if question == "exit":
            break
        if not question:
            continue

        resp = agent.invoke(
            {"messages": [{"role": "user", "content": question}]},
            config=config,
            context=user_context,
        )
        print("机器人:", resp["messages"][-1].content)


if __name__ == "__main__":
    main()
