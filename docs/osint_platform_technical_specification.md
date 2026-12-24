# Technical Requirements & System Specification: Person-of-Interest (POI) OSINT Platform

**Document Version:** 3.0 (Engineering Specification)  
**Date:** December 24, 2026  
**Target Audience:** Software Architecture, Backend/Data Engineering, Frontend, DevSecOps, and Compliance Engineering  
**System Objective:** Build an automated and analyst-assisted Person-of-Interest (POI) OSINT aggregation, entity-resolution, evidence-preservation, and dossier-generation platform.

---

## 1. System Overview & Architectural Goals

The platform enables authorized analysts to input seed selectors for an individual (name, email, phone, username, corporate affiliation, image) and orchestrates asynchronous collection across open-source APIs, public registries, and headless web collectors. Returned artifacts are normalized into a canonical graph data model, scored for entity resolution (separating target subjects from namesakes), cryptographically hashed for forensic integrity, and surfaced in an interactive link-analysis UI.

### 1.1 High-Level Architecture Components

1. **API Gateway & Case Service:** Manages RBAC, legal-basis gating, case lifecycle, and REST/GraphQL endpoints for the UI.
2. **Orchestration & Enrichment Engine:** Event-driven task scheduler (DAG-based pivoting) managing rate limits, retries, and asynchronous connector execution.
3. **Connector & Scraper Microservices:** Modular workers querying third-party REST APIs, public record datasets, and isolated headless browsers.
4. **Egress & Attribution Proxy Layer:** Configurable residential/datacenter proxy rotation, Tor/isolated routing, and fingerprint management to prevent target tip-off and corporate IP leakage.
5. **Entity Resolution & Graph Pipeline:** Normalizes raw payloads into canonical schemas, computes probabilistic similarity scores, and writes nodes/edges to a Graph Database.
6. **Forensic Vault (Immutable Storage):** Write-Once-Read-Many (WORM) object storage storing raw DOM/HTML, WARC archives, screenshots, and SHA-256 manifests.
7. **Analyst Workspace UI:** Web application featuring interactive graph visualization, timeline views, confidence-graded profile cards, PII redaction tools, and PDF/JSON dossier export.

---

## 2. Seed Selectors & Input Specification

The ingestion API and UI must validate, normalize, and canonicalize the following input seed types prior to dispatching collection jobs:

| Selector Type | Validation & Normalization Rule | Pivot Capabilities Triggered |
| :--- | :--- | :--- |
| **Full Name & Aliases** | UTF-8 normalization, transliteration handling (e.g., Cyrillic/Arabic to Latin), honorific stripping, first/middle/last tokenization. | Corporate registries, court dockets, sanctions/PEP, adverse media, social search. |
| **Email Address** | RFC 5322 validation, lowercase normalization, Gmail dot/plus-alias canonicalization, domain extraction (check MX/custom vs. freemail). | Breach exposure APIs, Gravatar/avatar lookups, account registration checks, WHOIS reverse lookup, Git commit logs. |
| **Phone Number** | E.164 formatting (e.g., `+27821234567`), carrier/HLR/CNAM lookup, country/region derivation. | Messaging/social registration checks (where API/ToS compliant), reverse directory, breach metadata. |
| **Username / Handle** | Trim `@` prefixes, case-folding, Levenshtein/permutation generation (e.g., `jdoe`, `john_doe`, `johndoe88`). | Cross-platform username enumeration across $300+$ social, developer, gaming, and forum platforms. |
| **Location / Address** | Structured geocoding (ISO-3166 country, postal code, lat/long bounding box) for disambiguation filtering. | Property deeds, voter/corporate address cross-referencing, geo-fenced media filtering. |
| **Organization / Tax / ID** | Company name normalization (strip `Pty Ltd`, `LLC`, `Inc.`), company registration numbers. | Directorship/UBO registries, SEC/CIPC/Companies House filings, professional network employment matching. |
| **Profile Image** | MIME validation (`image/jpeg`, `image/png`, `image/webp`), SHA-256/perceptual hashing (`pHash` / `dHash`), EXIF stripping/extraction. | Reverse image search APIs, cross-platform avatar matching via perceptual hash similarity. |

---

## 3. Core Technical & Functional Modules

### 3.1 Connector Framework & Data Ingestion Engine

* **TR-ING-01 (Plugin SDK):** All data sources must implement a standardized Connector Interface (`validate_input()`, `execute_query()`, `normalize_output()`, `health_check()`). Adding a new OSINT source must not require changes to core orchestration logic.
* **TR-ING-02 (Asynchronous DAG Orchestration):** Collection jobs must execute asynchronously via a distributed message broker / workflow engine (e.g., Temporal, Celery, or Kafka). Multi-hop pivoting must support configurable depth limits (e.g., `Hop 1: Email -> Discovered Username` $\rightarrow$ `Hop 2: Username -> GitHub Profile -> Full Name/Employer`; max default depth = $2$ hops, requiring manual analyst approval for Hop $3+$).
* **TR-ING-03 (Rate Limiting & Circuit Breakers):** Per-connector token-bucket rate limiters, exponential backoff with jitter, and circuit breakers (auto-disable connector after $N$ consecutive `429`/`5xx` or CAPTCHA blocks, alerting DevOps).
* **TR-ING-04 (Source Categories to Support via Modular Adapters):**
  * *Corporate & Public Records:* OpenCorporates, national company registries (e.g., CIPC, Companies House, SEC EDGAR), OpenSanctions, court/gazette APIs.
  * *Domain & Technical Footprints:* RDAP/historical WHOIS, Certificate Transparency logs, GitHub/GitLab public commit author APIs, PGP keyservers.
  * *Digital Footprint & Breach Metadata:* HaveIBeenPwned / commercial breach-metadata APIs (ingesting breach source, date, and exposed data classes—**explicitly dropping plaintext passwords at ingestion**).
  * *Social, Web & Archives:* Commercial SERP APIs (Google/Bing dork automation), Wayback Machine CDX API, RSS/News APIs for adverse media.
* **TR-ING-05 (Deduplication Cache):** Configurable TTL query caching (Redis) scoped by case/tenant to prevent redundant paid API calls within a defined window (e.g., $24\text{ hours}$) unless `force_refresh=true` is passed.

### 3.2 Headless Browser & OPSEC / Non-Attribution Layer

* **TR-OPS-01 (Isolated Headless Capture):** Web page rendering and public profile capture must run inside ephemeral, sandboxed headless browser containers (e.g., Playwright/Chromium in rootless Docker/Firecracker microVMs) destroyed immediately after job completion.
* **TR-OPS-02 (Zero-Attribution Egress Routing):** All outbound OSINT traffic must route exclusively through a dedicated Egress Proxy Gateway supporting geo-targeted proxy pools and strict firewall rules blocking any fallback to corporate/host public IP ranges (fail-closed kill switch).
* **TR-OPS-03 (Zero-Tip-Off Enforcement):** Connectors targeting professional or social platforms must operate in unauthenticated/passive modes or via licensed APIs that strictly prevent read-receipts, "Who Viewed Your Profile" telemetry, accidental webhook previews, or DNS/HTTP canary callbacks (block outbound rendering of untrusted external tracking pixels inside emails/documents).
* **TR-OPS-04 (Inbound File Sanitization / CDR):** Any document downloaded during collection (PDFs, DOCX, images from corporate filings or web archives) must pass through an isolated malware scanner (ClamAV/YARA) and Content Disarm & Reconstruction (CDR) / server-side rasterization pipeline before analyst viewing.

### 3.3 Data Normalization & Canonical Graph Schema

* **TR-DAT-01 (Canonical Entity-Relationship Model):** Raw JSON/HTML responses must map into a strict property-graph schema (e.g., Neo4j, ArangoDB, or PostgreSQL + Apache AGE):
  * **Core Nodes:** `Person`, `Handle`, `Email`, `Phone`, `SocialAccount`, `Company`, `Location`, `Document`, `Domain`, `Image`, `SanctionRecord`, `BreachEvent`.
  * **Core Edges:** `USES_EMAIL`, `OWNS_HANDLE`, `REGISTERED_TO`, `DIRECTOR_OF`, `EMPLOYED_BY`, `LOCATED_AT`, `EXPOSED_IN`, `MENTIONED_IN`, `SHARES_AVATAR_WITH`, `POSSIBLE_MATCH`.
* **TR-DAT-02 (Provenance Metadata on Every Attribute):** Every node property and edge must retain lineage metadata: `source_connector`, `source_url`, `collected_at_utc`, `evidence_artifact_id`, and `confidence_score`.

### 3.4 Entity Resolution & Disambiguation Engine

To prevent false-positive attribution against namesakes, the platform must separate *Candidate Entities* from the *Confirmed Subject Cluster* using deterministic and probabilistic scoring.

* **TR-ER-01 (Pairwise & Cluster Scoring):** Compute an attribution confidence score $S \in [0.0, 1.0]$ for every discovered record against the target POI profile using weighted feature matching:
  $$S = \text{clamp}\left(\sum_{i=1}^{n} w_i \cdot f_i(a_i, b_i) - \sum_{j=1}^{m} p_j \cdot c_j(a_j, b_j),\ 0.0,\ 1.0\right)$$
  * **Hard Deterministic Anchors ($w_i \ge 0.85$):** Exact match on verified unique email, E.164 phone number, government/company registration ID, or cross-linked bi-directional social URLs.
  * **Corroborating Soft Signals ($w_i \in [0.15, 0.45]$):** Jaro-Winkler / phonetic name similarity $\ge 0.92$, perceptual image hash distance ($d_H(\text{pHash}_A, \text{pHash}_B) \le 5$), overlapping city/region, matching employer + date range, username reuse across platforms.
  * **Contradiction Penalties ($p_j \in [0.30, 0.90]$):** Conflicting Date of Birth / age bracket $> 3\text{ years}$, mutually exclusive verified geographic timelines, explicit middle-name mismatch.
* **TR-ER-02 (Confidence Bucketing & Human-in-the-Loop Gating):**
  * **High ($S \ge 0.85$):** Auto-linked to Subject Cluster as *Suggested-Verified* (analyst can unlink).
  * **Medium ($0.50 \le S < 0.85$):** Placed in *Review Queue* with explainable feature breakdown (e.g., *"Matched: Full Name + City [Pretoria]; Missing: DOB/Email corroboration"*).
  * **Low ($S < 0.50$):** Collapsed under *Filtered/Namesake Noise* (inspectable but excluded from reports by default).
* **TR-ER-03 (Explainable Attribution):** The engine must store the exact rule/feature vector that produced score $S$—opaque "black-box LLM" merges without traceable field citations are prohibited.

### 3.5 Forensic Evidence Preservation Pipeline

* **TR-FOR-01 (Immutable Capture Bundle):** Whenever a web page, social profile, or registry record is captured, the system must generate an atomic Evidence Bundle containing:
  1. Full-viewport & full-scroll PNG screenshot.
  2. Raw HTTP response headers, rendered DOM snapshot, and/or ISO 28500 `WARC` archive file.
  3. Capture manifest JSON containing `source_url`, `resolved_ip`, `capture_timestamp_utc` (RFC 3161 trusted timestamping optional/configurable), `user_agent`, and SHA-256 hashes of all bundle files.
* **TR-FOR-02 (WORM Object Storage):** Evidence bundles must be written to S3-compatible object storage with Object Lock (Compliance/Governance mode) tied to the case retention policy, guaranteeing tamper-evident chain of custody.

### 3.6 Analyst Workspace UI & Reporting Engine

* **TR-UI-01 (Case Intake & Legal Gate Modal):** Analysts cannot execute a search without creating or selecting a `Case ID`, selecting a `Lawful Basis Enum` (`CANDIDATE_CONSENT`, `FRAUD_INVESTIGATION`, `KYC_EDD`, `THREAT_ASSESSMENT`), and attaching a justification string or consent artifact reference.
* **TR-UI-02 (Interactive Link-Analysis Canvas):** WebGL/Canvas-based graph explorer allowing analysts to expand nodes, trigger targeted 1-hop pivots on a specific selector, merge/split entities, toggle confidence filters, and inspect underlying forensic screenshots side-by-side.
* **TR-UI-03 (Unified Chronological Timeline):** Auto-generate a normalized life/activity timeline from extracted timestamps (company appointments, domain registrations, breach dates, social account creation dates, court filings).
* **TR-UI-04 (PII Redaction Studio):** Built-in canvas/text redaction tool enabling analysts to mask bystander faces/names in captured screenshots and redact non-relevant third-party PII (minors, uninvolved relatives, partial ID numbers) prior to dossier generation, saving redacted derivatives while keeping raw evidence locked in the vault.
* **TR-UI-05 (Structured Export & Dossier Compiler):**
  * **Human-Readable Export:** Templated PDF and DOCX dossier builder including Executive Summary, Confirmed Identifiers, Corporate/Legal Affiliations, Adverse Media, Digital Footprint, Confidence Matrix, and Evidence Hash Appendix.
  * **Machine-Readable Export:** STIX 2.1 JSON (Identity, Threat-Actor, Indicator objects), GraphML, and CSV.

---

## 4. API & Data Contract Specifications (Illustrative)

### 4.1 Initiate Investigation & Seed Dispatch (`POST /api/v1/cases/{case_id}/runs`)

```json
{
  "legal_basis": "KYC_EDD",
  "authorization_ref": "TICKET-2026-8841",
  "max_pivot_depth": 2,
  "subject_seeds": {
    "primary_name": "Jonathan M. Vance",
    "aliases": ["Jon Vance"],
    "dob_year_range": [1980, 1984],
    "emails": ["j.vance@example-corp.co.za"],
    "phones": ["+27825550199"],
    "usernames": ["jmvance_za"],
    "locations": [{"city": "Pretoria", "country_iso": "ZA"}]
  },
  "connector_profiles": ["CORPORATE_REGISTRIES", "SANCTIONS_PEP", "SOCIAL_FOOTPRINT", "ADVERSE_MEDIA"]
}
```

### 4.2 Normalized Observation Event Schema (Internal Bus)

```json
{
  "observation_id": "obs_01JFX9P2K4M8",
  "case_id": "case_99201",
  "connector_id": "opencorporates_v2",
  "collected_at_utc": "2026-12-24T15:10:04Z",
  "evidence_bundle_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "entities": [
    {
      "temp_id": "ent_1",
      "type": "Person",
      "attributes": {"full_name": "JONATHAN MICHAEL VANCE", "birth_month": "1982-06"}
    },
    {
      "temp_id": "ent_2",
      "type": "Company",
      "attributes": {"name": "APEX LOGISTICS HOLDINGS", "jurisdiction": "za", "reg_number": "2019/123456/07"}
    }
  ],
  "relationships": [
    {
      "source": "ent_1",
      "target": "ent_2",
      "type": "DIRECTOR_OF",
      "attributes": {"status": "ACTIVE", "appointed_on": "2019-04-12"}
    }
  ]
}
```

---

## 5. Security, Privacy & Compliance Engineering (POPIA / GDPR)

* **SEC-01 (Authentication & RBAC):** OIDC/SAML 2.0 SSO integration with mandatory MFA. Granular roles: `Analyst` (create/execute assigned cases), `Reviewer/Lead` (approve deep-dive hops, unlock restricted cases, approve final dossiers), `Auditor/DPO` (read-only access to audit logs and legal-basis justifications without viewing raw case intelligence unless authorized), `Admin` (connector/system config only).
* **SEC-02 (Case-Level Compartmentalization):** Support `CONFIDENTIAL` case flags (e.g., internal fraud or executive vetting) restricted via explicit Access Control Lists (ACLs) so even other analysts cannot query or view the case.
* **SEC-03 (Encryption Standards):** TLS 1.3 for all internal and external transit; AES-256-GCM encryption at rest for relational/graph databases and object storage, with customer-managed keys (KMS/Vault) support.
* **SEC-04 (Secret & Credential Vaulting):** Third-party OSINT API keys and proxy credentials must reside in a secrets manager (e.g., HashiCorp Vault / AWS Secrets Manager), injected at runtime into connector workers and strictly excluded from logs and UI payloads.
* **SEC-05 (Immutable Audit Logging):** Every search dispatch, seed value queried, node merge/override, evidence view, redaction action, and dossier download must write an append-only audit event (`actor_id`, `timestamp`, `case_id`, `action`, `ip_address`) forwarded in real time to an external SIEM.
* **SEC-06 (Automated Retention & Crypto-Shredding / Purge Engine):** Each case must carry a `retention_expires_at` timestamp computed from its `legal_basis` policy (e.g., $90\text{ days}$ post-closure for standard vetting unless `legal_hold = true`). A daily scheduled worker must hard-delete expired graph subgraphs, database records, cache entries, and expired WORM objects, generating a cryptographic Certificate of Destruction.
* **SEC-07 (Prohibited Data Guardrails):** Ingestion pipelines must run regex/NER classifiers to flag or drop prohibited payloads (e.g., drop plaintext leaked credentials; flag special-category data such as medical/biometric records or minor PII for mandatory analyst review/purge).

---

## 6. Non-Functional Requirements (Performance, Scale & Reliability)

| Category | Requirement Specification |
| :--- | :--- |
| **API & UI Latency** | Graph rendering and UI state transitions $< 300\text{ ms}$ (p95) for case graphs up to $2,500$ nodes and $5,000$ edges. |
| **Collection SLA** | Tier-1 API connectors complete and stream initial results via WebSockets/SSE within $15\text{ seconds}$; full multi-hop headless capture runs complete within $5\text{ minutes}$ per seed batch. |
| **Concurrency** | Support $\ge 50$ concurrent active collection runs and $\ge 500$ queued connector tasks without worker starvation. |
| **Fault Isolation** | A hung headless browser or failing external OSINT API must time out gracefully (default $30\text{ s}$ per task) and yield partial case results rather than failing the entire investigation run. |
| **Observability** | OpenTelemetry distributed tracing across orchestrator and connectors; Prometheus metrics tracking connector success rate, response latency, API quota consumption, and proxy burn rate. |
| **Deployment** | Containerized microservices deployable via Kubernetes (Helm charts) supporting either single-tenant private cloud VPC or air-gapped/on-premise enterprise deployments. |

---

## 7. Recommended Reference Tech Stack (Baseline Architecture)

*Note: Engineering teams may substitute equivalent components aligned with organizational standards.*

* **Frontend:** React / TypeScript, Cytoscape.js or Sigma.js (WebGL link-analysis graph), Tailwind CSS.
* **Backend & Orchestration:** Python 3.12+ (FastAPI for APIs & Pydantic v2 for strict schema validation), Temporal.io or Celery + Redis/RabbitMQ for asynchronous DAG workflows.
* **Headless Capture & CDR:** Playwright (ephemeral Chromium containers), Warcio (WARC generation), Dangerzone / PDF rasterization pipeline for document sanitization.
* **Data Stores:**
  * *Relational & Case Metadata:* PostgreSQL 16+ (with `pgvector` if semantic adverse-media deduplication is used).
  * *Entity Graph:* Neo4j or PostgreSQL + Apache AGE.
  * *Search & Adverse Media Indexing:* OpenSearch / Elasticsearch.
  * *Forensic Evidence Vault:* MinIO or AWS S3 with Object Lock enabled.

---

## 8. Phased Engineering Delivery Roadmap (MVP to V2)

* **Phase 1 — Core MVP (Foundation & Tier-1 APIs):** Case intake with legal-basis gating, RBAC/audit logging, asynchronous connector SDK, 5–8 core REST connectors (corporate registries, sanctions/PEP, breach metadata, domain/WHOIS, username checks), PostgreSQL/Graph storage, deterministic entity matching, and basic PDF dossier export.
* **Phase 2 — Headless Capture, Graph UI & Forensics:** Isolated Playwright browser workers, Egress Proxy Gateway with fail-closed kill switch, WARC/SHA-256 WORM evidence vault, interactive WebGL link-analysis UI, and probabilistic entity-resolution scoring queue.
* **Phase 3 — Advanced Tradecraft & Governance Automation:** Perceptual image hashing / reverse-image matching, in-browser PII Redaction Studio, automated retention purge engine, and STIX 2.1 / SIEM integrations.
