import { AnalysisForm } from "../components/AnalysisForm";
import { OnboardingChecklist } from "../components/OnboardingChecklist";
import { Link } from "../router/Router";
import "./NewAnalysisPage.css";

export function NewAnalysisPage({
  prefill = null,
  showTemplates = true,
  onUseTemplate,
  onCreated,
}) {
  return (
    <div className="new-analysis-page">
      <div className="page-header">
        <div>
          <h1>New Market-Entry Analysis</h1>
          <p className="muted-text">
            Define your product, customer segment, price band, and target regions to
            launch a live research run.
          </p>
        </div>
        <div className="page-header-actions">
          <Link to="/documents" className="btn-secondary btn-sm">
            Manage Private Docs
          </Link>
          <Link to="/dashboard" className="btn-secondary btn-sm">
            ← Back to Dashboard
          </Link>
        </div>
      </div>

      {showTemplates && onUseTemplate && (
        <OnboardingChecklist onUseTemplate={onUseTemplate} />
      )}

      <AnalysisForm onCreated={onCreated} prefill={prefill} />
    </div>
  );
}

export default NewAnalysisPage;
