import { Component } from "react";

import { captureClientException } from "../../observability";
import "./ErrorBoundary.css";

export class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
    this.handleReset = this.handleReset.bind(this);
    this.handleReload = this.handleReload.bind(this);
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, info) {
    captureClientException(error, {
      componentStack: info?.componentStack ?? "",
    });
  }

  handleReset() {
    this.setState({ hasError: false, error: null });
    if (typeof this.props.onReset === "function") {
      this.props.onReset();
    }
  }

  handleReload() {
    if (typeof window !== "undefined") {
      window.location.reload();
    }
  }

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    const message =
      this.state.error?.message ||
      "An unexpected error occurred while rendering this view.";

    return (
      <main className="error-boundary-shell">
        <section className="card error-page-card" role="alert">
          <span className="error-page-code">500</span>
          <h1>Something went wrong</h1>
          <p className="muted-text">
            Terravyn encountered an unexpected interface error. Your saved analyses on
            the server are unaffected.
          </p>
          <p className="error-page-detail">{message}</p>
          <div className="error-page-actions">
            <button type="button" className="btn-primary" onClick={this.handleReset}>
              Try Again
            </button>
            <button type="button" className="btn-secondary" onClick={this.handleReload}>
              Reload Page
            </button>
          </div>
        </section>
      </main>
    );
  }
}

export default ErrorBoundary;
