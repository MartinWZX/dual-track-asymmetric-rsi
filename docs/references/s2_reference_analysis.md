# S2 Reference Analysis: Genealogy Knowledge Engine (`M5`–`M7`)

- **Target Subsystem**: `S2` (`M5`–`M7`: `src/knowledge_engine/genealogy_parser.py`, `src/knowledge_engine/diff_sanitizer.py`, `src/knowledge_engine/retriever.py`), `scripts/ingest_lineage.py`, and `knowledge/seed_lineages/` (`knowledge/seed_lineages/llm_lineage_seed.json`, `knowledge/seed_lineages/vision_lineage_seed.json`)
- **Upstream Reference**: `GAIR-NLP/ASI-Arch` (`https://github.com/GAIR-NLP/ASI-Arch`, `cognition_base/`)
- **SPDX License**: `Apache-2.0`
- **License Verification Record**:
  - `gh api repos/GAIR-NLP/ASI-Arch/license` returned `spdx_id: "Apache-2.0"` (`license.key: "apache-2.0"`, `license.name: "Apache License 2.0"`).
  - `LICENSE` at repository root contains the full Apache License Version 2.0 text; `README.md` displays the `Apache-2.0` license badge and documents the `cognition_base/` subsystem alongside `arXiv:2507.18074`.
- **Copyright Holder(s) & Year(s)** (personal email addresses intentionally omitted):
  - `GAIR-NLP/ASI-Arch`: `GAIR-NLP` / `ASI-Arch` authors (`2025`; repository created `2025-07-18`, paper `2025`)
- **Clean-Room Boundary**: This document extracts architectural patterns only. Zero upstream source code is copied into `<REPO_ROOT>`.

---

## 1. Upstream Architectural Summary (`GAIR-NLP/ASI-Arch` `cognition_base/`)

`GAIR-NLP/ASI-Arch` (`Apache-2.0`) implements its domain literature grounding in `cognition_base/` using three decoupled layers:

1. **Structured Paper Cognition Corpus (`cognition_base/cognition/*.json`)**:
   - Pre-processed JSON documents keyed by paper identifier (e.g., `arxiv.org_abs_<id>.json`). Each file stores a list of structured design records with fields `DESIGN_INSIGHT`, `EXPERIMENTAL_TRIGGER_PATTERNS`, `BACKGROUND`, `ALGORITHMIC_INNOVATION`, and `IMPLEMENTATION_GUIDANCE` (plus optional `DESIGN_AI_INSTRUCTIONS`).
2. **Trigger-Pattern-Indexed RAG Service (`cognition_base/rag_service.py`)**:
   - Defines `RAGDocument` and `OpenSearchRAGService`, skipping records with empty `EXPERIMENTAL_TRIGGER_PATTERNS` and indexing trigger patterns with local dense embeddings (`LocalEmbeddingClient` / `intfloat/e5-base-v2`) into OpenSearch (`knn_vector` HNSW + text analyzer) so failure or experimental observations retrieve matching algorithmic innovations and implementation guidance.
3. **Sidecar HTTP Wrapper (`cognition_base/rag_api.py`, `cognition_base/docker-compose.yml`, `cognition_base/requirements.txt`)**:
   - Wraps the OpenSearch client and SentenceTransformer encoder in a Flask REST API (`/health`, `/search`) requiring an external OpenSearch container, `opensearch-py`, `sentence-transformers`, `torch`, `transformers`, and `flask`.

---

## 2. Clean-Room Patterns Mapped to S2 (`M5`–`M7`)

### 2.1 Five-Dimensional Paper Genealogy & Evolution-Diff Triplets (`M5`: `src/knowledge_engine/genealogy_parser.py`)

- **Upstream Pattern**: Decomposing research papers into structured records separating prior context (`BACKGROUND`), experimental trigger cues (`EXPERIMENTAL_TRIGGER_PATTERNS`), and concrete design deltas (`ALGORITHMIC_INNOVATION`, `IMPLEMENTATION_GUIDANCE`).
- **S2 Adaptation (`GenealogyParserProtocol` in `src/contracts/interfaces/s2_knowledge.py`)**:
  - **Curated Seed Lineage Parsing**: `GenealogyParserProtocol.parse_file(path: Path)` parses local JSON lineage files (including `knowledge/seed_lineages/llm_lineage_seed.json` and `knowledge/seed_lineages/vision_lineage_seed.json`) into two strongly-typed L0 schema tuples (`src/contracts/schemas/evolution_diff.py`): `tuple[PaperGenealogyNode, ...]` and `tuple[EvolutionDiffTriplet, ...]`.
  - **5-Dimensional Genealogy Node (`PaperGenealogyNode`)**: Captures each research node across five orthogonal axes—`architecture_dim`, `objective_dim`, `data_dim`, `training_dim`, and `inference_dim`—along with `node_id`, `title`, `published_date`, `track_id` (`track_a` / `track_b`), `failure_modes_addressed`, and `source_concept`.
  - **Actionable Evolution-Diff Triplets (`EvolutionDiffTriplet`)**: Represents parent-to-child evolutionary edges (`parent_node_id -> child_node_id`) via `(problem_slice, mechanism_delta, expected_tradeoff)` annotated with `track_id`, `axis_hint`, and `published_date`. Separating the failure trigger (`problem_slice`) from the concrete change (`mechanism_delta`) and cost/risk profile (`expected_tradeoff`) lets `S2` deliver concise, high-signal engineering priors without transmitting raw literature prose.

### 2.2 Fail-Closed Temporal Cutoff, Concept Anonymization & Quarantine (`M6`: `src/knowledge_engine/diff_sanitizer.py`)

- **Upstream Gap**: `ASI-Arch`'s `cognition_base/` keys cognition documents by filename stem (`paper_key`) without validating ISO publication dates against a benchmark cutoff or anonymizing named post-cutoff concepts before agent consumption.
- **S2 Adaptation (`R-M6-TIME`, `DiffSanitizerProtocol` in `src/contracts/interfaces/s2_knowledge.py`)**:
  - **Fail-Closed ISO 8601 Temporal Gate (`sanitize_node(node, cutoff_date)`)**: Enforces `R-M6-TIME` against `knowledge_cutoff_date` (`configs/system.yaml`, `YYYY-MM-DD`). If `cutoff_date` or `node.published_date` is `None`, empty, malformed, not a valid calendar date, or `node.published_date > cutoff_date`, `M6` immediately raises `TemporalLeakageError` (`src/contracts/exceptions.py`). Undated or unparseable entries never pass silently.
  - **Concept Anonymization**: Strips or generalizes identifiable `source_concept` labels and paper/benchmark leakage markers into mechanism-level terminology before triplets are persisted or forwarded toward `M4` (`PlannerProtocol`), complementing `src/contracts/redactor.py` cloud-egress checks.
  - **Quarantine Mode vs. Hard Abort (`ingest_batch(..., drop_post_cutoff=False)`)**:
    - Default (`drop_post_cutoff=False`): any `TemporalLeakageError` aborts the entire batch before indexing.
    - Quarantine (`drop_post_cutoff=True`, wired via `scripts/ingest_lineage.py --drop-post-cutoff`): catches **only** valid post-cutoff `TemporalLeakageError` nodes (strictly `published_date > cutoff_date`) and their associated `EvolutionDiffTriplet` entries, excluding them from the returned `SanitizedKnowledgeBatch` while recording `quarantined_post_cutoff_count >= 0`. Missing or malformed dates still fail hard even when `drop_post_cutoff=True`.

### 2.3 Pure-Python SQLite WAL + FTS5 Safe Failure-Slice Retrieval (`M7`: `src/knowledge_engine/retriever.py`)

- **Upstream Pattern**: Indexing `EXPERIMENTAL_TRIGGER_PATTERNS` as the primary lookup key so experimental failures retrieve targeted design interventions rather than generic paper summaries.
- **S2 Adaptation (`R-M7-FTS`, `KnowledgeRetrieverProtocol` in `src/contracts/interfaces/s2_knowledge.py`, `ADR-001`)**:
  - **Zero External Service Dependencies (`ADR-001`)**: Replaces `ASI-Arch`'s OpenSearch cluster, Flask sidecar, `sentence-transformers`, and `torch` embedding stack with 100% pure Python stdlib `sqlite3` (WAL journal mode) and SQLite `FTS5`, preserving deterministic offline execution and strict L2 isolation (`src/knowledge_engine/` imports downward from `src/contracts/` only).
  - **Sanitized Batch Indexing (`index_batch(batch: SanitizedKnowledgeBatch) -> int`)**: Indexes only post-`M6` `SanitizedKnowledgeBatch` records into SQLite + `FTS5` over `axis_hint`, `problem_slice`, `mechanism_delta`, and `expected_tradeoff`, guaranteeing pre-cutoff provenance (`EvolutionDiffTriplet.published_date` matching `^\d{4}-\d{2}-\d{2}$`).
  - **FTS5 Syntax-Injection-Safe Token Quoting (`retrieve_for_slice(query_text, *, track_id=None, limit=5)`)**: `FailureSliceSummary` error buckets, `benchmark_id`, and `axis_id` strings can contain hyphens (`-`), colons (`:`), quotes (`"`), parentheses, or FTS5 boolean keywords (`AND`, `OR`, `NOT`, `NEAR`). Per `R-M7-FTS`, `M7` tokenizes `query_text` exclusively into `[A-Za-z0-9_]+` tokens, wraps each token in double quotes (`"token"`), joins them with `OR`, and binds the resulting expression as a SQL parameter (`MATCH ?`). If no valid tokens are extracted, `retrieve_for_slice` returns `[]` immediately without executing an FTS5 query.
  - **Cross-Subsystem Protocol Wiring**: `src/orchestrator/scheduler.py` (`M8`) invokes `KnowledgeRetrieverProtocol.retrieve_for_slice` with failure-slice bucket terms and passes the retrieved `EvolutionDiffTriplet` sequence to `PlannerProtocol.propose_edit` (`M4`), maintaining strict zero cross-imports among L2 subsystems (`S1`, `S2`, `S3`, `S6`).
