import { useState } from "react";

import { PrivateDocsPanel } from "../../components/PrivateDocsPanel/PrivateDocsPanel";
import { Link } from "../../router/Router";
import "./DocumentsPage.css";

export function DocumentsPage() {
  const [selectedDocIds, setSelectedDocIds] = useState([]);

  return (
    <div className="documents-page">
      <div className="page-header">
        <div>
          <h1>Your Company Documents</h1>
          <p className="muted-text">
            Upload private PDF, CSV, TXT, or Markdown files and preview matching
            sections before attaching them to any research run.
          </p>
        </div>
        <div className="page-header-actions">
          <Link to="/new" className="btn-primary btn-sm">
            + Use in New Analysis
          </Link>
        </div>
      </div>

      <section
        className="card documents-page-card"
        aria-label="Manage private documents"
      >
        <PrivateDocsPanel
          selectedDocIds={selectedDocIds}
          onChangeSelected={setSelectedDocIds}
          defaultOpen
        />
      </section>
    </div>
  );
}

export default DocumentsPage;
