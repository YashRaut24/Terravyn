"""Authenticated routes for private evidence uploads and lexical RAG search."""

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.database import Database
from backend.middleware.auth import get_current_user
from backend.models.documents import (
    delete_user_document,
    list_user_documents,
    retrieve_relevant_chunks,
    store_user_document,
)
from backend.config.database import get_database
from backend.models.schemas import (
    DocumentChunkResult,
    DocumentSearchRequest,
    DocumentSummary,
    UploadDocumentRequest,
    UserPublic,
)

def upload_document(
    payload: UploadDocumentRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> DocumentSummary:
    """Upload, extract, chunk, and index a private evidence file for the current user."""
    try:
        return store_user_document(
            db,
            owner_id=current_user.id,
            filename=payload.filename,
            content_base64=payload.content_base64,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

def list_documents(
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> list[DocumentSummary]:
    """List private evidence documents owned by the authenticated user."""
    return list_user_documents(db, current_user.id)

def delete_document(
    document_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> dict[str, str]:
    """Delete a private evidence document and all indexed chunks."""
    deleted = delete_user_document(db, owner_id=current_user.id, document_id=document_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return {"status": "deleted", "id": document_id}

def search_documents(
    payload: DocumentSearchRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> list[DocumentChunkResult]:
    """Retrieve the highest-scoring chunks matching a query from the user's uploads."""
    return retrieve_relevant_chunks(
        db,
        owner_id=current_user.id,
        query=payload.query,
        top_k=payload.top_k,
        document_ids=payload.document_ids,
    )
