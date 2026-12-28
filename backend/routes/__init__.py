"""FastAPI API routers for Terravyn (/api/v1 canonical, /api legacy alias)."""

from backend.routes.router import legacy_api_router, v1_router

__all__ = ["legacy_api_router", "v1_router"]
