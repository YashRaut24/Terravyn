import { useRef } from "react";

import { useAuth } from "../context/AuthContext";
import { Link } from "../router/Router";
import "./LandingPage.css";

const WORKFLOW_STEPS = [
  {
    num: 1,
    title: "Enter your product",
    description:
      "Type what you sell, your price range, target customers, and up to 5 countries or regions to compare.",
    tag: "Takes under 1 minute",
    icon: (
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M12 20h9" />
        <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
      </svg>
    ),
  },
  {
    num: 2,
    title: "Add your own files",
    description:
      "Optionally upload sales sheets, pricing PDFs, or team notes so recommendations use your real business facts.",
    tag: "Optional · Private to you",
    icon: (
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" />
        <path d="M14 2v6h6" />
        <path d="M12 18v-6" />
        <path d="m9 15 3-3 3 3" />
      </svg>
    ),
  },
  {
    num: 3,
    title: "Watch the research live",
    description:
      "Terravyn researches every region step by step, lists the exact sources it finds, and flags anything still unknown.",
    tag: "Real-time progress updates",
    icon: (
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <circle cx="11" cy="11" r="8" />
        <path d="m21 21-4.3-4.3" />
      </svg>
    ),
  },
  {
    num: 4,
    title: "Compare & test prices",
    description:
      "See markets ranked 0–100, move sliders to prioritize what matters most, and preview alternate price levels.",
    tag: "Instant re-ranking",
    icon: (
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M3 3v18h18" />
        <path d="M18 17V9" />
        <path d="M13 17V5" />
        <path d="M8 17v-3" />
      </svg>
    ),
  },
  {
    num: 5,
    title: "Review, share & decide",
    description:
      "Discuss with teammates, download or share a read-only link, and approve, reject, or rerun before spending budget.",
    tag: "You make the final call",
    icon: (
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
        <path d="m9 11 3 3L22 4" />
      </svg>
    ),
  },
];

const RESEARCH_PILLARS = [
  {
    title: "Customer Demand",
    description: "Are people already looking for and buying products like yours?",
  },
  {
    title: "Competition",
    description: "Who else is selling there, and how crowded is the market?",
  },
  {
    title: "Rules & Requirements",
    description: "What local laws, approvals, or compliance steps apply?",
  },
  {
    title: "Ways to Sell",
    description: "How easy is it to reach buyers, ship orders, or find partners?",
  },
];

const AUDIENCES = [
  {
    title: "Founders & Product Leaders",
    description:
      "Quickly decide which country or region deserves your launch budget first, backed by clear proof.",
  },
  {
    title: "Strategy & Research Teams",
    description:
      "Combine web research with your own internal files, compare past runs, and test pricing changes fast.",
  },
  {
    title: "Managers & Stakeholders",
    description:
      "Review clear reports, leave comments, flag outdated facts, and approve plans from one shared link.",
  },
];

export function LandingPage() {
  const { user } = useAuth();
  const stepsRef = useRef(null);

  function scrollToSteps() {
    stepsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  return (
    <div className="landing-page">
      <section className="card landing-hero" aria-label="Product overview">
        <div className="landing-hero-copy">
          <span className="eyebrow">Plan Your Next Market Launch</span>
          <h1 className="landing-hero-title">
            Know which market to launch in next — with proof you can trust.
          </h1>
          <p className="muted-text landing-hero-subtitle">
            Terravyn helps you compare countries and regions side by side before you
            invest. It checks demand, competition, local rules, and sales channels,
            shows every source clearly, and waits for your team&apos;s approval.
          </p>

          <div className="landing-hero-actions">
            {user ? (
              <Link to="/dashboard" className="btn-primary">
                Go to Dashboard
              </Link>
            ) : (
              <>
                <Link to="/signup" className="btn-primary">
                  Get Started Free
                </Link>
                <Link to="/login" className="btn-secondary">
                  Log In
                </Link>
              </>
            )}
            <button type="button" className="btn-secondary" onClick={scrollToSteps}>
              See How It Works
            </button>
          </div>

          {!user && (
            <p className="landing-hero-note">
              Want to look around first?{" "}
              <Link to="/demo" className="landing-inline-link">
                Open a read-only sample report →
              </Link>
            </p>
          )}
        </div>

        <div className="landing-feature-card">
          <p className="landing-feature-card-title">What you get in every report</p>
          <ul className="landing-features">
            <li>
              <strong>Clear 0–100 rankings</strong>
              <span>
                See which region leads overall and adjust what matters most to your
                business.
              </span>
            </li>
            <li>
              <strong>Sources you can double-check</strong>
              <span>
                Every claim points back to real evidence — and open questions are never
                hidden.
              </span>
            </li>
            <li>
              <strong>Team review &amp; final sign-off</strong>
              <span>
                Leave comments, flag anything outdated, export reports, and approve
                before acting.
              </span>
            </li>
          </ul>
        </div>
      </section>

      <section
        className="card"
        id="how-it-works"
        aria-label="How Terravyn works"
        ref={stepsRef}
      >
        <div className="landing-section-head">
          <span className="eyebrow">Step-by-Step Guide</span>
          <h2>How to use Terravyn in 5 simple steps</h2>
          <p className="muted-text">
            No technical setup needed — just follow the flow from product idea to team
            decision.
          </p>
        </div>

        <ol className="flow-track">
          {WORKFLOW_STEPS.map((step) => (
            <li key={step.num} className="flow-step">
              <div className="flow-step-top">
                <span className="flow-step-badge">Step {step.num}</span>
                <span className="flow-step-icon">{step.icon}</span>
              </div>
              <h3>{step.title}</h3>
              <p>{step.description}</p>
              <span className="flow-step-tag">{step.tag}</span>
            </li>
          ))}
        </ol>
      </section>

      <section className="card" aria-label="What Terravyn checks">
        <div className="landing-section-head">
          <span className="eyebrow">At a Glance</span>
          <h2>How every region gets scored</h2>
          <p className="muted-text">
            Each market is reviewed across four straightforward business areas, then
            combined into one ranked score.
          </p>
        </div>

        <div className="pillars-grid">
          {RESEARCH_PILLARS.map((pillar) => (
            <div key={pillar.title} className="pillar-card">
              <h3>{pillar.title}</h3>
              <p>{pillar.description}</p>
            </div>
          ))}
        </div>

        <div className="flow-outcome-bar" aria-label="Decision summary flow">
          <span>4 Business Areas</span>
          <span className="flow-outcome-arrow" aria-hidden="true">
            →
          </span>
          <span>1 Ranked Score (0–100)</span>
          <span className="flow-outcome-arrow" aria-hidden="true">
            →
          </span>
          <span>Cited Report + Missing Gaps</span>
          <span className="flow-outcome-arrow" aria-hidden="true">
            →
          </span>
          <span>Your Approval or Feedback Rerun</span>
        </div>
      </section>

      <section className="card" aria-label="Who uses Terravyn">
        <div className="landing-section-head">
          <span className="eyebrow">Built For Teams</span>
          <h2>Who Terravyn is made for</h2>
        </div>

        <div className="audience-grid">
          {AUDIENCES.map((item) => (
            <div key={item.title} className="audience-card">
              <h3>{item.title}</h3>
              <p>{item.description}</p>
            </div>
          ))}
        </div>
      </section>

      {!user && (
        <section className="card landing-cta-band" aria-label="Get started">
          <div>
            <h2>Ready to pick your next market?</h2>
            <p className="muted-text">
              Create a free account and launch your first comparison in minutes.
            </p>
          </div>
          <div className="page-header-actions">
            <Link to="/signup" className="btn-primary">
              Create Free Account
            </Link>
            <Link to="/login" className="btn-secondary">
              Log In
            </Link>
          </div>
        </section>
      )}
    </div>
  );
}

export default LandingPage;
