"""Plugin registry with importlib-driven discovery.

Modules under a configured package are imported, scanned for subclasses of a
target base class, and registered by ``name``. Used to wire concrete agents,
tools, memory backends, and vehicle adapters into the engine without
hand-maintained import lists.
"""
from __future__ import annotations

import importlib
import inspect
import logging
import pkgutil
from typing import Generic, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


class Registry(Generic[T]):
    """Dynamic plugin registry keyed by ``cls.name``.

    Args:
        base_class: The ABC every plugin must subclass.
        package: Dotted package path to scan, e.g. ``"backend.agents"``.

    Example:
        >>> from backend.core.interfaces.agent_interface import AgentInterface
        >>> reg = Registry(AgentInterface, "backend.agents")
        >>> reg.discover()
        >>> agent = reg.get("diagnostic")
    """

    def __init__(self, base_class: type[T], package: str) -> None:
        self.base_class = base_class
        self.package = package
        self._items: dict[str, type[T]] = {}

    def discover(self) -> dict[str, type[T]]:
        """Walk ``self.package`` and register every concrete subclass.

        Returns:
            Mapping of plugin name to plugin class. Same as ``self._items``.

        Raises:
            ModuleNotFoundError: If ``self.package`` cannot be imported.
        """
        pkg = importlib.import_module(self.package)
        if not hasattr(pkg, "__path__"):
            raise TypeError(f"{self.package!r} is not a package")

        for mod_info in pkgutil.walk_packages(pkg.__path__, prefix=f"{self.package}."):
            if mod_info.ispkg:
                continue
            try:
                module = importlib.import_module(mod_info.name)
            except Exception as exc:
                logger.warning("registry: failed to import %s: %s", mod_info.name, exc)
                continue

            for _, obj in inspect.getmembers(module, inspect.isclass):
                if obj is self.base_class:
                    continue
                if not issubclass(obj, self.base_class):
                    continue
                if inspect.isabstract(obj):
                    continue
                if obj.__module__ != mod_info.name:
                    continue                              # imported, not defined here
                name = getattr(obj, "name", None)
                if not name:
                    logger.debug("registry: skipping %s — no `name`", obj)
                    continue
                if name in self._items and self._items[name] is not obj:
                    raise ValueError(
                        f"duplicate plugin name {name!r}: "
                        f"{self._items[name].__module__} vs {obj.__module__}"
                    )
                self._items[name] = obj
                logger.info("registry: registered %s → %s", name, obj.__module__)

        return self._items

    def register(self, cls: type[T]) -> type[T]:
        """Manually register a plugin. Useful in tests and for decorators."""
        if not issubclass(cls, self.base_class):
            raise TypeError(f"{cls!r} is not a subclass of {self.base_class!r}")
        if inspect.isabstract(cls):
            raise TypeError(f"{cls!r} is abstract and cannot be registered")
        name = getattr(cls, "name", None)
        if not name:
            raise TypeError(f"{cls!r} has no `name` attribute")
        if name in self._items and self._items[name] is not cls:
            raise ValueError(f"duplicate plugin name {name!r}")
        self._items[name] = cls
        return cls

    def get(self, name: str) -> type[T]:
        """Return the plugin class registered under ``name``.

        Raises:
            KeyError: If ``name`` is not registered.
        """
        try:
            return self._items[name]
        except KeyError as exc:
            raise KeyError(
                f"no plugin named {name!r} in {self.package!r} "
                f"(known: {sorted(self._items)})"
            ) from exc

    def names(self) -> list[str]:
        """Return all registered plugin names, sorted."""
        return sorted(self._items)

    def __contains__(self, name: str) -> bool:
        return name in self._items

    def __len__(self) -> int:
        return len(self._items)
