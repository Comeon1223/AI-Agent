"""加载器子包。导入实现以触发注册。

注意顺序：auto 必须在 text / pdf 之后导入，
否则它初始化时拿不到已注册的加载器。
"""

from .base import BaseLoader
from .text_loader import TextFileLoader
from .pdf_loader import PdfFileLoader
from .auto_loader import AutoLoader

__all__ = ["BaseLoader", "TextFileLoader", "PdfFileLoader", "AutoLoader"]
