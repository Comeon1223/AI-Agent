"""生成器子包。导入实现以触发注册。"""

from .base import BaseGenerator
from .openai_compatible import OpenAICompatibleGenerator

__all__ = ["BaseGenerator", "OpenAICompatibleGenerator"]
