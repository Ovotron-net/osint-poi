"""The documents in docs/ keep up with the code they describe."""

import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from osint_poi.app import create_app
from osint_poi.audit import AuditAction
from osint_poi.identity import ROLE_PERMISSIONS, Permission, Role
from osint_poi.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
# docs/agents/ is configuration for coding agents, with placeholder paths.
PAGES = [ROOT / "README.md", *DOCS.glob("*.md"), *DOCS.glob("adr/*.md")]

_FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
_LINK = re.compile(r"\]\(([^)\s]+)\)")
_HEADING = re.compile(r"^#+ (.+)$", re.MULTILINE)


def _prose(page: Path) -> str:
    return _FENCE.sub("", page.read_text(encoding="utf-8"))


def _anchors(page: Path) -> set[str]:
    """Heading anchors as GitHub generates them."""
    return {
        re.sub(r"[^\w\- ]", "", heading.lower()).strip().replace(" ", "-")
        for heading in _HEADING.findall(_prose(page))
    }


@pytest.mark.parametrize("page", PAGES, ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_resolve(page: Path) -> None:
    broken = []
    for link in _LINK.findall(_prose(page)):
        if link.startswith(("http://", "https://")):
            continue
        path, _, anchor = link.partition("#")
        target = (page.parent / path).resolve() if path else page
        if not target.exists() or (anchor and anchor not in _anchors(target)):
            broken.append(link)

    assert broken == []


def test_api_reference_covers_exactly_the_routes() -> None:
    app = create_app(checks={})
    routes = {
        f"{method} {route.path}"
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in route.methods or ()
    }

    text = (DOCS / "api.md").read_text(encoding="utf-8")

    assert set(re.findall(r"^## `([A-Z]+ /\S*)`$", text, re.MULTILINE)) == routes
    for action in AuditAction:
        assert f"`{action.value}`" in text


def test_operations_guide_covers_exactly_the_settings() -> None:
    text = (DOCS / "operations.md").read_text(encoding="utf-8")

    documented = set(re.findall(r"^\| `(OSINT_\w+)`", text, re.MULTILINE))

    assert documented == {f"OSINT_{name.upper()}" for name in Settings.model_fields}


def test_security_guide_shows_the_permission_matrix() -> None:
    text = (DOCS / "security.md").read_text(encoding="utf-8")
    columns = [Role.ANALYST, Role.REVIEWER_LEAD, Role.AUDITOR_DPO, Role.ADMIN]

    documented = {}
    for line in text.splitlines():
        if match := re.match(r"\| `([\w:-]+)` +\|", line):
            cells = [cell.strip() for cell in line.split("|")[2 : 2 + len(columns)]]
            documented[match[1]] = {
                role for role, cell in zip(columns, cells, strict=True) if cell == "yes"
            }

    assert documented == {
        permission.value: {role for role in columns if permission in ROLE_PERMISSIONS[role]}
        for permission in Permission
    }
