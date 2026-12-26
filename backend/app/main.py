"""FastAPI application entry point."""
from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import agent, documents, invoices, reconcile, search, system
from app.api.deps import require_api_key
from app.api.errors import install_error_handlers
from app.config import get_settings

settings = get_settings()

app = FastAPI(
    title="Document Intelligence API",
    version="1.0.0",
    description="Upload documents, track processing, read/correct extracted invoices, search, reconcile.",
    dependencies=[Depends(require_api_key)],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api = APIRouter(prefix="/api/v1")
api.include_router(documents.router)
api.include_router(invoices.router)
api.include_router(search.router)
api.include_router(reconcile.router)
api.include_router(system.router)
api.include_router(agent.router)
app.include_router(api)

# Root health aliases for `curl localhost:8000/health` (see README).
app.add_api_route("/health", system.health, methods=["GET"], include_in_schema=False)
app.add_api_route("/health/ready", system.ready, methods=["GET"], include_in_schema=False)

install_error_handlers(app)
