"""路由条件的求值（内置规则，纯字符串/JSON 判断，不执行用户代码）。

支持的规则（when）：
- always        无条件
- contains      产出包含 value（忽略大小写）
- not_contains  产出不包含 value（忽略大小写）
- regex         产出匹配正则 value（忽略大小写）
- equals        整段产出（去首尾空白）等于 value（忽略大小写）
- starts_with   整段产出（去首尾空白）以 value 开头（忽略大小写）
- ends_with     整段产出（去首尾空白）以 value 结尾（忽略大小写）
- json_equals   产出里能解析出 JSON，且字段路径的值等于期望值；value 写成「路径=期望值」
                例：verdict=PASS、data.score=8、items.0.status=ok
- json_exists   产出里能解析出 JSON，且字段路径存在；value 写成「路径」
                例：feedback、data.verdict

JSON 提取：优先取 ```json 代码块；没有则取整段；再退化为第一个 { 到最后一个 } 的子串。
"""

from __future__ import annotations

import json
import re

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)


def extract_json(text: str):
    """从模型产出文本里尽量解析出一个 JSON 对象/数组；解析不了返回 None。"""
    text = text or ""
    candidates: list[str] = []

    match = _FENCE_RE.search(text)
    if match:
        candidates.append(match.group(1))

    candidates.append(text)

    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])

    for candidate in candidates:
        try:
            data = json.loads(candidate.strip())
        except Exception:
            continue
        if isinstance(data, (dict, list)):
            return data
    return None


def json_path_get(data, path: str) -> tuple[bool, object]:
    """按点路径取值（支持数组下标，如 items.0.status）。返回 (是否存在, 值)。"""
    current = data
    for part in (path or "").split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return False, None
    return True, current


def _as_text(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    return str(value)


def match_condition(edge, text: str) -> bool:
    """判断条件连线是否命中 source 的产出文本。edge 需有 when / value 属性。"""
    when = edge.when
    if when == "always":
        return True

    text = text or ""
    value = edge.value or ""
    lowered = text.lower()
    target = value.lower()

    if when == "contains":
        return target in lowered
    if when == "not_contains":
        return target not in lowered
    if when == "regex":
        try:
            return re.search(value, text, re.IGNORECASE) is not None
        except re.error:
            return False

    stripped = text.strip()
    if when == "equals":
        return stripped.lower() == target
    if when == "starts_with":
        return stripped.lower().startswith(target)
    if when == "ends_with":
        return stripped.lower().endswith(target)

    if when in ("json_equals", "json_exists"):
        data = extract_json(text)
        if data is None:
            return False
        if when == "json_exists":
            found, _ = json_path_get(data, value.strip())
            return found
        path, sep, expected = value.partition("=")
        if not sep:
            return False
        found, actual = json_path_get(data, path.strip())
        if not found:
            return False
        return _as_text(actual).strip().lower() == expected.strip().lower()

    return False
