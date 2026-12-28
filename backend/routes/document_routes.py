"""FastAPI route definitions delegating to backend.controllers.document_controller."""

from fastapi import APIRouter, Depends, status
from backend.controllers import document_controller
from backend.middleware.auth import get_current_user
from backend.models.schemas import DocumentChunkResult, DocumentSummary

router = APIRouter(
    prefix="/documents",
    tags=["documents"],
    dependencies=[Depends(get_current_user)],
)

router.add_api_route('', document_controller.upload_document, methods=["POST"], response_model=DocumentSummary, status_code=status.HTTP_201_CREATED)
router.add_api_route('', document_controller.list_documents, methods=["GET"], response_model=list[DocumentSummary])
router.add_api_route('/{document_id}', document_controller.delete_document, methods=["DELETE"])
router.add_api_route('/search', document_controller.search_documents, methods=["POST"], response_model=list[DocumentChunkResult])
