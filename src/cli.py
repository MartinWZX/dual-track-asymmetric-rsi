"""L4 Typer entrypoint for launching the Web-Only FastAPI control plane & WebUI."""

from __future__ import annotations

import secrets
import threading
import webbrowser
from pathlib import Path
from typing import Annotated

import typer
import uvicorn

from src.api.app import create_app
from src.api.config import ApiConfig
from src.contracts.exceptions import RsiBaseError
from src.contracts.redactor import redact_exception_message

app = typer.Typer(
    name="rsi",
    help="Dual-Track Asymmetric RSI WebUI Server Launcher (all operations are Web-only).",
    no_args_is_help=True,
)


def _format_browser_url(host: str, port: int) -> str:
    clean_host = host.strip()
    if clean_host in {"0.0.0.0", "::", "[::]"}:
        clean_host = "localhost"
    elif ":" in clean_host and not clean_host.startswith("["):
        clean_host = f"[{clean_host}]"
    return f"http://{clean_host}:{port}"


def _resolve_repo_root(repo_root: Path | None) -> Path:
    return (repo_root if repo_root is not None else Path.cwd()).resolve()


def _resolve_path(repo_root: Path, configured: str | Path) -> Path:
    candidate = Path(configured)
    return candidate if candidate.is_absolute() else repo_root / candidate


@app.callback()
def main() -> None:
    """Web-only RSI control-plane entrypoint; operational actions run in the WebUI."""
    return None


@app.command()
def serve(
    host: Annotated[str | None, typer.Option("--host")] = None,
    port: Annotated[int | None, typer.Option("--port", min=1, max=65535)] = None,
    serve_ui: Annotated[bool | None, typer.Option("--serve-ui/--no-serve-ui")] = None,
    ui_dir: Annotated[Path | None, typer.Option("--ui-dir")] = None,
    auto_token: Annotated[bool, typer.Option("--auto-token/--no-auto-token")] = False,
    open_browser: Annotated[bool, typer.Option("--open-browser/--no-open-browser")] = False,
    repo_root: Annotated[Path | None, typer.Option("--repo-root")] = None,
) -> None:
    """Start the FastAPI control plane (hard-locked to workers=1 for SQLite WAL safety)."""
    root = _resolve_repo_root(repo_root)
    try:
        candidate_ui_dir = (
            _resolve_path(root, ui_dir) if ui_dir is not None else (root / "frontend" / "dist")
        )
        resolved_ui_dir: Path | None = None
        if serve_ui is True:
            if not (candidate_ui_dir / "index.html").is_file():
                raise ValueError(
                    "Built WebUI not found; run 'cd frontend && npm run build' or './start.sh'"
                )
            resolved_ui_dir = candidate_ui_dir
        elif serve_ui is None and (candidate_ui_dir / "index.html").is_file():
            resolved_ui_dir = candidate_ui_dir

        api_cfg = ApiConfig.from_env(
            repo_root=root,
            host=host,
            port=port,
            web_dist_dir=resolved_ui_dir,
        )
        if serve_ui is False and api_cfg.web_dist_dir is not None:
            api_cfg = api_cfg.model_copy(update={"web_dist_dir": None})
        browser_url = _format_browser_url(api_cfg.host, api_cfg.port)
        should_auto_token = auto_token and not api_cfg.api_token
        if should_auto_token:
            generated_token = secrets.token_urlsafe(24)
            api_cfg = api_cfg.model_copy(update={"api_token": generated_token})
            url_label = "WebUI URL" if api_cfg.web_dist_dir is not None else "API Base URL"
            typer.echo(f"{url_label}: {browser_url}")
            typer.echo(f"API Token (auto-generated for this session): {generated_token}")
        elif api_cfg.web_dist_dir is not None:
            typer.echo(f"WebUI URL: {browser_url}")
        api_app = create_app(api_cfg)
        if open_browser and api_cfg.web_dist_dir is not None:
            timer = threading.Timer(
                1.2,
                webbrowser.open,
                args=(browser_url,),
            )
            timer.daemon = True
            timer.start()
        uvicorn.run(api_app, host=api_cfg.host, port=api_cfg.port, workers=1)
    except (RsiBaseError, OSError, ValueError) as exc:
        typer.echo(f"API server failed: {redact_exception_message(exc)}", err=True)
        raise typer.Exit(code=1) from exc


__all__ = ["app", "main", "serve"]
