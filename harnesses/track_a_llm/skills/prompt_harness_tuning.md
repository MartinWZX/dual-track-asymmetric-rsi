# Track A Skill: Layer 1 — Local Prompt & Local Harness Tuning

Use this skill when `axis_id` is `"local_prompt_harness"` (`tracks/track_a_llm/local_prompt.md`, `tracks/track_a_llm/local_harness.py`).

## Guidelines

1. **Local System Prompt & Task Templates (`local_prompt.md`)**:
   - Address `format_error`, `negation_logic`, `counting_reasoning`, and text/visual hallucination buckets with crisp task templates, Few-Shot (text/multimodal) examples, visual-grounding cues (locate visible evidence before answering), refusal boundaries, and structured output constraints.
   - Keep instructions compact to protect context token budgets and reduce forgetting of general capabilities.
2. **Local Interaction Harness (`local_harness.py`)**:
   - Tune task execution chain, context organization & visual-token pruning (`visual_token_budget_ratio`), rule/tool constraints, retry confidence floors, and automated verification feedback loops purely in memory.
   - Use `re.search`, `re.sub`, and `re.findall` (never `re.compile`) and avoid banned identifiers (`format`, `format_map`, `load`, `save`, `dump`) or leading `_` names.
