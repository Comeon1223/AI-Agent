"""组件注册中心（开闭原则的落地点）。

每个环节（加载器/切分器/向量模型/向量库/生成器）都有一张「名字 -> 类」的表。
新增一种实现只需在自己的模块里加一行装饰器，本文件与 pipeline 都不用改。
"""

from __future__ import annotations

from typing import Any, Callable, TypeVar

T = TypeVar("T")


class ComponentRegistry:
    """按环节分类的组件工厂。"""

    def __init__(self) -> None:
        self._loaders: dict[str, type] = {}
        self._splitters: dict[str, type] = {}
        self._embeddings: dict[str, type] = {}
        self._stores: dict[str, type] = {}
        self._generators: dict[str, type] = {}

    # ---------- 注册（装饰器写法） ----------
    def loader(self, name: str) -> Callable[[T], T]:
        return self._register(self._loaders, name)

    def splitter(self, name: str) -> Callable[[T], T]:
        return self._register(self._splitters, name)

    def embedding(self, name: str) -> Callable[[T], T]:
        return self._register(self._embeddings, name)

    def store(self, name: str) -> Callable[[T], T]:
        return self._register(self._stores, name)

    def generator(self, name: str) -> Callable[[T], T]:
        return self._register(self._generators, name)

    @staticmethod
    def _register(bucket: dict[str, type], name: str) -> Callable[[T], T]:
        def decorator(cls: T) -> T:
            if name in bucket:
                raise ValueError(f"组件名重复注册: {name}")
            bucket[name] = cls  # type: ignore[assignment]
            return cls

        return decorator

    # ---------- 创建 ----------
    def create_loader(self, name: str, **kwargs: Any) -> Any:
        return self._create(self._loaders, "加载器", name, **kwargs)

    def create_splitter(self, name: str, **kwargs: Any) -> Any:
        return self._create(self._splitters, "切分器", name, **kwargs)

    def create_embedding(self, name: str, **kwargs: Any) -> Any:
        return self._create(self._embeddings, "向量模型", name, **kwargs)

    def create_store(self, name: str, **kwargs: Any) -> Any:
        return self._create(self._stores, "向量库", name, **kwargs)

    def create_generator(self, name: str, **kwargs: Any) -> Any:
        return self._create(self._generators, "生成器", name, **kwargs)

    def create_all_loaders(self, exclude: set[str] | None = None) -> list[Any]:
        """实例化所有已注册的加载器。

        供组合加载器使用：新增一种文件格式时，只要注册进来，
        组合加载器就会自动带上它，不需要改任何现有代码。
        """
        skip = exclude or set()
        return [cls() for name, cls in self._loaders.items() if name not in skip]

    @staticmethod
    def _create(bucket: dict[str, type], kind: str, name: str, **kwargs: Any) -> Any:
        if name not in bucket:
            available = ", ".join(sorted(bucket)) or "（空）"
            raise KeyError(f"未注册的{kind}: {name}，可用: {available}")
        return bucket[name](**kwargs)

    # ---------- 自省，便于排查 ----------
    def describe(self) -> dict[str, list[str]]:
        return {
            "loaders": sorted(self._loaders),
            "splitters": sorted(self._splitters),
            "embeddings": sorted(self._embeddings),
            "stores": sorted(self._stores),
            "generators": sorted(self._generators),
        }


registry = ComponentRegistry()
