"""Backward-compatible re-export shim for server.api.auth."""

from server.api.auth import login, logout, read_current_user, register, router

__all__ = ["login", "logout", "read_current_user", "register", "router"]
