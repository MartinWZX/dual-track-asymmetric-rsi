# Track A Skill: Prompt & Local Harness Tuning

Use this skill when `axis_id` is `"harness_prompt"` (`tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py`).

## Guidelines

1. **Format & Schema Alignment (`local_prompt.md`)**:
   - Address `format_error` buckets with crisp, unambiguous output instructions, concise delimiter cues, and bounded reasoning step budgets.
   - Keep instructions compact to preserve context tokens and effective throughput (`effective_fps`).
2. **Pure-Compute Post-Processing & Retry Logic (`local_harness.py`)**:
   - Use `re.search`, `re.sub`, and `re.findall` (never `re.compile`) to extract structured JSON or answer spans reliably.
   - Avoid banned identifiers such as `format`, `format_map`, `load`, `save`, `dump`, or `_`-prefixed helper names.
   - Tune retry/fallback scoring or token-allocation heuristics without any file I/O or network calls.
