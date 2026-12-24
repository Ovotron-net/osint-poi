"""Egress: the single outbound HTTP client for all connector traffic (ADR-0004).

Owns routing through the fail-closed proxy gateway, rate limiting and circuit
breaking hooks (TR-OPS-02, TR-ING-03).
"""

__all__: list[str] = []
