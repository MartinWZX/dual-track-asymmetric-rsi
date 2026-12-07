# Third-Party Notices

This repository incorporates or depends on permissive open-source software under MIT, BSD, ISC, and Apache-2.0 licenses. Copyleft dependencies (GPL, AGPL, LGPL, SSPL, BUSL) and `ultralytics` are strictly excluded (`R-AUDIT-5`).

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

## Frontend Runtime & Build Dependencies (`frontend/package.json`)

> Lockfile `frontend/package-lock.json` (`205,053` bytes, `https://registry.npmjs.org/` only, zero copyleft).

| Package | Version | License (SPDX) | Scope |
| :--- | :--- | :--- | :--- |
| `@tanstack/react-query` | `5.108.6` | `MIT` | Runtime |
| `clsx` | `2.1.1` | `MIT` | Runtime |
| `echarts` | `5.6.0` | `Apache-2.0` | Runtime |
| `lucide-react` | `0.469.0` | `ISC` | Runtime |
| `openapi-fetch` | `0.13.8` | `MIT` | Runtime |
| `react` | `19.3.1` | `MIT` | Runtime |
| `react-dom` | `19.3.1` | `MIT` | Runtime |
| `@eslint/js` | `9.39.5` | `MIT` | Dev/Build |
| `@playwright/test` | `1.65.2` | `Apache-2.0` | Dev/Test |
| `@tailwindcss/vite` | `4.3.5` | `MIT` | Dev/Build |
| `@testing-library/jest-dom` | `6.9.1` | `MIT` | Dev/Test |
| `@testing-library/react` | `16.3.3` | `MIT` | Dev/Test |
| `@testing-library/user-event` | `14.6.14` | `MIT` | Dev/Test |
| `@types/node` | `22.20.7` | `MIT` | Dev/Build |
| `@types/react` | `19.3.3` | `MIT` | Dev/Build |
| `@types/react-dom` | `19.3.0` | `MIT` | Dev/Build |
| `@vitejs/plugin-react` | `4.7.0` | `MIT` | Dev/Build |
| `eslint` | `9.39.5` | `MIT` | Dev/Lint |
| `eslint-plugin-react-hooks` | `5.2.0` | `MIT` | Dev/Lint |
| `jsdom` | `24.1.3` | `MIT` | Dev/Test |
| `openapi-typescript` | `7.13.0` | `MIT` | Dev/Codegen |
| `tailwindcss` | `4.3.5` | `MIT` | Dev/Build |
| `typescript` | `5.7.3` | `Apache-2.0` | Dev/Build |
| `typescript-eslint` | `8.20.0` | `MIT` | Dev/Lint |
| `vite` | `6.4.6` | `MIT` | Dev/Build |
| `vitest` | `3.2.7` | `MIT` | Dev/Test |

Transitive `frontend/package-lock.json` tree summary: `MIT` (349), `Apache-2.0` (23), `ISC` (20), `MPL-2.0` (12, build-time weak file-level), `BSD-2-Clause` (8), `BSD-3-Clause` (4), `0BSD` (2), `Python-2.0` (1), `CC-BY-4.0` (1), `(MIT OR CC0-1.0)` (1); zero copyleft (`GPL`/`AGPL`/`LGPL`/`SSPL`/`BUSL`).

## License Texts Summary

- **MIT License**: Permission is hereby granted, free of charge, to any person obtaining a copy of the software to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies, subject to preserving copyright and permission notices, provided "as is" without warranty.
- **ISC License**: Permissive MIT-equivalent license granting unrestricted use, copying, modifying, and distribution with copyright and permission notice preservation.
- **BSD-3-Clause License**: Redistribution and use in source and binary forms, with or without modification, are permitted provided copyright notices, conditions, and disclaimers are retained and contributor names are not used for endorsement without permission.
- **Apache-2.0 License**: Permissive license with explicit patent grant and NOTICE preservation requirements; no copyleft obligation.
