"""Unit tests for backend.core.registry — plugin discovery and lookup."""
from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest

from backend.core.registry import Registry


# ── A throwaway base class + real concrete plugin used for direct API tests ──

class _Base:
    name: str = ""

    def hello(self) -> str:
        raise NotImplementedError


class _Alpha(_Base):
    name = "alpha"

    def hello(self) -> str:
        return "alpha says hi"


class _Beta(_Base):
    name = "beta"

    def hello(self) -> str:
        return "beta says hi"


class TestRegistryManualRegistration:
    def test_register_and_get_returns_class(self) -> None:
        reg: Registry[_Base] = Registry(_Base, package="nonexistent")
        reg.register(_Alpha)
        assert reg.get("alpha") is _Alpha

    def test_get_unknown_raises_keyerror(self) -> None:
        reg: Registry[_Base] = Registry(_Base, package="nonexistent")
        with pytest.raises(KeyError, match="no plugin named 'ghost'"):
            reg.get("ghost")

    def test_duplicate_name_raises(self) -> None:
        class _AlphaDup(_Base):
            name = "alpha"

            def hello(self) -> str:
                return "dup"

        reg: Registry[_Base] = Registry(_Base, package="nonexistent")
        reg.register(_Alpha)
        with pytest.raises(ValueError, match="duplicate plugin name 'alpha'"):
            reg.register(_AlphaDup)

    def test_register_same_class_twice_is_idempotent(self) -> None:
        reg: Registry[_Base] = Registry(_Base, package="nonexistent")
        reg.register(_Alpha)
        reg.register(_Alpha)                  # same identity, allowed
        assert len(reg) == 1

    def test_register_non_subclass_raises(self) -> None:
        class _Outsider:
            name = "outsider"

        reg: Registry[_Base] = Registry(_Base, package="nonexistent")
        with pytest.raises(TypeError, match="not a subclass"):
            reg.register(_Outsider)            # type: ignore[arg-type]

    def test_register_class_without_name_raises(self) -> None:
        class _Nameless(_Base):
            pass

        reg: Registry[_Base] = Registry(_Base, package="nonexistent")
        with pytest.raises(TypeError, match="no `name` attribute"):
            reg.register(_Nameless)

    def test_names_returns_sorted(self) -> None:
        reg: Registry[_Base] = Registry(_Base, package="nonexistent")
        reg.register(_Beta)
        reg.register(_Alpha)
        assert reg.names() == ["alpha", "beta"]

    def test_contains_and_len(self) -> None:
        reg: Registry[_Base] = Registry(_Base, package="nonexistent")
        reg.register(_Alpha)
        assert "alpha" in reg
        assert "ghost" not in reg
        assert len(reg) == 1


class TestRegistryDiscovery:
    """Build a temporary package on disk and let Registry.discover() find it."""

    def test_discover_finds_concrete_subclasses(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        pkg = tmp_path / "fake_plugins"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("")
        (pkg / "one.py").write_text(textwrap.dedent("""
            from backend.tests.unit.test_registry import _Base

            class PluginOne(_Base):
                name = "one"
                def hello(self) -> str:
                    return "one"
        """))
        (pkg / "two.py").write_text(textwrap.dedent("""
            from backend.tests.unit.test_registry import _Base

            class PluginTwo(_Base):
                name = "two"
                def hello(self) -> str:
                    return "two"
        """))

        monkeypatch.syspath_prepend(str(tmp_path))
        # Drop any cached imports so discover() re-executes the modules.
        for mod in list(sys.modules):
            if mod.startswith("fake_plugins"):
                del sys.modules[mod]

        reg: Registry[_Base] = Registry(_Base, package="fake_plugins")
        found = reg.discover()

        assert set(found.keys()) == {"one", "two"}
        assert reg.get("one")().hello() == "one"
        assert reg.get("two")().hello() == "two"

    def test_discover_skips_abstract_classes(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        pkg = tmp_path / "fake_plugins_abs"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("")
        (pkg / "abstract_only.py").write_text(textwrap.dedent("""
            from abc import ABC, abstractmethod
            from backend.tests.unit.test_registry import _Base

            class StillAbstract(_Base, ABC):
                name = "still_abstract"

                @abstractmethod
                def required(self) -> None: ...
        """))

        monkeypatch.syspath_prepend(str(tmp_path))
        for mod in list(sys.modules):
            if mod.startswith("fake_plugins_abs"):
                del sys.modules[mod]

        reg: Registry[_Base] = Registry(_Base, package="fake_plugins_abs")
        reg.discover()
        assert "still_abstract" not in reg

    def test_discover_raises_for_non_package(self) -> None:
        # `sys` is a module, not a package — has no __path__.
        reg: Registry[_Base] = Registry(_Base, package="sys")
        with pytest.raises(TypeError, match="not a package"):
            reg.discover()


class TestRegistryWithRealInterfaces:
    """Smoke test: the registry can target real AutoDiag interfaces."""

    def test_agent_registry_constructs(self) -> None:
        from backend.core.interfaces.agent_interface import AgentInterface

        reg: Registry[AgentInterface] = Registry(AgentInterface, "backend.agents")
        assert len(reg) == 0                  # nothing registered yet — no agents written

    def test_tool_registry_constructs(self) -> None:
        from backend.core.interfaces.tool_interface import ToolInterface

        reg: Registry[ToolInterface] = Registry(ToolInterface, "backend.mcp_servers")
        assert len(reg) == 0
