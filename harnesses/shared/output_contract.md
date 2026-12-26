# Single-File Proposal & EVOLVE-BLOCK Output Contract (`Skill + CLI + Strict Schema`)

## 0. Three-Layer Outer Control Pipeline

Part 1 guides external AI CLIs through a deterministic three-stage contract:
1. **Skill Routing**: Load `constitution.md`, `output_contract.md`, `system_prompt.md`, plus ONLY the skill matching the active `axis_id` to minimize token overhead and keep guidance sharp.
2. **CLI Structured Output**: Compatible CLIs (e.g., `agy`, `claude`) receive `EvolutionHypothesis.model_json_schema()` natively via `--json-schema` inside an isolated empty directory.
3. **Strict Schema & AST Post-Verification**: Every response is strictly checked by Pydantic (`extra="forbid"`), target/commit/marker invariants, egress privacy scanning, and Python `ast.parse()` before entering the inner training loop; bounded self-repair retries feed back redacted validation errors.

## 1. JSON Response Schema (`EvolutionHypothesis`)

Respond with a single valid JSON object (no surrounding markdown prose) matching `EvolutionHypothesis`:
- `hypothesis_id`: unique short identifier string.
- `track_id`: exact track identifier (`"track_a"` or `"track_b"`).
- `benchmark_id`: exact benchmark identifier from the request.
- `axis_id`: exact active optimization axis identifier from the request.
- `parent_commit`: exact 40-char parent commit hash from the request.
- `summary`: concise one-sentence description of the hypothesis.
- `expected_primary_delta`: numeric expected change in primary score.
- `expected_fps_delta`: numeric expected change in effective FPS (default `0.0`).
- `expected_vram_delta_mb`: numeric expected change in peak VRAM MB (default `0.0`).
- `edit`: object with:
  - `target_file`: single path strictly inside `allowed_files`.
  - `evolve_block_content`: replacement body ONLY (without the delimiter marker lines).
  - `rationale`: concise mechanistic justification citing failure buckets or triplets.
- `cited_triplet_ids`: list of cited `triplet_id` strings from retrieved triplets.

## 2. EVOLVE-BLOCK Marker & Boundary Rules (`R-M9-AST`)

- Python mutable targets use 0-indent top-level comment markers:
  ```python
  # EVOLVE-BLOCK-START
  ...
  # EVOLVE-BLOCK-END
  ```
- Markdown mutable targets (such as `tracks/track_a_llm/local_prompt.md`) use HTML comment markers:
  ```markdown
  <!-- EVOLVE-BLOCK-START -->
  ...
  <!-- EVOLVE-BLOCK-END -->
  ```
- Provide ONLY the replacement lines inside `evolve_block_content`. Never duplicate the delimiter markers inside `evolve_block_content`, and never modify code outside the delimiters.

## 3. Pure-Compute AST Whitelist & Banned Identifier Avoidance (`R-M9-AST`)

All evolved Python code inside `EVOLVE-BLOCK` MUST satisfy static AST validation:
- **Zero-arg `super().__init__()`**: always call `super().__init__()` with zero arguments inside `nn.Module` subclasses.
- **No leading `_` on helpers or attributes**: never define or reference `_`-prefixed helper functions, methods, variables, or attributes inside the block (only single `_` as an unused loop/unpacking target and allowed dunders `__init__`, `__call__`, `__len__`, `__getitem__`, `__repr__` are permitted).
- **Regex calls**: use `re.search`, `re.sub`, and `re.findall` directly; NEVER call `re.compile` or `compile`.
- **Module traversal**: use `named_children()` or `parameters()` on `nn.Module`; NEVER call `.modules()`.
- **Allowed imports only** (no `*` imports, no relative imports): `math`, `random`, `statistics`, `functools`, `itertools`, `collections`, `dataclasses`, `typing`, `enum`, `json`, `copy`, `re`, `bisect`, `heapq`, `torch`, `torch.nn`, `torch.nn.functional`, `torch.nn.init`, `torch.optim`, `torch.optim.lr_scheduler`, `torch.amp`, `torch.linalg`, `numpy`, `numpy.linalg`, `numpy.random`.
- **Avoid collision-prone and banned identifiers** (as variable names, function names, imports, or attributes):
  `export`, `onnx`, `format`, `format_map`, `storage`, `lib`, `signal`, `load`, `save`, `dump`, `savez`, `savez_compressed`, `open`, `eval`, `exec`, `compile`, `breakpoint`, `input`, `globals`, `locals`, `vars`, `dir`, `setattr`, `delattr`, `os`, `sys`, `subprocess`, `shutil`, `pathlib`, `io`, `builtins`, `importlib`, `ctypes`, `socket`, `urllib`, `http`, `pickle`, `inspect`, `gc`, `threading`, `multiprocessing`, `asyncio`, `tempfile`, `glob`, `profiler`, `jit`, `hub`, `utils`, `ops`, `fx`, `testing`, `mro`, `subclasses`.
- **Forbidden statements**: `global`, `nonlocal`, `del`, `async def`, `await`.
- **Zero stubs**: never emit `pass`, `...`, `raise NotImplementedError`, or uppercase stub markers.
