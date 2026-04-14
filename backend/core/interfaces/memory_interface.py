"""Abstract base class for memory backends.

A memory backend stores key/value items with optional metadata and supports
semantic search. Concrete implementations include Qdrant (vector search),
Postgres / Apache AGE (graph + relational), and an in-memory backend used
for tests.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class MemoryInterface(ABC):
    """Contract every AutoDiag memory backend must honor."""

    @abstractmethod
    async def store(
        self,
        key: str,
        value: Any,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Persist a value under ``key``.

        Args:
            key: Stable identifier. Implementations MAY hash long keys.
            value: The payload. Backends are free to require JSON-serializable
                values; rich types should be stringified by the caller.
            metadata: Optional tags used by ``search`` to filter results.
        """
        raise NotImplementedError

    @abstractmethod
    async def retrieve(self, key: str) -> Any | None:
        """Fetch the value for ``key`` or ``None`` if it does not exist.

        Args:
            key: The identifier passed to ``store``.

        Returns:
            The stored value, or ``None`` if the key is absent.
        """
        raise NotImplementedError

    @abstractmethod
    async def search(
        self,
        query: str,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Semantic search returning the top-k most relevant items.

        Args:
            query: Natural-language query string.
            top_k: Maximum number of results to return.

        Returns:
            List of result dicts. Each dict MUST contain at minimum:
                ``key``, ``value``, ``score`` (float in [0, 1]),
                and ``metadata``.
        """
        raise NotImplementedError
