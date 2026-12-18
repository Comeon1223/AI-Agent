"""内置联网工具：web_search（Bing 结果页解析）与 fetch_webpage（抓取正文文本）。

不依赖 API Key。解析逻辑拆成纯函数（parse_bing_results / extract_text）方便单测；
搜索引擎被反爬或断网时返回可读的错误提示，不抛异常。
"""

from __future__ import annotations

import html as html_lib
import re
from html.parser import HTMLParser

import httpx
from langchain_core.tools import StructuredTool

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def _strip_tags(fragment: str) -> str:
    """去掉 HTML 标签并还原实体，压缩空白。"""
    return _SPACE_RE.sub(" ", html_lib.unescape(_TAG_RE.sub(" ", fragment))).strip()


def parse_bing_results(page: str, limit: int = 6) -> list[dict]:
    """从 Bing 搜索结果页 HTML 提取 title / url / snippet。"""
    results: list[dict] = []
    for block in re.split(r'<li class="b_algo"', page or "")[1:]:
        match = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not match:
            continue
        url = html_lib.unescape(match.group(1)).strip()
        if not url.startswith(("http://", "https://")):
            continue
        snippet_match = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        results.append(
            {
                "title": _strip_tags(match.group(2)),
                "url": url,
                "snippet": _strip_tags(snippet_match.group(1)) if snippet_match else "",
            }
        )
        if len(results) >= limit:
            break
    return results


class _TextExtractor(HTMLParser):
    """把 HTML 抽成纯文本（跳过 script/style/noscript）。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip_depth += 1
        elif tag in ("p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._skip_depth == 0:
            self.parts.append(data)


def extract_text(page: str, max_chars: int = 3000) -> str:
    """HTML → 纯文本（最多 max_chars 字）。"""
    parser = _TextExtractor()
    try:
        parser.feed(page or "")
    except Exception:
        pass
    text = "".join(parser.parts).replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:max_chars]


def web_search(query: str, limit: int = 6) -> str:
    """联网搜索（Bing），返回编号的标题 / 链接 / 摘要。"""
    query = (query or "").strip()
    if not query:
        return "请输入搜索关键词。"
    try:
        resp = httpx.get(
            "https://www.bing.com/search",
            params={"q": query, "setmkt": "zh-CN", "count": limit},
            headers=_HEADERS,
            timeout=20.0,
            follow_redirects=True,
        )
        resp.raise_for_status()
    except Exception as exc:
        return f"联网搜索失败：{exc}（可考虑在「工具」页配置搜索 API 或连接 MCP 搜索服务）"

    results = parse_bing_results(resp.text, limit=limit)
    if not results:
        return "搜索没有拿到结果（可能被反爬拦截），可换关键词或接入其他搜索工具。"
    lines = []
    for index, item in enumerate(results, 1):
        lines.append(f"{index}. {item['title']}\n   {item['url']}\n   {item['snippet']}")
    return "\n".join(lines)


def fetch_webpage(url: str, max_chars: int = 3000) -> str:
    """打开网页并提取正文纯文本。"""
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        return "fetch_webpage 需要一个 http(s) 开头的网址。"
    try:
        resp = httpx.get(url, headers=_HEADERS, timeout=20.0, follow_redirects=True)
        resp.raise_for_status()
    except Exception as exc:
        return f"打开网页失败：{exc}"

    ctype = (resp.headers.get("content-type") or "").lower()
    if "html" not in ctype and "text" not in ctype:
        return f"该地址不是网页文本（content-type={ctype}），无法提取正文。"
    text = extract_text(resp.text, max_chars=max_chars)
    return text or "网页没有可提取的正文。"


def make_web_tools() -> list[StructuredTool]:
    """生成内置联网工具（单参数 schema，方便模型调用）。"""

    def search(query: str) -> str:
        return web_search(query)

    def fetch(url: str) -> str:
        return fetch_webpage(url)

    return [
        StructuredTool.from_function(
            func=search,
            name="web_search",
            description="联网搜索网页。输入搜索关键词或问题，返回若干条标题、链接和摘要。",
        ),
        StructuredTool.from_function(
            func=fetch,
            name="fetch_webpage",
            description="打开一个网页并提取正文文本（纯文本，约 3000 字内）。输入一个 http(s) 网址。",
        ),
    ]
