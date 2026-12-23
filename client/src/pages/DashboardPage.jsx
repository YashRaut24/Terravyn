import { OnboardingChecklist } from "../components/OnboardingChecklist";
import { useAuth } from "../context/AuthContext";
import { Link, buildAnalysisPath, useRouter } from "../router/Router";
import "./DashboardPage.css";

export function DashboardPage({
  analyses = [],
  totalCount = null,
  loading = false,
  onboardingDismissed = false,
  onUseTemplate,
  onDismissOnboarding,
}) {
  const { user } = useAuth();
  const { navigate } = useRouter();

  const total = typeof totalCount === "number" ? totalCount : analyses.length;
  const awaitingCount = analyses.filter((a) => a.status === "awaiting_approval").length;
  const approvedCount = analyses.filter((a) => a.status === "approved").length;
  const runningCount = analyses.filter(
    (a) => a.status === "pending" || a.status === "running"
  ).length;

  function handleTemplateClick(template) {
    onUseTemplate?.(template);
    navigate("/new");
  }

  return (
    <div className="dashboard-page">
      <div className="page-header">
        <div>
          <h1>Welcome back{user?.name ? `, ${user.name}` : ""}</h1>
          <p className="muted-text">
            Overview of your market-entry research runs, approvals, and workspace tools.
          </p>
        </div>
        <div className="page-header-actions">
          <Link to="/new" className="btn-primary">
            + New Analysis
          </Link>
        </div>
      </div>

      <div className="dashboard-kpi-grid" aria-label="Analysis summary metrics">
        <div className="metric-box">
          <span className="metric-label">Total Analyses</span>
          <strong className="dashboard-kpi-value">{total}</strong>
        </div>
        <div className="metric-box">
          <span className="metric-label">Awaiting Approval</span>
          <strong className="dashboard-kpi-value">{awaitingCount}</strong>
        </div>
        <div className="metric-box">
          <span className="metric-label">Approved Plans</span>
          <strong className="dashboard-kpi-value">{approvedCount}</strong>
        </div>
        <div className="metric-box">
          <span className="metric-label">Active Runs</span>
          <strong className="dashboard-kpi-value">{runningCount}</strong>
        </div>
      </div>

      {!loading && analyses.length === 0 && !onboardingDismissed && (
        <OnboardingChecklist
          onUseTemplate={handleTemplateClick}
          onDismiss={onDismissOnboarding}
        />
      )}

      <div className="dashboard-quick-grid" aria-label="Quick actions">
        <Link to="/new" className="quick-action-card">
          <strong>Launch Analysis</strong>
          <span>Research up to 5 regions with live web search and scoring.</span>
        </Link>
        <Link to="/documents" className="quick-action-card">
          <strong>Your Documents</strong>
          <span>
            Upload sales sheets, pricing PDFs, or notes to use in your reports.
          </span>
        </Link>
        <Link to="/compare" className="quick-action-card">
          <strong>Compare Runs</strong>
          <span>Diff v1 vs v2 scores, rankings, and pricing outcomes.</span>
        </Link>
        <Link to="/workspaces" className="quick-action-card">
          <strong>Team Workspaces</strong>
          <span>Invite approvers or viewers and collaborate on reviews.</span>
        </Link>
      </div>

      <section className="card" aria-label="Recent analyses">
        <div className="dashboard-recent-header">
          <h2>Recent Analyses</h2>
          <Link to="/history" className="btn-secondary btn-sm">
            View All History
          </Link>
        </div>

        {loading && analyses.length === 0 ? (
          <div className="state-banner state-banner--loading" role="status">
            <span className="spinner" aria-hidden="true" />
            <span>Loading your recent analyses...</span>
          </div>
        ) : analyses.length === 0 ? (
          <div className="empty-state-row">
            <p className="empty-state">
              No analyses recorded yet. Start your first multi-region run to see results
              here.
            </p>
            <Link to="/new" className="btn-primary btn-sm">
              Start First Analysis
            </Link>
          </div>
        ) : (
          <ul className="analysis-list">
            {analyses.slice(0, 6).map((item) => (
              <li key={item.id} className="analysis-list-item">
                <Link to={buildAnalysisPath(item.id)} className="analysis-list-button">
                  <div>
                    <strong>{item.product}</strong>
                    <span className="analysis-meta">
                      {item.price_band} · {item.target_customer} ·{" "}
                      {item.regions.join(", ")}
                    </span>
                  </div>
                  <span className={`badge badge--${item.status}`}>{item.status}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

export default DashboardPage;
