import { AnalysisForm } from "../../components/AnalysisForm/AnalysisForm";
import { Link } from "../../router/Router";
import "./NewAnalysisPage.css";

export function NewAnalysisPage({ onCreated }) {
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
            Manage Documents
          </Link>
          <Link to="/dashboard" className="btn-secondary btn-sm">
            ← Back to Dashboard
          </Link>
        </div>
      </div>

      <AnalysisForm onCreated={onCreated} />
    </div>
  );
}

export default NewAnalysisPage;
