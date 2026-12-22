import { useEffect, useState } from "react";

import {
  deleteAnalysisComment,
  listAnalysisComments,
  listWorkspaces,
  postAnalysisComment,
  shareAnalysisToWorkspace,
} from "../api/client";
import { getErrorMessage } from "../utils/errors";
import "./CommentsPanel.css";

function formatTime(iso) {
  if (!iso) return "";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return String(iso);
  return parsed.toLocaleString();
}

export function CommentsPanel({ analysis, currentUser, onAnalysisUpdated, onNotify }) {
  const [comments, setComments] = useState([]);
  const [body, setBody] = useState("");
  const [posting, setPosting] = useState(false);
  const [workspaces, setWorkspaces] = useState([]);
  const [selectedWs, setSelectedWs] = useState(analysis?.workspace_id ?? "");
  const [sharing, setSharing] = useState(false);
  const [error, setError] = useState(null);

  const isOwner = Boolean(currentUser && analysis?.owner_id === currentUser.id);

  useEffect(() => {
    if (!analysis?.id) return;
    let cancelled = false;
    setError(null);
    setSelectedWs(analysis.workspace_id ?? "");
    void listAnalysisComments(analysis.id)
      .then((items) => {
        if (!cancelled) setComments(Array.isArray(items) ? items : []);
      })
      .catch(() => {
        if (!cancelled) setComments([]);
      });
    if (isOwner) {
      void listWorkspaces()
        .then((items) => {
          if (!cancelled) setWorkspaces(Array.isArray(items) ? items : []);
        })
        .catch(() => {
          if (!cancelled) setWorkspaces([]);
        });
    }
    return () => {
      cancelled = true;
    };
  }, [analysis?.id, analysis?.workspace_id, isOwner]);

  async function handlePost(event) {
    event.preventDefault();
    const cleaned = body.trim();
    if (!cleaned) return;
    setPosting(true);
    setError(null);
    try {
      const created = await postAnalysisComment(analysis.id, cleaned);
      setComments((prev) => [...prev, created]);
      setBody("");
    } catch (err) {
      setError(getErrorMessage(err, "Unable to post comment."));
    } finally {
      setPosting(false);
    }
  }

  async function handleDelete(commentId) {
    setError(null);
    try {
      await deleteAnalysisComment(analysis.id, commentId);
      setComments((prev) => prev.filter((item) => item.id !== commentId));
    } catch (err) {
      setError(getErrorMessage(err, "Unable to delete comment."));
    }
  }

  async function handleShareToTeam() {
    if (!selectedWs) return;
    setSharing(true);
    setError(null);
    try {
      const updated = await shareAnalysisToWorkspace(selectedWs, analysis.id);
      onAnalysisUpdated?.(updated);
      onNotify?.("Analysis shared with team workspace.", "success");
    } catch (err) {
      setError(getErrorMessage(err, "Failed to share analysis with team."));
    } finally {
      setSharing(false);
    }
  }

  return (
    <section className="card comments-panel" aria-label="Approval gate comments">
      <div className="observability-header">
        <div>
          <h3>Approval Gate Discussion ({comments.length})</h3>
          <p className="muted-text">
            Review findings with teammates before approving or rejecting.
          </p>
        </div>

        {isOwner && workspaces.length > 0 && (
          <div className="share-team-row">
            <select
              aria-label="Select team workspace"
              value={selectedWs}
              onChange={(e) => setSelectedWs(e.target.value)}
              disabled={sharing}
            >
              <option value="">Share to Team...</option>
              {workspaces.map((ws) => (
                <option key={ws.id} value={ws.id}>
                  {ws.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn-secondary btn-sm"
              onClick={() => void handleShareToTeam()}
              disabled={sharing || !selectedWs || selectedWs === analysis.workspace_id}
            >
              {analysis.workspace_id === selectedWs && selectedWs
                ? "Shared"
                : sharing
                  ? "Sharing..."
                  : "Share"}
            </button>
          </div>
        )}
      </div>

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}

      {comments.length > 0 && (
        <ul className="comments-list">
          {comments.map((comment) => {
            const canDelete = currentUser?.id === comment.author_id || isOwner;
            return (
              <li key={comment.id} className="comment-item">
                <div className="comment-head">
                  <div>
                    <strong>{comment.author_name}</strong>{" "}
                    <span className="badge">{comment.author_role}</span>{" "}
                    <span className="muted-text">{formatTime(comment.created_at)}</span>
                  </div>
                  {canDelete && (
                    <button
                      type="button"
                      className="link-button"
                      onClick={() => void handleDelete(comment.id)}
                    >
                      Delete
                    </button>
                  )}
                </div>
                <p className="comment-body">{comment.body}</p>
              </li>
            );
          })}
        </ul>
      )}

      <form className="inline-add comment-form" onSubmit={handlePost}>
        <input
          type="text"
          aria-label="Add approval comment"
          placeholder="Add a review note or question for approvers..."
          value={body}
          onChange={(e) => setBody(e.target.value)}
          disabled={posting}
        />
        <button
          type="submit"
          className="btn-primary btn-sm"
          disabled={posting || !body.trim()}
        >
          {posting ? "Posting..." : "Post Comment"}
        </button>
      </form>
    </section>
  );
}

export default CommentsPanel;
