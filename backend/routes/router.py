from fastapi import APIRouter

from backend.routes.analysis_routes import router as analyses_router
from backend.routes.analysis_routes import ws_router as analyses_ws_router
from backend.routes.auth_routes import router as auth_router
from backend.routes.document_routes import router as documents_router
from backend.routes.shared_routes import router as shared_router
from backend.routes.workspace_routes import router as workspaces_router

# Canonical versioned API surface documented in OpenAPI/Swagger.
v1_router = APIRouter(prefix="/api/v1")
v1_router.include_router(auth_router)
v1_router.include_router(analyses_router)
v1_router.include_router(analyses_ws_router)
v1_router.include_router(documents_router)
v1_router.include_router(shared_router)
v1_router.include_router(workspaces_router)

# Legacy /api compatibility alias (kept out of OpenAPI schema to avoid duplicate entries).
legacy_api_router = APIRouter(prefix="/api", include_in_schema=False)
legacy_api_router.include_router(auth_router)
legacy_api_router.include_router(analyses_router)
legacy_api_router.include_router(analyses_ws_router)
legacy_api_router.include_router(documents_router)
legacy_api_router.include_router(shared_router)
legacy_api_router.include_router(workspaces_router)
