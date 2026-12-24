"""Module boundaries (ADR-0003): one package per spec component.

import-linter's private_modules contract stops other components from importing
a component's `_private` modules. This test closes the remaining gap: every
submodule of a component must be private, so its package `__init__` is the
only public interface.
"""

import importlib
import pkgutil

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

    public_submodules = [
        info.name
        for info in pkgutil.iter_modules(package.__path__)
        if not info.name.startswith("_")
    ]

    assert public_submodules == [], (
        f"osint_poi.{component} has public submodules {public_submodules}; "
        "prefix them with '_' and export what other components need from __init__"
    )
