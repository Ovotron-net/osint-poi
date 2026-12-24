"""Canonical entity graph, stored in Postgres via Apache AGE (ADR-0002).

Owns the property-graph schema, the normalized observation event contract and
provenance on every attribute (TR-DAT-01, TR-DAT-02).
"""

from osint_poi.graph._age import GRAPH_NAME, prepare_age_session

__all__ = ["GRAPH_NAME", "prepare_age_session"]
