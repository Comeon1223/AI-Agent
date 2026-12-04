"""RAG 客户端（Gradio 界面）。

只负责界面与事件绑定，所有业务逻辑都在 rag/service.py 里。
启动：python app.py
"""

from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path

import gradio as gr

import config
from rag.service import RAGService

UPLOAD_DIR = config.DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

service = RAGService()

EMBEDDING_CHOICES = [
    "BAAI/bge-small-zh-v1.5",
    "BAAI/bge-base-zh-v1.5",
    "BAAI/bge-large-zh-v1.5",
]


# ==================== 知识库 ====================
def save_uploads(files) -> str:
    """把 Gradio 的临时文件复制进项目目录，否则重启就没了。"""
    if not files:
        return "没有选择文件"

    saved = []
    for item in files:
        src = Path(item if isinstance(item, str) else item.name)
        if src.suffix.lower() not in {".md", ".txt", ".markdown", ".pdf"}:
            continue
        target = UPLOAD_DIR / src.name
        shutil.copy2(src, target)
        saved.append(src.name)

    if not saved:
        return "没有可用的文件（只支持 .md / .txt / .pdf）"
    return f"已保存 {len(saved)} 个文件到知识库目录：{', '.join(saved)}"


def library_status() -> str:
    stats = service.stats()
    if not stats.total_chunks:
        return "**知识库为空**，上传文档后点击「入库」"
    files = "、".join(stats.sources[:8]) or "—"
    more = "" if stats.total_sources <= 8 else f" 等 {stats.total_sources} 个"
    return f"**库内 {stats.total_chunks} 条向量**，来源：{files}{more}"


def preview_split(chunk_size: int, chunk_overlap: int):
    documents = service.load_documents([config.DATA_DIR])
    if not documents:
        return [], "知识库目录里没有可读文档"

    chunks = service.preview_split([config.DATA_DIR], chunk_size, chunk_overlap)
    rows = [
        [
            index + 1,
            Path(c.metadata.get("source", "")).name,
            len(c.content),
            c.content.replace("\n", " ")[:80],
        ]
        for index, c in enumerate(chunks)
    ]
    total_chars = sum(len(d.content) for d in documents)
    message = (
        f"{len(documents)} 篇文档（{total_chars} 字）→ 切成 **{len(chunks)} 块**，"
        f"平均 {total_chars // max(len(chunks), 1)} 字/块，重叠 {chunk_overlap} 字"
    )
    return rows, message


def do_ingest(chunk_size: int, chunk_overlap: int):
    # 切分参数直接传给 ingest，不改全局配置，
    # 避免 pipeline 被销毁导致下次提问重新加载模型
    report = service.ingest(
        [config.DATA_DIR], chunk_size=chunk_size, chunk_overlap=chunk_overlap
    )
    if not report.documents:
        return "**入库失败**：知识库目录里没有可读文档", library_status()
    message = (
        f"入库完成：{report.documents} 篇文档 → {report.chunks} 块 → "
        f"写入 {report.written} 条向量"
    )
    return message, library_status()


def do_reset():
    service.reset()
    return (
        "向量库已清空。表格里是上一次的切分预览，入库前请重新点「预览切分」。",
        library_status(),
        [],
    )


# ==================== 模型配置 ====================
def apply_settings(
    embedding_model, device, collection, distance,
    chunk_size, chunk_overlap, top_k,
    llm_base_url, llm_model, llm_api_key, temperature,
):
    old = service.settings
    new = service.update_settings(
        embedding_model=embedding_model,
        device=device,
        collection=collection,
        distance=distance,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        top_k=top_k,
        llm_base_url=llm_base_url,
        llm_model=llm_model,
        llm_api_key=llm_api_key,
        llm_temperature=temperature,
    )

    lines = [
        f"配置已应用：{new.embedding_model}（{new.device}）· "
        f"集合 `{new.collection}` · {new.distance} · top_k={new.top_k}"
    ]
    if service.needs_rebuild(old, new):
        lines.append(
            "⚠️ 你改动了向量模型 / 集合名 / 距离度量，**已有向量不再兼容**，"
            "请到「知识库」页先清空再重新入库。"
        )
    elif old.chunk_size != new.chunk_size or old.chunk_overlap != new.chunk_overlap:
        lines.append("切分参数变了，需要重新入库才会生效（旧块仍是按旧参数切的）。")
    return "\n\n".join(lines)


def model_hint():
    if service.settings.llm_api_key:
        return f"生成模型：`{service.settings.llm_model}`（已配置 Key）"
    return "未配置 API Key，聊天只返回检索片段，不做生成"


# ==================== 聊天 ====================
def format_hits(contexts) -> str:
    if not contexts:
        return "_没有召回任何片段_"
    blocks = []
    for index, hit in enumerate(contexts, start=1):
        source = Path(hit.chunk.metadata.get("source", "未知")).name
        content = hit.chunk.content.replace("\n", " ").strip()
        blocks.append(
            f"**[{index}] 相似度 {hit.score:.4f}** · `{source}`\n\n"
            f"> {content[:200]}{'…' if len(content) > 200 else ''}"
        )
    return "\n\n".join(blocks)


def respond(message: str, history: list):
    if not message.strip():
        return history, "", ""

    history = history or []
    try:
        answer = service.chat(message)
    except Exception as exc:  # 界面不能因为一次异常就崩掉
        history.append({"role": "user", "content": message})
        history.append({"role": "assistant", "content": f"出错了：{exc}"})
        return history, "", ""

    reply = answer.answer or "（未配置 API Key，仅返回左侧召回片段）"
    history.append({"role": "user", "content": message})
    history.append({"role": "assistant", "content": reply})
    return history, "", format_hits(answer.contexts)


# ==================== 界面 ====================
def build_ui() -> gr.Blocks:
    with gr.Blocks(title="RAG 知识库工作台") as demo:
        gr.Markdown(
            "# RAG 知识库工作台\n"
            "上传文档 → 调切分参数 → 入库 → 对话问答。"
            "所有组件可在「模型配置」里替换。"
        )

        # ---------- 知识库 ----------
        with gr.Tab("知识库"):
            with gr.Row():
                with gr.Column(scale=1):
                    uploader = gr.File(
                        label="上传文档（.md / .txt / .pdf，可多选）",
                        file_count="multiple",
                        file_types=[".md", ".txt", ".markdown", ".pdf"],
                    )
                    upload_btn = gr.Button("保存到知识库目录", variant="secondary")
                    upload_msg = gr.Markdown("")

                    gr.Markdown("---")
                    chunk_size = gr.Slider(
                        100, 1200, value=config.CHUNK_SIZE, step=50,
                        label="块大小（chunk_size，字）",
                    )
                    chunk_overlap = gr.Slider(
                        0, 300, value=config.CHUNK_OVERLAP, step=10,
                        label="重叠字数（chunk_overlap）",
                    )
                    with gr.Row():
                        preview_btn = gr.Button("预览切分", variant="secondary")
                        ingest_btn = gr.Button("切分并入库", variant="primary")
                    reset_btn = gr.Button("清空向量库", variant="stop")

                with gr.Column(scale=2):
                    status_md = gr.Markdown(library_status())
                    split_msg = gr.Markdown("")
                    preview_table = gr.Dataframe(
                        headers=["#", "来源", "字数", "内容预览"],
                        datatype=["number", "str", "number", "str"],
                        wrap=True,
                        label="切分预览",
                    )

            upload_btn.click(save_uploads, [uploader], [upload_msg]).then(
                lambda: library_status(), None, [status_md]
            )
            preview_btn.click(
                preview_split, [chunk_size, chunk_overlap], [preview_table, split_msg]
            )
            ingest_btn.click(
                do_ingest, [chunk_size, chunk_overlap], [split_msg, status_md]
            )
            reset_btn.click(do_reset, None, [split_msg, status_md, preview_table])

        # ---------- 模型配置 ----------
        with gr.Tab("模型配置"):
            gr.Markdown("改完点「应用配置」。向量模型 / 集合名 / 距离度量改动后需要重建库。")
            with gr.Row():
                with gr.Column():
                    gr.Markdown("### 向量化")
                    embedding_model = gr.Dropdown(
                        EMBEDDING_CHOICES,
                        value=service.settings.embedding_model,
                        label="BGE 模型",
                        allow_custom_value=True,
                    )
                    device = gr.Dropdown(
                        ["cpu", "cuda"], value=service.settings.device, label="运行设备"
                    )

                    gr.Markdown("### 向量库")
                    collection = gr.Textbox(
                        value=service.settings.collection, label="集合名（collection）"
                    )
                    distance = gr.Dropdown(
                        ["cosine", "l2", "ip"],
                        value=service.settings.distance,
                        label="距离度量",
                    )

                with gr.Column():
                    gr.Markdown("### 切分与检索")
                    cfg_chunk_size = gr.Slider(
                        100, 1200, value=service.settings.chunk_size, step=50,
                        label="块大小",
                    )
                    cfg_chunk_overlap = gr.Slider(
                        0, 300, value=service.settings.chunk_overlap, step=10,
                        label="重叠字数",
                    )
                    top_k = gr.Slider(
                        1, 10, value=service.settings.top_k, step=1, label="召回条数 top_k"
                    )

                    gr.Markdown("### 生成模型")
                    llm_base_url = gr.Textbox(
                        value=service.settings.llm_base_url, label="Base URL"
                    )
                    llm_model = gr.Textbox(
                        value=service.settings.llm_model, label="模型名"
                    )
                    llm_api_key = gr.Textbox(
                        value=service.settings.llm_api_key,
                        label="API Key",
                        type="password",
                    )
                    temperature = gr.Slider(
                        0.0, 1.0, value=service.settings.llm_temperature, step=0.1,
                        label="temperature",
                    )

            apply_btn = gr.Button("应用配置", variant="primary")
            apply_msg = gr.Markdown(model_hint())

            apply_btn.click(
                apply_settings,
                [
                    embedding_model, device, collection, distance,
                    cfg_chunk_size, cfg_chunk_overlap, top_k,
                    llm_base_url, llm_model, llm_api_key, temperature,
                ],
                [apply_msg],
            ).then(lambda: library_status(), None, [status_md])

        # ---------- 聊天 ----------
        with gr.Tab("聊天"):
            with gr.Row():
                with gr.Column(scale=3):
                    chatbot = gr.Chatbot(
                        label="对话",
                        height=520,
                        buttons=["copy"],
                        feedback_options=None,
                    )
                    with gr.Row():
                        question = gr.Textbox(
                            placeholder="输入问题后回车…",
                            label="",
                            scale=5,
                            lines=1,
                        )
                        send_btn = gr.Button("发送", variant="primary", scale=1)
                    clear_btn = gr.Button("清空对话", variant="secondary")

                with gr.Column(scale=2):
                    gr.Markdown("### 召回片段")
                    hits_md = gr.Markdown("_提问后这里显示召回的资料片段_")

            send_btn.click(respond, [question, chatbot], [chatbot, question, hits_md])
            question.submit(respond, [question, chatbot], [chatbot, question, hits_md])
            clear_btn.click(lambda: ([], "", ""), None, [chatbot, question, hits_md])

            # 清空向量库时召回区也一起清掉，否则会看到旧库的检索结果
            reset_btn.click(lambda: "_向量库已清空_", None, [hits_md])

        gr.Markdown(
            "---\n"
            f"数据目录：`{config.DATA_DIR}` ｜ 向量库：`{config.CHROMA_PERSIST_DIR}`"
        )

    return demo


if __name__ == "__main__":
    ui = build_ui()

    def _warmup() -> None:
        try:
            cost = service.warmup()
            print(f"[warmup] 向量模型预加载完成，用时 {cost:.1f}s")
        except Exception as exc:  # 预热失败不能影响主流程
            print(f"[warmup] 预加载失败：{exc}")

    # 后台预热：等你打开页面、输完问题时模型通常已就绪
    threading.Thread(target=_warmup, daemon=True, name="warmup").start()

    ui.launch(
        theme=gr.themes.Soft(),
        server_name="127.0.0.1",
        server_port=7860,
        inbrowser=os.environ.get("RAG_NO_BROWSER") != "1",
        show_error=True,
    )
