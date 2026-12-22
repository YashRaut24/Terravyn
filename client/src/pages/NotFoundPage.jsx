import "./NotFoundPage.css";

export function NotFoundPage({ pathname, onGoHome, authenticated = true }) {
  return (
    <section
      className="card error-page-card not-found-card"
      aria-label="Page not found"
    >
      <span className="error-page-code">404</span>
      <h2>Page not found</h2>
      <p className="muted-text">
        No Terravyn view exists for{" "}
        <code className="error-page-path">{pathname || "/"}</code>.
      </p>
      <div className="error-page-actions">
        <button type="button" className="btn-primary" onClick={onGoHome}>
          {authenticated ? "Back to Dashboard" : "Back to Home"}
        </button>
      </div>
    </section>
  );
}

export default NotFoundPage;
