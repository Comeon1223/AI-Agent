"""RAG demo 入口。

用法：
    python main.py                 跑一遍完整演示（建库 + 三个预设问题）
    python main.py ingest          只建库
    python main.py ask "问题"       问一次
    python main.py repl            交互问答
    python main.py info            查看组件与库状态
    python main.py reset           清空向量库
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import config
from rag import RAGPipeline, registry

DEMO_QUESTIONS = [
    "什么是 RAG？它解决了大模型的什么问题？",
    "BGE 有哪些模型规格？bge-small-zh-v1.5 的向量维度是多少？",
    "Chroma 支持哪些距离度量？怎么持久化？",
]


def build_store():
    """只建向量库，不加载向量模型。info / reset 用。"""
    return registry.create_store(
        config.STORE_PROVIDER,
        persist_dir=config.CHROMA_PERSIST_DIR,
        collection_name=config.CHROMA_COLLECTION,
        distance=config.CHROMA_DISTANCE,
    )


def build_pipeline(with_generator: bool = True) -> RAGPipeline:
    """装配流水线。

    这里只出现「名字 + 参数」，具体用哪个实现由 registry 决定。
    """
    loader = registry.create_loader("auto")
    splitter = registry.create_splitter(
        "paragraph",
        chunk_size=config.CHUNK_SIZE,
        chunk_overlap=config.CHUNK_OVERLAP,
    )
    embedding = registry.create_embedding(
        config.EMBEDDING_PROVIDER,
        model_name=config.BGE_MODEL_NAME,
        device=config.BGE_DEVICE,
        batch_size=config.BGE_BATCH_SIZE,
    )
    store = registry.create_store(
        config.STORE_PROVIDER,
        persist_dir=config.CHROMA_PERSIST_DIR,
        collection_name=config.CHROMA_COLLECTION,
        distance=config.CHROMA_DISTANCE,
    )

    generator = None
    if with_generator and config.LLM_API_KEY:
        generator = registry.create_generator(
            "openai_compatible",
            api_key=config.LLM_API_KEY,
            base_url=config.LLM_BASE_URL,
            model=config.LLM_MODEL,
            temperature=config.LLM_TEMPERATURE,
        )

    return RAGPipeline(loader, splitter, embedding, store, generator)


def print_answer(answer) -> None:
    print(f"\n{'=' * 60}")
    print(f"问：{answer.question}")
    if answer.answer:
        print(f"\n答：{answer.answer}")
    else:
        print("\n答：（未配置 LLM API Key，只展示检索结果）")

    print("\n召回片段：")
    for index, hit in enumerate(answer.contexts, start=1):
        source = hit.chunk.metadata.get("source", "未知来源")
        snippet = hit.chunk.content.replace("\n", " ")[:90]
        print(f"  [{index}] 相似度 {hit.score:.4f} | {source}")
        print(f"      {snippet}...")


def cmd_ingest(pipeline: RAGPipeline) -> None:
    report = pipeline.ingest([config.DATA_DIR])
    print(
        f"入库完成：文档 {report.documents} 篇 → 切分 {report.chunks} 块 → 写入 {report.written} 条"
    )
    print(f"库内当前共 {pipeline.size} 条向量")


def cmd_ask(pipeline: RAGPipeline, question: str, top_k: int) -> None:
    if not question:
        print("请提供问题，例如：python main.py ask \"什么是 RAG\"")
        return
    print_answer(pipeline.query(question, top_k=top_k))


def cmd_repl(pipeline: RAGPipeline, top_k: int) -> None:
    print("进入交互模式，输入 exit 退出")
    while True:
        try:
            question = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if question.lower() in {"exit", "quit", "q"}:
            break
        if not question:
            continue
        print_answer(pipeline.query(question, top_k=top_k))


def cmd_info(store) -> None:
    print("已注册组件：")
    for kind, names in registry.describe().items():
        print(f"  {kind:12s} {', '.join(names) or '（空）'}")
    print(f"\n向量库：{config.CHROMA_PERSIST_DIR}")
    print(f"集合名：{config.CHROMA_COLLECTION}")
    print(f"库内条数：{store.count()}")
    print(f"生成模型：{config.LLM_MODEL if config.LLM_API_KEY else '未配置（仅检索）'}")


def cmd_demo(pipeline: RAGPipeline, top_k: int) -> None:
    cmd_ingest(pipeline)
    for question in DEMO_QUESTIONS:
        print_answer(pipeline.query(question, top_k=top_k))


REQUIRED_MODULES = ("chromadb", "sentence_transformers")


def _project_venv_python() -> Path:
    return Path(__file__).resolve().parent / ".venv" / "Scripts" / "python.exe"


def _running_in_project_venv() -> bool:
    venv_python = _project_venv_python()
    if not venv_python.exists():
        return False
    try:
        return Path(sys.executable).resolve() == venv_python.resolve()
    except OSError:
        return False


def _preflight() -> int:
    """检查运行环境。

    用错解释器时给出可执行的修复指令，而不是抛一长串 traceback。
    如果依赖装在别的环境里（比如 conda），只要导入得通就放行。
    """
    if _running_in_project_venv():
        return 0

    missing = []
    for module in REQUIRED_MODULES:
        try:
            __import__(module)
        except ModuleNotFoundError:
            missing.append(module)

    if not missing:
        return 0

    venv_python = _project_venv_python()
    print("\n[环境错误] 当前 Python 缺少依赖：" + ", ".join(missing))
    print("当前解释器：" + sys.executable)
    print("\n这个项目有独立的虚拟环境，请用它运行：")
    if venv_python.exists():
        print(f'  "{venv_python}" main.py')
        print("\n或者直接双击项目根目录的 run.bat")
    else:
        print("  python -m venv .venv")
        print(r"  .venv\Scripts\python.exe -m pip install -r requirements.txt")
    print()
    return 1


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    preflight_code = _preflight()
    if preflight_code:
        return preflight_code

    parser = argparse.ArgumentParser(description="RAG demo：BGE + Chroma")
    parser.add_argument(
        "command",
        nargs="?",
        default="demo",
        choices=["demo", "ingest", "ask", "repl", "info", "reset"],
    )
    parser.add_argument("question", nargs="?", default="")
    parser.add_argument("--top-k", type=int, default=config.TOP_K)
    args = parser.parse_args(argv)

    # reset / info 不需要加载向量模型，直接操作向量库
    if args.command == "reset":
        build_store().reset()
        print("向量库已清空")
        return 0

    if args.command == "info":
        cmd_info(build_store())
        return 0

    pipeline = build_pipeline()

    if args.command == "ingest":
        cmd_ingest(pipeline)
    elif args.command == "ask":
        cmd_ask(pipeline, args.question, args.top_k)
    elif args.command == "repl":
        cmd_repl(pipeline, args.top_k)
    else:
        cmd_demo(pipeline, args.top_k)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
