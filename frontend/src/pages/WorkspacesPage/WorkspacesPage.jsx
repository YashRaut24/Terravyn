import { useCallback, useEffect, useState } from "react";

import {
  addWorkspaceMember,
  createWorkspace,
  getAnalysis,
  listWorkspaceAnalyses,
  listWorkspaces,
  removeWorkspaceMember,
  updateWorkspaceMemberRole,
} from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import "./WorkspacesPage.css";

export function WorkspacesPage({ onOpenAnalysis, onNotify }) {
  const [workspaces, setWorkspaces] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [sharedAnalyses, setSharedAnalyses] = useState([]);
  const [newName, setNewName] = useState("");
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("approver");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const loadWorkspaces = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const items = await listWorkspaces();
      const list = Array.isArray(items) ? items : [];
      setWorkspaces(list);
      setActiveId((prev) =>
        prev && list.some((w) => w.id === prev) ? prev : (list[0]?.id ?? null)
      );
    } catch (err) {
      setError(getErrorMessage(err, "Unable to load team workspaces."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadWorkspaces();
  }, [loadWorkspaces]);

  useEffect(() => {
    if (!activeId) {
      setSharedAnalyses([]);
      return;
    }
    let cancelled = false;
    void listWorkspaceAnalyses(activeId)
      .then((items) => {
        if (!cancelled) setSharedAnalyses(Array.isArray(items) ? items : []);
      })
      .catch(() => {
        if (!cancelled) setSharedAnalyses([]);
      });
    return () => {
      cancelled = true;
    };
  }, [activeId]);

  const activeWorkspace = workspaces.find((w) => w.id === activeId) ?? null;

  async function handleCreate(event) {
    event.preventDefault();
    const cleaned = newName.trim();
    if (cleaned.length < 2) {
      setError("Workspace name must be at least 2 characters long.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const created = await createWorkspace(cleaned);
      setWorkspaces((prev) => [created, ...prev]);
      setActiveId(created.id);
      setNewName("");
      onNotify?.(`Created workspace "${created.name}".`, "success");
    } catch (err) {
      setError(getErrorMessage(err, "Failed to create workspace."));
    } finally {
      setBusy(false);
    }
  }

  async function handleInvite(event) {
    event.preventDefault();
    if (!activeWorkspace) return;
    const cleaned = inviteEmail.trim();
    if (!cleaned || !cleaned.includes("@")) {
      setError("Enter a valid teammate email address.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const updated = await addWorkspaceMember(activeWorkspace.id, {
        email: cleaned,
        role: inviteRole,
      });
      setWorkspaces((prev) => prev.map((w) => (w.id === updated.id ? updated : w)));
      setInviteEmail("");
      onNotify?.(`Added ${cleaned} as ${inviteRole}.`, "success");
    } catch (err) {
      setError(getErrorMessage(err, "Could not add teammate to workspace."));
    } finally {
      setBusy(false);
    }
  }

  async function handleRoleChange(memberUserId, nextRole) {
    if (!activeWorkspace) return;
    setError(null);
    try {
      const updated = await updateWorkspaceMemberRole(
        activeWorkspace.id,
        memberUserId,
        nextRole
      );
      setWorkspaces((prev) => prev.map((w) => (w.id === updated.id ? updated : w)));
      onNotify?.(`Updated role to ${nextRole}.`, "info");
    } catch (err) {
      setError(getErrorMessage(err, "Failed to update role."));
    }
  }

  async function handleRemove(memberUserId) {
    if (!activeWorkspace) return;
    setError(null);
    try {
      const updated = await removeWorkspaceMember(activeWorkspace.id, memberUserId);
      setWorkspaces((prev) => prev.map((w) => (w.id === updated.id ? updated : w)));
      onNotify?.("Member removed from workspace.", "info");
    } catch (err) {
      setError(getErrorMessage(err, "Failed to remove member."));
    }
  }

  async function handleOpenShared(analysisId) {
    setError(null);
    try {
      const full = await getAnalysis(analysisId);
      onOpenAnalysis?.(full);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to open shared analysis."));
    }
  }

  return (
    <div className="workspaces-page">
      <section className="card" aria-label="Team workspaces">
        <div className="observability-header">
          <div>
            <h2>Team Workspaces</h2>
            <p className="muted-text">
              Share analyses with teammates, assign <strong>approver</strong> or{" "}
              <strong>viewer</strong> roles, and collaborate at the approval gate.
            </p>
          </div>
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={() => void loadWorkspaces()}
            disabled={loading}
          >
            Refresh
          </button>
        </div>

        <form className="inline-add workspace-create-row" onSubmit={handleCreate}>
          <input
            type="text"
            aria-label="New workspace name"
            placeholder="e.g. EU Expansion Team"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            disabled={busy}
          />
          <button type="submit" className="btn-primary" disabled={busy}>
            Create Workspace
          </button>
        </form>

        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}

        {loading ? (
          <p className="muted-text">Loading workspaces...</p>
        ) : workspaces.length === 0 ? (
          <p className="empty-state">
            No team workspaces yet. Create one above to start collaborating.
          </p>
        ) : (
          <div className="chip-row workspace-switcher" role="tablist">
            {workspaces.map((ws) => (
              <button
                key={ws.id}
                type="button"
                role="tab"
                aria-selected={ws.id === activeId}
                className={`chip ${ws.id === activeId ? "chip--selected" : ""}`}
                onClick={() => setActiveId(ws.id)}
              >
                {ws.name} ({ws.my_role})
              </button>
            ))}
          </div>
        )}
      </section>

      {activeWorkspace && (
        <>
          <section className="card" aria-label="Workspace members">
            <div className="observability-header">
              <h3>Members — {activeWorkspace.name}</h3>
              <span className="badge">Your role: {activeWorkspace.my_role}</span>
            </div>

            {activeWorkspace.my_role === "owner" && (
              <form className="workspace-invite-form" onSubmit={handleInvite}>
                <input
                  type="email"
                  aria-label="Teammate email"
                  placeholder="teammate@company.com"
                  value={inviteEmail}
                  onChange={(e) => setInviteEmail(e.target.value)}
                  disabled={busy}
                />
                <select
                  aria-label="Member role"
                  value={inviteRole}
                  onChange={(e) => setInviteRole(e.target.value)}
                  disabled={busy}
                >
                  <option value="approver">approver (can approve/reject)</option>
                  <option value="viewer">viewer (view &amp; comment)</option>
                </select>
                <button type="submit" className="btn-primary btn-sm" disabled={busy}>
                  Add Member
                </button>
              </form>
            )}

            <ul className="session-list">
              {activeWorkspace.members.map((member) => (
                <li key={member.user_id} className="session-item">
                  <div>
                    <div className="history-card-title-row">
                      <strong>{member.name}</strong>
                      <span className="badge">{member.role}</span>
                    </div>
                    <span className="muted-text">{member.email}</span>
                  </div>
                  {activeWorkspace.my_role === "owner" && member.role !== "owner" && (
                    <div className="compare-header-actions">
                      <select
                        aria-label={`Role for ${member.name}`}
                        value={member.role}
                        onChange={(e) =>
                          void handleRoleChange(member.user_id, e.target.value)
                        }
                      >
                        <option value="approver">approver</option>
                        <option value="viewer">viewer</option>
                      </select>
                      <button
                        type="button"
                        className="btn-danger btn-sm"
                        onClick={() => void handleRemove(member.user_id)}
                      >
                        Remove
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </section>

          <section className="card" aria-label="Shared workspace analyses">
            <h3>Shared Analyses ({sharedAnalyses.length})</h3>
            {sharedAnalyses.length === 0 ? (
              <p className="empty-state">
                No analyses shared here yet. Open any analysis in your Workspace and
                choose &ldquo;Share to Team&rdquo; inside the approval comments panel.
              </p>
            ) : (
              <ul className="history-list">
                {sharedAnalyses.map((item) => (
                  <li key={item.id} className="history-card">
                    <div className="history-card-main">
                      <div className="history-card-title-row">
                        <strong>{item.product}</strong>
                        <span className={`badge badge--${item.status}`}>
                          {item.status}
                        </span>
                      </div>
                      <p className="analysis-meta">
                        {item.price_band} · {item.target_customer} ·{" "}
                        {item.regions.join(", ")}
                      </p>
                    </div>
                    <button
                      type="button"
                      className="btn-primary btn-sm"
                      onClick={() => void handleOpenShared(item.id)}
                    >
                      Open Analysis
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </div>
  );
}

export default WorkspacesPage;
