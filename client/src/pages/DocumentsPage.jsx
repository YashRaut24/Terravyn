import { useState } from "react";

import { PrivateDocsPanel } from "../components/PrivateDocsPanel";
import { Link } from "../router/Router";
import "./DocumentsPage.css";

export function DocumentsPage() {
  const [selectedDocIds, setSelectedDocIds] = useState([]);

  return (
    <div className="documents-page">
      <div className="page-header">
        <div>
          <h1>Private Evidence Library (RAG)</h1>
          <p className="muted-text">
            Upload internal PDF, CSV, TXT, or Markdown documents and test retrieval
            chunks before attaching them to any analysis run.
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
