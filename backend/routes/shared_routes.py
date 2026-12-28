"""FastAPI route definitions delegating to backend.controllers.shared_controller."""

from fastapi import APIRouter, Depends, status
from backend.controllers import shared_controller
from backend.models.schemas import SharedAnalysisSnapshot

router = APIRouter(prefix="/shared", tags=["shared"])

router.add_api_route('/{token}', shared_controller.read_shared_snapshot, methods=["GET"], response_model=SharedAnalysisSnapshot)
