import "./LegalPage.css";

export function LegalPage({ doc = "terms", onBack }) {
  const isPrivacy = doc === "privacy";

  return (
    <section
      className="card legal-card"
      aria-label={isPrivacy ? "Privacy Policy" : "Terms of Service"}
    >
      <div className="section-header legal-header">
        <div>
          <h2>{isPrivacy ? "Privacy Policy" : "Terms of Service"}</h2>
          <p className="muted-text">Last updated: December 2026 · Draft template</p>
        </div>
        {onBack && (
          <button type="button" className="btn-secondary btn-sm" onClick={onBack}>
            Back
          </button>
        )}
      </div>

      {isPrivacy ? (
        <div className="legal-body">
          <h3>1. Information We Collect</h3>
          <p>
            When you create a Terravyn account, we store your name, email address,
            password hash (PBKDF2-SHA256), verification status, and the market-entry
            analyses and agent traces you create.
          </p>

          <h3>2. How We Use Data &amp; Third-Party Processors</h3>
          <p>
            Analysis prompts and public research queries are processed through
            configured AI inference and web-search providers solely to generate your
            requested reports. We do not sell your personal information.
          </p>

          <h3>3. Security &amp; Retention</h3>
          <p>
            Authentication sessions use HttpOnly cookies with server-side hashed tokens.
            Saved analyses expire automatically according to the configured retention
            policy (default 90 days) unless deleted sooner.
          </p>

          <h3>4. Your GDPR &amp; Privacy Rights</h3>
          <p>
            From the <strong>Settings</strong> page you may download a complete JSON
            export of your account data, analyses, and traces, or permanently delete
            your account and cascade-delete associated records at any time.
          </p>
        </div>
      ) : (
        <div className="legal-body">
          <h3>1. Use of Service</h3>
          <p>
            Terravyn provides AI-assisted market-entry research workflows. You are
            responsible for safeguarding your account credentials and for the legality
            of prompts submitted through your workspace.
          </p>

          <h3>2. AI-Generated Content Disclaimer</h3>
          <p>
            Generated reports, scores, and citations are decision-support materials only
            and do not constitute legal, regulatory, tax, or investment advice. Always
            verify critical compliance and market facts with authoritative sources.
          </p>

          <h3>3. Acceptable Use &amp; Rate Limits</h3>
          <p>
            Automated abuse, credential stuffing, or attempts to bypass rate limits,
            isolation boundaries, or safety guardrails may result in temporary
            throttling or account suspension.
          </p>

          <h3>4. Account Termination</h3>
          <p>
            You may stop using Terravyn and permanently delete your account at any time
            via the <strong>Settings</strong> screen.
          </p>
        </div>
      )}
    </section>
  );
}

export default LegalPage;
