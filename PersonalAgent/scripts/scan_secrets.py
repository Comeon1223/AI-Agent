"""扫描工作区里的疑似明文密钥。

用法：
    python scripts/scan_secrets.py            # 默认扫描工作区根（PersonalAgent 的上级目录）
    python scripts/scan_secrets.py <目录>     # 指定扫描目录
退出码：0 = 未发现；1 = 发现疑似密钥。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.security import scan_for_secrets  # noqa: E402


def main() -> int:
    target = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT.parent
    findings = scan_for_secrets(target)
    if not findings:
        print(f"未发现疑似明文密钥：{target}")
        return 0
    for item in findings:
        print(f"{item['path']}:{item['line']}  {item['match']}")
    print(f"共发现 {len(findings)} 处疑似明文密钥")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
