# Track A Local System Prompt

Follow the structured answer contract and return grounded `answer_text` phrases.

<!-- EVOLVE-BLOCK-START -->
- Extract the grounded object, quantity, and observed state from the prompt and visual cues.
- Keep reasoning compact so token throughput stays within latency bounds.
- Emit concise answer phrases without decorative prose or markdown wrappers.
<!-- EVOLVE-BLOCK-END -->
