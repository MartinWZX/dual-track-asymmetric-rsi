# Track A Skill: Layer 1 — Local Prompt & Local Harness Tuning

Use this skill when `axis_id` is `"local_prompt_harness"` (`tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py`).

## Guidelines

1. **Local System Prompt & Task Templates (`local_prompt.md`)**:
   - Address `format_error`, `negation_logic`, and `counting_reasoning` buckets with crisp, unambiguous task templates, delimiter cues, and bounded reasoning budgets.
   - Keep instructions compact to protect context token budgets and throughput.
2. **Local Interaction Harness (`local_harness.py`)**:
   - Tune context and visual-token pruning (`visual_token_budget_ratio`), retry confidence floors, and tool-call fault-tolerance heuristics purely in memory.
   - Use `re.search`, `re.sub`, and `re.findall` (never `re.compile`) and avoid banned identifiers (`format`, `format_map`, `load`, `save`, `dump`) or leading `_` names.
