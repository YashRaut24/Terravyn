import { useEffect, useState } from "react";

import {
  deleteDocument,
  listDocuments,
  searchDocuments,
  uploadDocument,
} from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import "./PrivateDocsPanel.css";

const MAX_BYTES = 2 * 1024 * 1024;
const ALLOWED_EXT_RE = /\.(csv|txt|md|pdf)$/i;

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result ?? "");
      const base64 = result.includes(",") ? result.split(",", 2)[1] : result;
      resolve(base64);
    };
    reader.onerror = () => reject(new Error("Unable to read selected file."));
    reader.readAsDataURL(file);
  });
}

function formatBytes(bytes) {
  const numeric = Number(bytes ?? 0);
  if (numeric < 1024) return `${numeric} B`;
  if (numeric < 1024 * 1024) return `${(numeric / 1024).toFixed(1)} KB`;
  return `${(numeric / (1024 * 1024)).toFixed(2)} MB`;
}

export function PrivateDocsPanel({
  selectedDocIds = [],
  onChangeSelected = () => {},
  defaultOpen = false,
}) {
  const [open, setOpen] = useState(defaultOpen);
  const [docs, setDocs] = useState([]);
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState(null);
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    void listDocuments()
      .then((items) => {
        if (!cancelled) setDocs(Array.isArray(items) ? items : []);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(getErrorMessage(err, "Unable to load private documents."));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  function toggleDoc(docId) {
    const next = selectedDocIds.includes(docId)
      ? selectedDocIds.filter((id) => id !== docId)
      : [...selectedDocIds, docId];
    onChangeSelected(next);
  }

  async function handleFileChange(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError(null);
    if (!ALLOWED_EXT_RE.test(file.name)) {
      setError("Supported formats: .csv, .txt, .md, and .pdf.");
      return;
    }
    if (file.size > MAX_BYTES) {
      setError("File exceeds maximum allowed size of 2 MB.");
      return;
    }
    setUploading(true);
    try {
      const contentBase64 = await readFileAsBase64(file);
      const uploaded = await uploadDocument({
        filename: file.name,
        contentBase64,
      });
      setDocs((prev) => [uploaded, ...prev]);
      if (!selectedDocIds.includes(uploaded.id)) {
        onChangeSelected([...selectedDocIds, uploaded.id]);
      }
    } catch (err) {
      setError(getErrorMessage(err, "Failed to upload private evidence file."));
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(docId) {
    setError(null);
    try {
      await deleteDocument(docId);
      setDocs((prev) => prev.filter((item) => item.id !== docId));
      onChangeSelected(selectedDocIds.filter((id) => id !== docId));
    } catch (err) {
      setError(getErrorMessage(err, "Failed to delete document."));
    }
  }

  async function handlePreviewSearch() {
    const cleaned = searchQuery.trim();
    if (!cleaned) return;
    setSearching(true);
    setError(null);
    try {
      const results = await searchDocuments(cleaned, {
        topK: 3,
        documentIds: selectedDocIds.length > 0 ? selectedDocIds : null,
      });
      setSearchResults(Array.isArray(results) ? results : []);
    } catch (err) {
      setError(getErrorMessage(err, "Search failed."));
    } finally {
      setSearching(false);
    }
  }

  return (
    <div className="private-docs-wrap">
      <div className="private-docs-toggle-row">
        <button
          type="button"
          className="btn-secondary btn-sm"
          aria-expanded={open}
          onClick={() => setOpen((prev) => !prev)}
        >
          {open
            ? "Hide Private Evidence"
            : `Attach Private Evidence${selectedDocIds.length > 0 ? ` (${selectedDocIds.length})` : ""}`}
        </button>
        <span className="muted-text">
          Optional internal CSV, TXT, MD, or PDF files (max 2 MB) to ground reports.
        </span>
      </div>

      {open && (
        <div className="private-docs-panel" aria-label="Private evidence uploads">
          <div className="private-docs-upload-row">
            <label htmlFor="private-doc-upload" className="btn-secondary btn-sm">
              {uploading ? "Uploading..." : "Upload File"}
            </label>
            <input
              id="private-doc-upload"
              type="file"
              accept=".csv,.txt,.md,.pdf"
              onChange={(event) => void handleFileChange(event)}
              disabled={uploading}
              className="sr-only-input"
            />
            <span className="muted-text">
              Your uploaded files stay private to your account and are searched
              alongside public web results.
            </span>
          </div>

          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}

          {loading ? (
            <p className="muted-text">Loading uploaded files...</p>
          ) : docs.length === 0 ? (
            <p className="muted-text">
              No private files uploaded yet. Upload sales data, pricing sheets, or memos
              to include them.
            </p>
          ) : (
            <ul className="private-docs-list">
              {docs.map((doc) => {
                const checked = selectedDocIds.includes(doc.id);
                return (
                  <li key={doc.id} className="private-doc-item">
                    <label className="private-doc-check">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleDoc(doc.id)}
                      />
                      <span>
                        <strong>{doc.filename}</strong>{" "}
                        <span className="muted-text">
                          ({formatBytes(doc.size_bytes)} · {doc.chunk_count} sections)
                        </span>
                      </span>
                    </label>
                    <button
                      type="button"
                      className="btn-danger btn-sm"
                      onClick={() => void handleDelete(doc.id)}
                    >
                      Remove
                    </button>
                  </li>
                );
              })}
            </ul>
          )}

          {docs.length > 0 && (
            <div className="private-docs-search">
              <div className="inline-add">
                <input
                  type="text"
                  aria-label="Preview document search"
                  placeholder="Test query against your uploaded files..."
                  value={searchQuery}
                  onChange={(event) => setSearchQuery(event.target.value)}
                />
                <button
                  type="button"
                  className="btn-secondary btn-sm"
                  onClick={() => void handlePreviewSearch()}
                  disabled={searching || !searchQuery.trim()}
                >
                  {searching ? "Searching..." : "Test Retrieval"}
                </button>
              </div>
              {searchResults && (
                <div className="private-docs-results">
                  {searchResults.length === 0 ? (
                    <p className="muted-text">No matching sections found.</p>
                  ) : (
                    searchResults.map((hit) => (
                      <div
                        key={`${hit.document_id}-${hit.chunk_index}`}
                        className="private-doc-hit"
                      >
                        <div className="private-doc-hit-head">
                          <strong>{hit.filename}</strong>
                          <span className="badge">
                            section #{hit.chunk_index} · relevance{" "}
                            {hit.score.toFixed(2)}
                          </span>
                        </div>
                        <p className="muted-text">{hit.content.slice(0, 220)}</p>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default PrivateDocsPanel;
