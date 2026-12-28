"""MongoDB repositories for team workspaces, RBAC roles, and approval-gate comments."""

from datetime import UTC, datetime
from typing import Literal, cast
from uuid import uuid4

from pymongo.database import Database
from backend.models.analyses import _to_analysis_summary
from backend.config.database import (
    ANALYSES_COLLECTION,
    ANALYSIS_COMMENTS_COLLECTION,
    USERS_COLLECTION,
    WORKSPACES_COLLECTION,
)
from backend.models.schemas import (
    AnalysisComment,
    AnalysisSummary,
    UserPublic,
    WorkspaceMember,
    WorkspaceRole,
    WorkspaceSummary,
)


def _parse_dt(raw: object) -> datetime:
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=UTC) if raw.tzinfo is None else raw.astimezone(UTC)
    if isinstance(raw, str):
        try:
            parsed = datetime.fromisoformat(raw)
            return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


def _role_for_user(doc: dict[str, object], user_id: str) -> WorkspaceRole | None:
    if str(doc.get("owner_id")) == user_id:
        return "owner"
    members = doc.get("members")
    if not isinstance(members, list):
        return None
    for entry in members:
        if isinstance(entry, dict) and str(entry.get("user_id")) == user_id:
            role = entry.get("role")
            if role in {"owner", "approver", "viewer"}:
                return cast(WorkspaceRole, role)
    return None


def _to_workspace_summary(doc: dict[str, object], user_id: str) -> WorkspaceSummary | None:
    my_role = _role_for_user(doc, user_id)
    if my_role is None:
        return None
    raw_members = doc.get("members")
    members = [
        WorkspaceMember(
            user_id=str(m["user_id"]),
            name=str(m["name"]),
            email=str(m["email"]),
            role=cast(WorkspaceRole, m["role"]),
        )
        for m in (raw_members if isinstance(raw_members, list) else [])
        if isinstance(m, dict)
    ]
    return WorkspaceSummary(
        id=str(doc["id"]),
        name=str(doc["name"]),
        owner_id=str(doc["owner_id"]),
        my_role=my_role,
        members=members,
        created_at=_parse_dt(doc.get("created_at")),
    )


def create_workspace(
    db: Database,
    *,
    name: str,
    owner: UserPublic,
) -> WorkspaceSummary:
    """Create a team workspace with the creator assigned the owner role."""
    ws_id = str(uuid4())
    now = datetime.now(UTC)
    doc = {
        "id": ws_id,
        "name": name.strip(),
        "owner_id": owner.id,
        "member_ids": [owner.id],
        "members": [
            {
                "user_id": owner.id,
                "name": owner.name,
                "email": owner.email,
                "role": "owner",
            }
        ],
        "created_at": now,
    }
    db[WORKSPACES_COLLECTION].insert_one(doc)
    summary = _to_workspace_summary(doc, owner.id)
    assert summary is not None
    return summary


def list_user_workspaces(db: Database, user_id: str) -> list[WorkspaceSummary]:
    """Return every workspace where the user is the owner or a member."""
    results: list[WorkspaceSummary] = []
    for doc in db[WORKSPACES_COLLECTION].find({"member_ids": user_id}):
        summary = _to_workspace_summary(doc, user_id)
        if summary is not None:
            results.append(summary)
    results.sort(key=lambda item: item.created_at, reverse=True)
    return results


def get_workspace_role(
    db: Database,
    *,
    workspace_id: str,
    user_id: str,
) -> WorkspaceRole | None:
    """Return the user's role in a workspace, or None if not a member."""
    doc = db[WORKSPACES_COLLECTION].find_one({"id": workspace_id})
    if doc is None:
        return None
    return _role_for_user(doc, user_id)


def add_workspace_member(
    db: Database,
    *,
    workspace_id: str,
    actor_id: str,
    email: str,
    role: Literal["approver", "viewer"],
) -> WorkspaceSummary:
    """Invite an existing user by email into a workspace (owner only)."""
    ws_doc = db[WORKSPACES_COLLECTION].find_one({"id": workspace_id})
    if ws_doc is None:
        raise LookupError("Workspace not found.")
    if str(ws_doc.get("owner_id")) != actor_id:
        raise PermissionError("Only the workspace owner can invite members.")

    user_doc = db[USERS_COLLECTION].find_one({"email": email.strip().lower()})
    if user_doc is None:
        raise LookupError("No Terravyn account found for that email address.")

    target_id = str(user_doc["id"])
    members = list(ws_doc.get("members") or [])
    if any(str(m.get("user_id")) == target_id for m in members if isinstance(m, dict)):
        raise ValueError("This user is already a member of the workspace.")

    members.append(
        {
            "user_id": target_id,
            "name": str(user_doc["name"]),
            "email": str(user_doc["email"]),
            "role": role,
        }
    )
    member_ids = list(dict.fromkeys([*(ws_doc.get("member_ids") or []), target_id]))
    db[WORKSPACES_COLLECTION].update_one(
        {"id": workspace_id},
        {"$set": {"members": members, "member_ids": member_ids}},
    )
    updated = db[WORKSPACES_COLLECTION].find_one({"id": workspace_id})
    assert updated is not None
    summary = _to_workspace_summary(updated, actor_id)
    assert summary is not None
    return summary


def update_workspace_member_role(
    db: Database,
    *,
    workspace_id: str,
    actor_id: str,
    member_user_id: str,
    role: Literal["approver", "viewer"],
) -> WorkspaceSummary:
    """Change a member's role between approver and viewer (owner only)."""
    ws_doc = db[WORKSPACES_COLLECTION].find_one({"id": workspace_id})
    if ws_doc is None:
        raise LookupError("Workspace not found.")
    if str(ws_doc.get("owner_id")) != actor_id:
        raise PermissionError("Only the workspace owner can change member roles.")
    if member_user_id == actor_id:
        raise ValueError("Cannot change the owner's role.")

    found = False
    members = []
    for entry in ws_doc.get("members") or []:
        if isinstance(entry, dict) and str(entry.get("user_id")) == member_user_id:
            members.append({**entry, "role": role})
            found = True
        else:
            members.append(entry)
    if not found:
        raise LookupError("Member not found in workspace.")

    db[WORKSPACES_COLLECTION].update_one(
        {"id": workspace_id},
        {"$set": {"members": members}},
    )
    updated = db[WORKSPACES_COLLECTION].find_one({"id": workspace_id})
    assert updated is not None
    summary = _to_workspace_summary(updated, actor_id)
    assert summary is not None
    return summary


def remove_workspace_member(
    db: Database,
    *,
    workspace_id: str,
    actor_id: str,
    member_user_id: str,
) -> WorkspaceSummary:
    """Remove a member from a workspace (owner only; cannot remove owner)."""
    ws_doc = db[WORKSPACES_COLLECTION].find_one({"id": workspace_id})
    if ws_doc is None:
        raise LookupError("Workspace not found.")
    if str(ws_doc.get("owner_id")) != actor_id:
        raise PermissionError("Only the workspace owner can remove members.")
    if member_user_id == actor_id:
        raise ValueError("Cannot remove the workspace owner.")

    members = [
        m
        for m in (ws_doc.get("members") or [])
        if isinstance(m, dict) and str(m.get("user_id")) != member_user_id
    ]
    member_ids = [uid for uid in (ws_doc.get("member_ids") or []) if uid != member_user_id]
    db[WORKSPACES_COLLECTION].update_one(
        {"id": workspace_id},
        {"$set": {"members": members, "member_ids": member_ids}},
    )
    updated = db[WORKSPACES_COLLECTION].find_one({"id": workspace_id})
    assert updated is not None
    summary = _to_workspace_summary(updated, actor_id)
    assert summary is not None
    return summary


def list_workspace_analyses(
    db: Database,
    *,
    workspace_id: str,
) -> list[AnalysisSummary]:
    """List analysis summaries shared inside a workspace, newest first."""
    docs = list(db[ANALYSES_COLLECTION].find({"workspace_id": workspace_id}))
    items = [_to_analysis_summary(doc) for doc in docs]
    items.sort(key=lambda item: item.created_at, reverse=True)
    return items


def add_analysis_comment(
    db: Database,
    *,
    analysis_id: str,
    author: UserPublic,
    author_role: str,
    body: str,
) -> AnalysisComment:
    """Persist a comment on an analysis (e.g., at the approval gate)."""
    comment_id = str(uuid4())
    now = datetime.now(UTC)
    doc = {
        "id": comment_id,
        "analysis_id": analysis_id,
        "author_id": author.id,
        "author_name": author.name,
        "author_role": author_role,
        "body": body.strip(),
        "created_at": now,
    }
    db[ANALYSIS_COMMENTS_COLLECTION].insert_one(doc)
    return AnalysisComment(
        id=comment_id,
        analysis_id=analysis_id,
        author_id=author.id,
        author_name=author.name,
        author_role=author_role,
        body=body.strip(),
        created_at=now,
    )


def list_analysis_comments(db: Database, analysis_id: str) -> list[AnalysisComment]:
    """List all comments for an analysis ordered chronologically."""
    docs = list(db[ANALYSIS_COMMENTS_COLLECTION].find({"analysis_id": analysis_id}))
    items = [
        AnalysisComment(
            id=str(doc["id"]),
            analysis_id=str(doc["analysis_id"]),
            author_id=str(doc["author_id"]),
            author_name=str(doc["author_name"]),
            author_role=str(doc.get("author_role") or "member"),
            body=str(doc["body"]),
            created_at=_parse_dt(doc.get("created_at")),
        )
        for doc in docs
    ]
    items.sort(key=lambda item: item.created_at)
    return items


def delete_analysis_comment(
    db: Database,
    *,
    analysis_id: str,
    comment_id: str,
    actor_id: str,
    analysis_owner_id: str | None,
) -> bool:
    """Delete a comment if the caller is its author or the analysis owner."""
    doc = db[ANALYSIS_COMMENTS_COLLECTION].find_one(
        {"id": comment_id, "analysis_id": analysis_id}
    )
    if doc is None:
        return False
    if str(doc.get("author_id")) != actor_id and actor_id != analysis_owner_id:
        raise PermissionError("Only the comment author or analysis owner can delete this comment.")
    res = db[ANALYSIS_COMMENTS_COLLECTION].delete_one(
        {"id": comment_id, "analysis_id": analysis_id}
    )
    return int(getattr(res, "deleted_count", 0)) > 0
