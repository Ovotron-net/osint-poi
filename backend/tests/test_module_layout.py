"""Module boundaries (ADR-0003): one package per spec component.

import-linter's private_modules contract stops other components from importing
a component's `_private` modules. This test closes the remaining gap: every
submodule of a component must be private, so its package `__init__` is the
only public interface.
"""

import importlib
import pkgutil
from collections.abc import Iterable
from pathlib import Path

import pytest

COMPONENTS = [
    "identity",
    "audit",
    "cases",
    "seeds",
    "orchestration",
    "connectors",
    "graph",
    "entity_resolution",
    "evidence",
    "egress",
]


def public_submodules(package_path: Iterable[str]) -> list[str]:
    """Importable names directly in a package that do not start with "_"."""
    names = {info.name for info in pkgutil.iter_modules(package_path)}
    # A directory without __init__.py is importable too (a namespace package),
    # but iter_modules leaves it out.
    for root in package_path:
        names |= {
            child.name
            for child in Path(root).iterdir()
            if child.is_dir() and child.name.isidentifier() and any(child.rglob("*.py"))
        }
    return sorted(name for name in names if not name.startswith("_"))


@pytest.mark.parametrize("component", COMPONENTS)
def test_component_exposes_an_explicit_public_interface(component: str) -> None:
    package = importlib.import_module(f"osint_poi.{component}")

    assert package.__doc__, f"osint_poi.{component} needs a docstring saying what it owns"
    assert isinstance(getattr(package, "__all__", None), list), (
        f"osint_poi.{component} must declare its public interface in __all__"
    )


@pytest.mark.parametrize("component", COMPONENTS)
def test_component_internals_are_private(component: str) -> None:
    package = importlib.import_module(f"osint_poi.{component}")

    found = public_submodules(package.__path__)

    assert found == [], (
        f"osint_poi.{component} has public submodules {found}; "
        "prefix them with '_' and export what other components need from __init__"
    )


def test_the_check_sees_modules_packages_and_namespace_packages(tmp_path: Path) -> None:
    for file in [
        "__init__.py",
        "_private.py",
        "module.py",
        "package/__init__.py",
        "namespace/public.py",
        "_internal/public.py",
        "templates/page.html",
    ]:
        path = tmp_path / file
        path.parent.mkdir(exist_ok=True)
        path.touch()

    assert public_submodules([str(tmp_path)]) == ["module", "namespace", "package"]
