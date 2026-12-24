from fastapi import APIRouter
from server.api.analyses import router as analyses_router
from server.api.analyses import ws_router as analyses_ws_router
from server.api.auth import router as auth_router
from server.api.documents import router as documents_router
from server.api.shared import router as shared_router
from server.api.workspaces import router as workspaces_router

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
