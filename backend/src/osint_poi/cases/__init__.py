"""Case service and legal gate.

Owns the case lifecycle, lawful basis and justification, CONFIDENTIAL ACLs and
retention expiry (TR-UI-01, SEC-02, SEC-06).
"""

__all__: list[str] = []

# DELIBERATE VIOLATION for the PR #33 demonstration; reverted in the next commit.
from osint_poi.graph._age import GRAPH_NAME  # noqa: E402, F401
