"""Abstract base class for tools exposed to AutoDiag agents.

Tools are the only way agents are allowed to touch the outside world —
the OBD-II scanner, the knowledge graph, the manual RAG index, and so on.
A tool is a thin, validated wrapper around one external capability.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class ToolInterface(ABC):
    """Contract every AutoDiag tool must honor.

    Attributes:
        name: Stable identifier the agent uses to call the tool.
        description: One-paragraph natural-language description; surfaced to
            the LLM as part of the tool catalog. Be specific about inputs,
            outputs, side effects, and any safety constraints.
    """

    name: str
    description: str

    def __init__(self) -> None:
        if not getattr(self, "name", None):
            raise TypeError(
                f"{type(self).__name__} must set a class-level `name` attribute"
            )
        if not getattr(self, "description", None):
            raise TypeError(
                f"{type(self).__name__} must set a class-level `description` attribute"
            )

    @abstractmethod
    async def run(self, params: dict[str, Any]) -> dict[str, Any]:
        """Execute the tool with validated parameters.

        Implementations MUST:
            * Validate ``params`` against an explicit schema before any I/O.
            * Return a dict (never raw strings, never ``None``).
            * Wrap external errors in a ``{"ok": False, "error": ...}`` shape
              so agents can reason about failures without try/except.

        Args:
            params: Tool-specific parameters. Schema is defined per tool.

        Returns:
            A dict with at minimum an ``"ok": bool`` key.
        """
        raise NotImplementedError
