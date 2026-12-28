"""Private evidence upload, text extraction, chunking, and lexical RAG retrieval."""

import base64
import binascii
import csv
import io
import math
import re
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from pymongo.database import Database
from backend.config.database import (
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENTS_COLLECTION,
)
from backend.models.schemas import DocumentChunkResult, DocumentSummary

MAX_UPLOAD_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_DOCUMENTS_PER_USER = 25
MAX_CHUNKS_PER_DOCUMENT = 150
DEFAULT_CHUNK_SIZE = 700
DEFAULT_CHUNK_OVERLAP = 120
ALLOWED_EXTENSIONS = {".txt", ".md", ".csv", ".pdf"}

_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "are",
        "was",
        "were",
        "have",
        "has",
        "had",
        "not",
        "but",
        "into",
        "about",
        "which",
        "their",
        "there",
        "what",
        "when",
        "where",
        "how",
        "who",
    }
)

_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")

_active_docs_ctx: ContextVar[tuple[Database, str, list[str]] | None] = ContextVar(
    "terravyn_private_docs_ctx",
    default=None,
)


class SearchPrivateDocumentsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(
        min_length=2,
        max_length=300,
        description="Keyword or question to search inside uploaded private evidence files.",
    )
    top_k: int = Field(
        default=4,
        ge=1,
        le=8,
        description="Maximum number of relevant text chunks to return.",
    )


@contextmanager
def private_docs_context(
    db: Database,
    owner_id: str,
    document_ids: list[str],
) -> Iterator[None]:
    """Bind per-run MongoDB handle and owner-scoped document IDs for RAG tool calls."""
    token = _active_docs_ctx.set((db, owner_id, list(document_ids)))
    try:
        yield
    finally:
        _active_docs_ctx.reset(token)


def has_active_private_docs() -> bool:
    ctx = _active_docs_ctx.get()
    return ctx is not None and len(ctx[2]) > 0


def _tokenize(text: str) -> list[str]:
    return [tok for tok in _TOKEN_RE.findall(text.lower()) if tok not in _STOPWORDS]


def extract_text_from_bytes(filename: str, raw_bytes: bytes) -> tuple[str, str]:
    """Extract clean text from .txt, .md, .csv, or .pdf bytes."""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type {ext!r}. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
        )
    if len(raw_bytes) == 0:
        raise ValueError("Uploaded file is empty.")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("File exceeds maximum allowed size of 2 MB.")

    if ext in {".txt", ".md"}:
        return ext.lstrip("."), raw_bytes.decode("utf-8", errors="replace").strip()

    if ext == ".csv":
        decoded = raw_bytes.decode("utf-8", errors="replace")
        reader = csv.reader(io.StringIO(decoded))
        rows = [row for row in reader if any(cell.strip() for cell in row)]
        if not rows:
            return "csv", ""
        headers = [h.strip() or f"col_{i + 1}" for i, h in enumerate(rows[0])]
        lines: list[str] = []
        for row in rows[1:]:
            pairs = [
                f"{headers[i] if i < len(headers) else f'col_{i + 1}'}: {cell.strip()}"
                for i, cell in enumerate(row)
                if cell.strip()
            ]
            if pairs:
                lines.append(" | ".join(pairs))
        if not lines:
            return "csv", ", ".join(headers)
        return "csv", "\n".join(lines)

    # PDF extraction via optional pypdf dependency.
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "PDF text extraction requires the optional 'pypdf' package. "
            "Upload .csv, .txt, or .md files, or install pypdf."
        ) from exc

    reader_pdf = PdfReader(io.BytesIO(raw_bytes))
    pages: list[str] = []
    for idx, page in enumerate(reader_pdf.pages, start=1):
        extracted = (page.extract_text() or "").strip()
        if extracted:
            pages.append(f"[Page {idx}]\n{extracted}")
    return "pdf", "\n\n".join(pages)


def chunk_text(
    text: str,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
    max_chunks: int = MAX_CHUNKS_PER_DOCUMENT,
) -> list[str]:
    """Split extracted document text into overlapping searchable chunks."""
    cleaned = re.sub(r"\r\n?", "\n", text).strip()
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]

    step = max(1, chunk_size - overlap)
    chunks: list[str] = []
    start = 0
    while start < len(cleaned) and len(chunks) < max_chunks:
        end = min(len(cleaned), start + chunk_size)
        slice_text = cleaned[start:end].strip()
        if slice_text:
            chunks.append(slice_text)
        if end >= len(cleaned):
            break
        start += step
    return chunks


def store_user_document(
    db: Database,
    *,
    owner_id: str,
    filename: str,
    content_base64: str,
) -> DocumentSummary:
    """Validate, extract, chunk, and persist a user-owned private evidence document."""
    existing_count = sum(1 for _ in db[DOCUMENTS_COLLECTION].find({"owner_id": owner_id}))
    if existing_count >= MAX_DOCUMENTS_PER_USER:
        raise ValueError(
            f"Document limit reached ({MAX_DOCUMENTS_PER_USER} files). Delete an older file first."
        )

    try:
        raw_bytes = base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid base64 file content.") from exc

    file_type, extracted_text = extract_text_from_bytes(filename, raw_bytes)
    chunks = chunk_text(extracted_text)
    if not chunks:
        raise ValueError("No readable text could be extracted from the uploaded file.")

    doc_id = str(uuid4())
    now = datetime.now(UTC)
    db[DOCUMENTS_COLLECTION].insert_one(
        {
            "id": doc_id,
            "owner_id": owner_id,
            "filename": filename,
            "file_type": file_type,
            "size_bytes": len(raw_bytes),
            "chunk_count": len(chunks),
            "created_at": now,
        }
    )

    for index, content in enumerate(chunks):
        db[DOCUMENT_CHUNKS_COLLECTION].insert_one(
            {
                "document_id": doc_id,
                "owner_id": owner_id,
                "filename": filename,
                "chunk_index": index,
                "content": content,
                "tokens": _tokenize(content),
            }
        )

    return DocumentSummary(
        id=doc_id,
        filename=filename,
        file_type=file_type,
        size_bytes=len(raw_bytes),
        chunk_count=len(chunks),
        created_at=now,
    )


def list_user_documents(db: Database, owner_id: str) -> list[DocumentSummary]:
    """List private evidence documents owned by a user, newest first."""
    docs = list(db[DOCUMENTS_COLLECTION].find({"owner_id": owner_id}))
    items = [
        DocumentSummary(
            id=str(doc["id"]),
            filename=str(doc["filename"]),
            file_type=str(doc["file_type"]),
            size_bytes=int(doc["size_bytes"]),
            chunk_count=int(doc["chunk_count"]),
            created_at=doc["created_at"],
        )
        for doc in docs
    ]
    items.sort(key=lambda item: item.created_at, reverse=True)
    return items


def delete_user_document(db: Database, *, owner_id: str, document_id: str) -> bool:
    """Delete a user-owned document and cascade-delete all of its chunks."""
    res = db[DOCUMENTS_COLLECTION].delete_one({"id": document_id, "owner_id": owner_id})
    deleted = int(getattr(res, "deleted_count", 0)) > 0
    if deleted:
        db[DOCUMENT_CHUNKS_COLLECTION].delete_many(
            {"document_id": document_id, "owner_id": owner_id}
        )
    return deleted


def retrieve_relevant_chunks(
    db: Database,
    *,
    owner_id: str,
    query: str,
    top_k: int = 5,
    document_ids: list[str] | None = None,
) -> list[DocumentChunkResult]:
    """Rank owner-scoped document chunks using TF-IDF-lite lexical scoring."""
    query_tokens = _tokenize(query)
    if not query_tokens:
        return []

    mongo_query: dict[str, object] = {"owner_id": owner_id}
    if document_ids:
        mongo_query["document_id"] = {"$in": list(document_ids)}
    docs = list(db[DOCUMENT_CHUNKS_COLLECTION].find(mongo_query))
    if not docs:
        return []

    doc_count = len(docs)
    df: Counter[str] = Counter()
    chunk_token_lists: list[list[str]] = []
    for doc in docs:
        raw_tokens = doc.get("tokens")
        tokens = list(raw_tokens) if isinstance(raw_tokens, list) else _tokenize(str(doc.get("content", "")))
        chunk_token_lists.append(tokens)
        for unique_tok in set(tokens):
            df[unique_tok] += 1

    query_lower = query.strip().lower()
    scored: list[DocumentChunkResult] = []
    for doc, tokens in zip(docs, chunk_token_lists, strict=True):
        if not tokens:
            continue
        tf = Counter(tokens)
        score = 0.0
        for q_tok in set(query_tokens):
            count = tf.get(q_tok, 0)
            if count > 0:
                idf = math.log((doc_count + 1) / (df[q_tok] + 1)) + 1.0
                score += (1.0 + math.log(count)) * idf
        content = str(doc.get("content", ""))
        if query_lower in content.lower():
            score += 2.0
        if score > 0:
            scored.append(
                DocumentChunkResult(
                    document_id=str(doc["document_id"]),
                    filename=str(doc["filename"]),
                    chunk_index=int(doc["chunk_index"]),
                    score=round(score, 4),
                    content=content,
                )
            )

    scored.sort(key=lambda item: (-item.score, item.filename, item.chunk_index))
    return scored[:top_k]


def search_private_documents(payload: SearchPrivateDocumentsInput) -> dict[str, object]:
    """Tool handler invoked by the research agent when private documents are attached."""
    ctx = _active_docs_ctx.get()
    if ctx is None or not ctx[2]:
        return {"query": payload.query, "results": []}
    db, owner_id, document_ids = ctx
    matches = retrieve_relevant_chunks(
        db,
        owner_id=owner_id,
        query=payload.query,
        top_k=payload.top_k,
        document_ids=document_ids,
    )
    return {
        "query": payload.query,
        "source_type": "private_document",
        "results": [item.model_dump(mode="json") for item in matches],
    }
