import { useState } from "react";

import { useAuth } from "../../context/AuthContext";
import { useTheme } from "../../context/ThemeContext";
import { Link, useRouter } from "../../router/Router";
import "./Navbar.css";

function isActivePath(pathname, target) {
  if (target === "/dashboard") {
    return pathname === "/dashboard" || pathname.startsWith("/analyses/");
  }
  if (target === "/settings") {
    return (
      pathname === "/settings" ||
      pathname === "/account" ||
      pathname === "/verify-email"
    );
  }
  if (target === "/usage") {
    return pathname === "/usage" || pathname === "/observability";
  }
  if (target === "/workspaces") {
    return pathname === "/workspaces" || pathname === "/team";
  }
  return pathname === target;
}

export function Navbar({ totalAnalysesCount = null }) {
  const { user, connection, isOnline, logout, signingOut } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { pathname, navigate } = useRouter();
  const [menuOpen, setMenuOpen] = useState(false);

  const historyLabel =
    typeof totalAnalysesCount === "number"
      ? `History (${totalAnalysesCount})`
      : "History";

  const authLinks = [
    { to: "/dashboard", label: "Dashboard" },
    { to: "/new", label: "New Analysis" },
    { to: "/history", label: historyLabel },
    { to: "/compare", label: "Compare" },
    { to: "/documents", label: "Docs" },
    { to: "/workspaces", label: "Team" },
    { to: "/usage", label: "Usage" },
    { to: "/settings", label: "Settings" },
  ];

  const publicLinks = [
    { to: "/", label: "Overview" },
    { to: "/how-it-works", label: "How It Works" },
  ];

  const pillClass = !isOnline
    ? "status-pill status-pill--error"
    : connection === "connected"
      ? "status-pill status-pill--ok"
      : connection === "disconnected"
        ? "status-pill status-pill--error"
        : "status-pill";

  const statusText = !isOnline
    ? "Offline"
    : connection === "connected"
      ? "Online"
      : connection === "disconnected"
        ? "Service offline"
        : "Connecting...";

  async function handleSignOut() {
    setMenuOpen(false);
    await logout();
    navigate("/", { replace: true });
  }

  return (
    <header className="navbar">
      <div className="navbar-inner">
        <Link
          to={user ? "/dashboard" : "/"}
          className="navbar-brand"
          onClick={() => setMenuOpen(false)}
        >
          <span className="navbar-logo" aria-hidden="true">
            T
          </span>
          <span className="navbar-brand-text">
            <span className="navbar-title">Terravyn</span>
            <span className="navbar-tagline">Market-Entry Intelligence</span>
          </span>
        </Link>

        <nav className="navbar-links" aria-label="Main navigation">
          {(user ? authLinks : publicLinks).map((item) => (
            <Link
              key={item.to}
              to={item.to}
              className={`navbar-link ${
                isActivePath(pathname, item.to) ? "navbar-link--active" : ""
              }`}
              aria-current={isActivePath(pathname, item.to) ? "page" : undefined}
            >
              {item.label}
            </Link>
          ))}
        </nav>

        <div className="navbar-actions">
          <button
            type="button"
            className="theme-toggle"
            onClick={toggleTheme}
            aria-pressed={theme === "dark"}
            aria-label={
              theme === "dark" ? "Switch to light mode" : "Switch to dark mode"
            }
          >
            {theme === "dark" ? "Light" : "Dark"}
          </button>

          <span className={`${pillClass} navbar-desktop-only`}>{statusText}</span>

          {user ? (
            <>
              <Link to="/settings" className="navbar-user-chip" title={user.email}>
                {user.name}
              </Link>
              <button
                type="button"
                className="btn-secondary btn-sm navbar-desktop-only"
                onClick={() => void handleSignOut()}
                disabled={signingOut}
              >
                {signingOut ? "Signing out..." : "Sign Out"}
              </button>
            </>
          ) : (
            <div className="navbar-guest-actions navbar-desktop-only">
              <Link to="/login" className="btn-secondary btn-sm">
                Log In
              </Link>
              <Link to="/signup" className="btn-primary btn-sm">
                Sign Up
              </Link>
            </div>
          )}

          <button
            type="button"
            className="navbar-menu-btn"
            aria-expanded={menuOpen}
            aria-controls="mobile-nav-drawer"
            aria-label="Toggle navigation menu"
            onClick={() => setMenuOpen((prev) => !prev)}
          >
            {menuOpen ? "Close" : "Menu"}
          </button>
        </div>
      </div>

      {menuOpen && (
        <nav
          id="mobile-nav-drawer"
          className="navbar-mobile-drawer"
          aria-label="Mobile navigation"
        >
          {(user ? authLinks : publicLinks).map((item) => (
            <Link
              key={item.to}
              to={item.to}
              className={`navbar-link ${
                isActivePath(pathname, item.to) ? "navbar-link--active" : ""
              }`}
              onClick={() => setMenuOpen(false)}
            >
              {item.label}
            </Link>
          ))}
          {user && (
            <div className="navbar-mobile-user">
              <strong>{user.name}</strong>
              <span>{user.email}</span>
            </div>
          )}
          <div className="navbar-mobile-footer">
            <span className={pillClass}>{statusText}</span>
            {user ? (
              <button
                type="button"
                className="btn-secondary btn-sm"
                onClick={() => void handleSignOut()}
                disabled={signingOut}
              >
                {signingOut ? "Signing out..." : "Sign Out"}
              </button>
            ) : (
              <div className="navbar-mobile-auth-btns">
                <Link
                  to="/login"
                  className="btn-secondary btn-sm"
                  onClick={() => setMenuOpen(false)}
                >
                  Log In
                </Link>
                <Link
                  to="/signup"
                  className="btn-primary btn-sm"
                  onClick={() => setMenuOpen(false)}
                >
                  Sign Up
                </Link>
              </div>
            )}
          </div>
        </nav>
      )}
    </header>
  );
}
