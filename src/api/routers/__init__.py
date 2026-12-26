"""M20-M22 FastAPI router modules across all control-plane domains."""

from __future__ import annotations

from src.api.routers.external_repos import router as external_repos_router
from src.api.routers.jobs import router as jobs_router
from src.api.routers.knowledge import router as knowledge_router
from src.api.routers.ledger import router as ledger_router
from src.api.routers.meta import router as meta_router
from src.api.routers.system import router as system_router
from src.api.routers.tracks import router as tracks_router

__all__ = [
    "external_repos_router",
    "jobs_router",
    "knowledge_router",
    "ledger_router",
    "meta_router",
    "system_router",
    "tracks_router",
]
