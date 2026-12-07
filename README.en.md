[简体中文](./README.md) | [English](./README.en.md)

# Dual-Track Asymmetric L4 RSI

> An auditable, anti-contamination, budget-bounded Recursive Self-Improvement system for LLM reasoning (Track A) and vision perception (Track B).

---

## 1. Requirements

- **Cost-Controlled Outer Cognitive Synergy**: Support both metered cloud REST APIs and authenticated local CLI agents under strict budget and call-count caps, while preventing raw samples or sensitive data from leaking.
- **Dual-Track Isolation & Single-Axis Evolution**: Keep language reasoning (Track A) and vision perception (Track B) isolated; unlock only one optimization axis and one target file per cycle to prevent confounded attribution, and strictly forbid `ultralytics` or any copyleft packages (`MIT` / `Apache-2.0` dependencies only).
- **Anti-Leakage Knowledge & Objective Evaluation**: Filter out post-cutoff papers and brand-identifying terms by strict calendar date; evaluate on immutable, checksum-anchored dual-layer benchmarks (temporal lineage and synthetic out-of-distribution).
- **Bounded Meta-Evolution & Anti-Cheating Guardrails**: Validate prompt and skill revisions via same-anchor paired A/B testing with rollback cooldown; block cheating or unauthorized execution through two-phase train/infer sandbox separation, pure-stdlib independent judges, and AST whitelists.

---

## 2. Solution

- **Dual-Mode Outer Routing & Egress Guard**: `src/outer/` provides a unified cognitive interface supporting native OpenAI / Anthropic REST APIs and isolated empty-directory local CLI agents (`agy`, `claude`, `pi`, `gemini`, `custom`), enforcing pre-flight daily, per-run, and call-count limits while blocking raw samples, truth files, and host paths.
- **Temporal-Cutoff Literature Retrieval**: `src/knowledge_engine/` parses paper evolution triplets, quarantines post-cutoff entries, anonymizes brand and benchmark names, and serves failure-slice guidance via injection-safe SQLite FTS5 token queries without leaking ground truth.
- **Axis-Locked Scheduling & Isolated Sandboxes**: `src/orchestrator/` and `src/runtime/` confine all file I/O to read-only `runner.py` scaffolds, permitting edits solely inside `EVOLVE-BLOCK` pure-compute regions verified by an AST whitelist; evaluation splits training (`--phase train`) and inference (`--phase infer`) into mutually blind phases scored by pure-stdlib judges under accuracy, FPS, and VRAM constraints, advancing winners via independent Git ratchets.
- **Same-Anchor Equal-Step Paired A/B Meta-Evolution**: Prompt and skill revisions are evaluated in temporary candidate branches against the active baseline on identical code anchors, adjudicated by zero-intercept OLS slope difference through `(0, s_0)` for merge, flat rejection, or rollback cooldown with crash-safe SQLite state persistence.

---

## 3. How to Use

### Installation

```bash
# Install CPU-only offline dependencies (or add --extra gpu for single-GPU CUDA)
uv sync --frozen --no-extra gpu
git config core.hooksPath .githooks
```

### Environment Configuration

Copy `.env.example` to an untracked `.env` file (never commit `.env`), resolved in precedence `CLI flags > os.environ > .env > configs/system.yaml`:
- `RSI_PROVIDER`: Cognitive backend (`mock`, `local_cli`, `openai`, `anthropic`)
- `RSI_LOCAL_CLI_AGENT`: Local CLI preset (`agy`, `claude`, `pi`, `gemini`, `custom`)
- `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `RSI_API_BASE_URL`: Cloud API credentials and compatible endpoint
- `RSI_SANDBOX_MODE` / `RSI_RUNTIME_PROFILE`: Sandbox mode (`subprocess_pgroup` / `docker`) and runtime profile (`ci_mock` / `live_gpu`)

### Core Commands

```bash
# 1. Verify read-only evaluation manifest and ingest cutoff-sanitized literature
uv run --frozen rsi verify
uv run --frozen rsi ingest --drop-post-cutoff

# 2. Run baseline evaluation, track evolution rounds, and inspect the Pareto dashboard
uv run --frozen rsi baseline --track <track_a|track_b> --benchmark <benchmark_id> [--mock]
uv run --frozen rsi run --track <track_a|track_b> --benchmark <benchmark_id> --rounds <N> [--provider mock|local_cli|openai|anthropic] [--cli-agent <name>] [--model <name>] [--mock]
uv run --frozen rsi report [--track <track_a|track_b>] [--benchmark <benchmark_id>]

# 3. Run static checks, privacy/consistency audits, and offline test suite
uv run --frozen ruff check src tracks eval_readonly scripts tests
uv run --frozen mypy --strict src tracks eval_readonly scripts && uv run --frozen mypy tests
uv run --frozen python scripts/audit_consistency.py --stage ms11 --base-ref HEAD --allowed-prefixes "" --deviation-log PROGRESS.md
uv run --frozen python scripts/audit_privacy.py --all
uv run --frozen pytest -v -m "not hardware and not live_api and not live_cli"
```
