# Modular monolith in a monorepo

Despite the component diagram in spec §1.1, we start as one Python backend (FastAPI API plus Temporal workers from the same codebase) and a React `web/` frontend in a single repo. Modules follow the spec's components (case service, orchestration, connectors, entity resolution, evidence vault, egress) with explicit boundaries, so any of them can be split into its own service later without redesign. Connectors stay plugins behind the SDK interface (TR-ING-01) either way.

## Consequences

- Cross-module calls go through each module's public interface, never its internals or tables, or a later split becomes a rewrite.
- Headless browser capture (TR-OPS-01) still runs in separate ephemeral containers: isolation is a security requirement, not a deployment preference.
