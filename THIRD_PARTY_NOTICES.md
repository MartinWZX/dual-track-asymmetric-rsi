# Third-Party Notices

This repository incorporates or depends on permissive open-source software under MIT, BSD, and Apache-2.0 licenses. Copyleft dependencies (GPL, AGPL, LGPL, SSPL, BUSL) and `ultralytics` are strictly excluded (`R-AUDIT-5`).

## Python Runtime & Web Control Plane Dependencies (`pyproject.toml`)

| Package | License (SPDX) | Purpose |
| :--- | :--- | :--- |
| `fastapi` | `MIT` | L4 REST & SSE control-plane framework (`src/api/`) |
| `starlette` | `BSD-3-Clause` | ASGI toolkit used by FastAPI |
| `uvicorn` | `BSD-3-Clause` | Pure-Python ASGI server (without `[standard]`) |
| `anyio` | `MIT` | Structured async concurrency layer for Starlette/httpx |
| `pydantic` | `MIT` | L0 strict schema validation (`StrictContractModel`) |
| `pydantic-settings` | `MIT` | Environment and `.env` configuration helpers |
| `pyyaml` | `MIT` | YAML configuration loader (`configs/*.yaml`) |
| `typer` | `MIT` | L4 CLI entrypoint (`src/cli.py`) |
| `rich` | `MIT` | Terminal formatting for CLI output |
| `httpx` | `BSD-3-Clause` | Native REST client for S1 `ApiRouter` (`src/outer/api_router.py`) |

## Optional GPU Extras (`[project.optional-dependencies].gpu`)

| Package | License (SPDX) | Purpose |
| :--- | :--- | :--- |
| `torch` | `BSD-3-Clause` | PyTorch tensor and LoRA/vision training compute |
| `onnx` | `Apache-2.0` | Track B frozen runner ONNX export validation |
| `pynvml` | `BSD-3-Clause` | M16 NVML VRAM telemetry probing |

## License Texts Summary

- **MIT License**: Permission is hereby granted, free of charge, to any person obtaining a copy of the software to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies, subject to preserving copyright and permission notices, provided "AS IS" without warranty.
- **BSD-3-Clause License**: Redistribution and use in source and binary forms, with or without modification, are permitted provided copyright notices, conditions, and disclaimers are retained and contributor names are not used for endorsement without permission.
- **Apache-2.0 License**: Permissive license with explicit patent grant and NOTICE preservation requirements; no copyleft obligation.
