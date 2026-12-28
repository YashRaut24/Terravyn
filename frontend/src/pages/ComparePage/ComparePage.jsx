import { CompareAnalysesView } from "../../components/CompareAnalysesView/CompareAnalysesView";
import { Link, useRouter } from "../../router/Router";
import "./ComparePage.css";

export function ComparePage({ analyses = [] }) {
  const { searchParams, navigate } = useRouter();
  const initialLeftId = searchParams.get("left") || analyses[1]?.id || null;
  const initialRightId = searchParams.get("right") || analyses[0]?.id || null;

  return (
    <div className="compare-page">
      <div className="page-header">
        <div>
          <h1>Compare Two Analyses</h1>
          <p className="muted-text">
            Inspect score deltas, ranking shifts, price-band changes, and topic-by-topic
            diffs between any two runs.
          </p>
        </div>
        <div className="page-header-actions">
          <Link to="/history" className="btn-secondary btn-sm">
            ← Back to History
          </Link>
        </div>
      </div>

      {analyses.length < 2 ? (
        <section className="card">
          <p className="empty-state">
            You need at least two saved analyses to compare runs side by side.
          </p>
          <div className="form-actions">
            <Link to="/new" className="btn-primary btn-sm">
              Launch Another Analysis
            </Link>
          </div>
        </section>
      ) : (
        <CompareAnalysesView
          analyses={analyses}
          initialLeftId={initialLeftId}
          initialRightId={initialRightId}
          onClose={() => navigate("/history")}
        />
      )}
    </div>
  );
}

export default ComparePage;
