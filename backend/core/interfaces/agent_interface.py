"""Abstract base class for every LangGraph agent in AutoDiag.

Every concrete agent must subclass :class:`AgentInterface`, implement
``execute``, declare its ``name``, and append at least one row to
``state['audit_log']`` per invocation.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from backend.core.state import DiagnosticState


class AgentInterface(ABC):
    """Contract every AutoDiag agent must honor.

    Attributes:
        name: Stable identifier used by the supervisor for routing.
        llm: The language-model client (LiteLLM or Ollama). May be ``None``
            for purely deterministic agents like the sensor agent.
        tools: Mapping from tool name to a :class:`ToolInterface` instance.
            Empty dict if the agent does not call tools.
    """

    name: str
    llm: Any | None
    tools: dict[str, Any]

    def __init__(
        self,
        llm: Any | None = None,
        tools: dict[str, Any] | None = None,
    ) -> None:
        self.llm = llm
        self.tools = tools or {}
        if not getattr(self, "name", None):
            raise TypeError(
                f"{type(self).__name__} must set a class-level `name` attribute"
            )

    @abstractmethod
    async def execute(self, state: DiagnosticState) -> DiagnosticState:
        """Run one agent step and return the updated state.

        Implementations MUST:
            * Append at least one ``AuditEntry`` to ``state['audit_log']``.
            * Set ``state['next_agent']`` (typically back to ``'supervisor'``).
            * Never return ``None``, never mutate global state, never raise
              for expected error conditions — record them in the audit log
              and continue.

        Args:
            state: The current diagnostic state.

        Returns:
            The mutated state, ready for the next graph hop.
        """
        raise NotImplementedError
