import { useCallback, useEffect, useRef, useState } from "react";

import {
  deleteAnalysisComment,
  getAnalysisCommentsWsUrl,
  listAnalysisComments,
  listWorkspaces,
  postAnalysisComment,
  shareAnalysisToWorkspace,
} from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import "./CommentsPanel.css";

function formatTime(iso) {
  if (!iso) return "";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return String(iso);
  return parsed.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function upsertComment(list, incoming) {
  if (!incoming?.id) return list;
  if (list.some((item) => item.id === incoming.id)) {
    return list.map((item) => (item.id === incoming.id ? incoming : item));
  }
  return [...list, incoming];
}

export function CommentsPanel({ analysis, currentUser, onAnalysisUpdated, onNotify }) {
  const [comments, setComments] = useState([]);
  const [body, setBody] = useState("");
  const [posting, setPosting] = useState(false);
  const [workspaces, setWorkspaces] = useState([]);
  const [selectedWs, setSelectedWs] = useState(analysis?.workspace_id ?? "");
  const [sharing, setSharing] = useState(false);
  const [wsState, setWsState] = useState("connecting");
  const [onlineCount, setOnlineCount] = useState(0);
  const [typingUsers, setTypingUsers] = useState([]);
  const [error, setError] = useState(null);

  const socketRef = useRef(null);
  const typingTimersRef = useRef(new Map());
  const lastTypingSentRef = useRef(0);
  const listEndRef = useRef(null);

  const isOwner = Boolean(currentUser && analysis?.owner_id === currentUser.id);

  const clearTypingUser = useCallback((userId) => {
    const existingTimer = typingTimersRef.current.get(userId);
    if (existingTimer) {
      window.clearTimeout(existingTimer);
      typingTimersRef.current.delete(userId);
    }
    setTypingUsers((prev) => prev.filter((item) => item.userId !== userId));
  }, []);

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

  // Live WebSocket room connection with automatic reconnect.
  useEffect(() => {
    if (!analysis?.id || typeof WebSocket === "undefined") {
      setWsState("offline");
      return undefined;
    }

    let unmounted = false;
    let reconnectTimer = null;
    let retryAttempt = 0;

    function connect() {
      if (unmounted) return;
      setWsState("connecting");
      let ws;
      try {
        ws = new WebSocket(getAnalysisCommentsWsUrl(analysis.id));
      } catch {
        setWsState("offline");
        return;
      }
      socketRef.current = ws;

      ws.onopen = () => {
        retryAttempt = 0;
        if (!unmounted) setWsState("live");
      };

      ws.onmessage = (event) => {
        if (unmounted) return;
        let payload;
        try {
          payload = JSON.parse(event.data);
        } catch {
          return;
        }
        if (!payload || typeof payload !== "object") return;

        if (payload.type === "connected" || payload.type === "presence") {
          if (typeof payload.online_count === "number") {
            setOnlineCount(payload.online_count);
          }
          setWsState("live");
          return;
        }

        if (payload.type === "comment_created" && payload.comment) {
          setComments((prev) => upsertComment(prev, payload.comment));
          if (payload.comment.author_id) {
            clearTypingUser(payload.comment.author_id);
          }
          return;
        }

        if (payload.type === "comment_deleted" && payload.comment_id) {
          setComments((prev) => prev.filter((item) => item.id !== payload.comment_id));
          return;
        }

        if (
          payload.type === "typing" &&
          payload.user_id &&
          payload.user_id !== currentUser?.id
        ) {
          const userId = payload.user_id;
          const name = payload.name || "A teammate";
          setTypingUsers((prev) => {
            if (prev.some((item) => item.userId === userId)) return prev;
            return [...prev, { userId, name }];
          });
          const prevTimer = typingTimersRef.current.get(userId);
          if (prevTimer) window.clearTimeout(prevTimer);
          const timer = window.setTimeout(() => clearTypingUser(userId), 2500);
          typingTimersRef.current.set(userId, timer);
          return;
        }

        if (payload.type === "error" && payload.detail) {
          setError(String(payload.detail));
        }
      };

      ws.onerror = () => {
        if (!unmounted) setWsState("offline");
      };

      ws.onclose = () => {
        if (socketRef.current === ws) {
          socketRef.current = null;
        }
        if (unmounted) return;
        setWsState("offline");
        setOnlineCount(0);
        retryAttempt += 1;
        const delayMs = Math.min(15000, 1000 * 2 ** Math.min(retryAttempt, 4));
        reconnectTimer = window.setTimeout(connect, delayMs);
      };
    }

    connect();
    const timersMap = typingTimersRef.current;

    return () => {
      unmounted = true;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      for (const timer of timersMap.values()) {
        window.clearTimeout(timer);
      }
      timersMap.clear();
      setTypingUsers([]);
      const active = socketRef.current;
      socketRef.current = null;
      if (active && active.readyState < 2) {
        active.close();
      }
    };
  }, [analysis?.id, currentUser?.id, clearTypingUser]);

  useEffect(() => {
    if (
      comments.length > 0 &&
      typeof listEndRef.current?.scrollIntoView === "function"
    ) {
      try {
        listEndRef.current.scrollIntoView({ behavior: "smooth", block: "nearest" });
      } catch {
        // Ignore jsdom scrollIntoView limitations.
      }
    }
  }, [comments.length]);

  function handleInputChange(event) {
    const nextValue = event.target.value;
    setBody(nextValue);
    const ws = socketRef.current;
    const now = Date.now();
    if (
      nextValue.trim() &&
      ws &&
      ws.readyState === WebSocket.OPEN &&
      now - lastTypingSentRef.current > 1500
    ) {
      lastTypingSentRef.current = now;
      try {
        ws.send(JSON.stringify({ type: "typing" }));
      } catch {
        // Ignore transient send errors.
      }
    }
  }

  async function handlePost(event) {
    event.preventDefault();
    const cleaned = body.trim();
    if (!cleaned) return;
    setPosting(true);
    setError(null);

    const ws = socketRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify({ type: "comment", body: cleaned }));
        setBody("");
        setPosting(false);
        return;
      } catch {
        // Fall back to REST API if sending over WebSocket fails.
      }
    }

    try {
      const created = await postAnalysisComment(analysis.id, cleaned);
      setComments((prev) => upsertComment(prev, created));
      setBody("");
    } catch (err) {
      setError(getErrorMessage(err, "Unable to post comment."));
    } finally {
      setPosting(false);
    }
  }

  async function handleDelete(commentId) {
    setError(null);
    const ws = socketRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify({ type: "delete", comment_id: commentId }));
        return;
      } catch {
        // Fall back to REST API if sending over WebSocket fails.
      }
    }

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

  const typingText =
    typingUsers.length === 1
      ? `${typingUsers[0].name} is typing...`
      : typingUsers.length > 1
        ? `${typingUsers.map((u) => u.name).join(", ")} are typing...`
        : null;

  return (
    <section className="card comments-panel" aria-label="Approval gate comments">
      <div className="observability-header">
        <div>
          <div className="comments-header-title">
            <h3>Live Team Discussion ({comments.length})</h3>
            <span
              className={`ws-status-pill ${
                wsState === "live"
                  ? "ws-status-pill--live"
                  : wsState === "connecting"
                    ? "ws-status-pill--connecting"
                    : ""
              }`}
              role="status"
            >
              <span className="ws-dot" aria-hidden="true" />
              {wsState === "live"
                ? `Live chat${onlineCount > 0 ? ` · ${onlineCount} online` : ""}`
                : wsState === "connecting"
                  ? "Connecting..."
                  : "Reconnecting..."}
            </span>
          </div>
          <p className="muted-text">
            Chat with teammates in real time before approving or rejecting this plan.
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
        <ul className="comments-list" aria-live="polite">
          {comments.map((comment) => {
            const isOwn = Boolean(currentUser && comment.author_id === currentUser.id);
            const canDelete = isOwn || isOwner;
            return (
              <li
                key={comment.id}
                className={`comment-item ${isOwn ? "comment-item--own" : ""}`}
              >
                <div className="comment-head">
                  <div className="comment-author">
                    <strong>{isOwn ? "You" : comment.author_name}</strong>
                    <span className={`badge badge--${comment.author_role}`}>
                      {comment.author_role}
                    </span>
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
          <li ref={listEndRef} aria-hidden="true" />
        </ul>
      )}

      {typingText && (
        <p className="typing-indicator" role="status" aria-live="polite">
          {typingText}
        </p>
      )}

      <form className="inline-add comment-form" onSubmit={handlePost}>
        <input
          type="text"
          aria-label="Add approval comment"
          placeholder="Message your team about this analysis..."
          value={body}
          onChange={handleInputChange}
          disabled={posting}
        />
        <button
          type="submit"
          className="btn-primary btn-sm"
          disabled={posting || !body.trim()}
        >
          {posting ? "Sending..." : "Post Comment"}
        </button>
      </form>
    </section>
  );
}
