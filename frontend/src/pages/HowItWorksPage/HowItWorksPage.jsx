import { useAuth } from "../../context/AuthContext";
import { Link } from "../../router/Router";
import "./HowItWorksPage.css";

const DETAILED_STEPS = [
  {
    num: 1,
    title: "Create your account & workspace",
    pageLabel: "Sign Up & Dashboard",
    youDo:
      "Sign up with your name, email, and password. Optionally create a team workspace under Team to collaborate with colleagues.",
    terravynDoes:
      "Keeps every analysis, document, and setting private to your account with secure session cookies and role permissions.",
    youGet:
      "A personal dashboard showing total runs, approvals waiting for you, approved plans, and quick shortcuts.",
  },
  {
    num: 2,
    title: "Upload your own documents (optional)",
    pageLabel: "Docs",
    youDo:
      "Upload PDF, CSV, TXT, or Markdown files (up to 2 MB each) such as pricing sheets, sales notes, or compliance memos, and test search keywords.",
    terravynDoes:
      "Breaks each file into searchable sections stored privately under your account so they can be checked alongside live web results.",
    youGet:
      "Reports grounded in both real-world public information and your own internal business facts.",
  },
  {
    num: 3,
    title: "Describe your product & target regions",
    pageLabel: "New Analysis",
    youDo:
      "Enter your product name, price range (budget, mid-range, premium, or enterprise), target customer, and 1–5 countries or regions. Attach any uploaded files if needed.",
    terravynDoes:
      "Builds a custom research plan covering Customer Demand, Competition, Rules & Requirements, and Ways to Sell for every region you entered.",
    youGet:
      "A live analysis page where every region is queued and tracked from start to finish.",
  },
  {
    num: 4,
    title: "Watch live research & evidence checks",
    pageLabel: "Research Progress",
    youDo:
      "Watch progress cards update automatically, filter by Plan / Search / Result / Update or region, and expand See details on any step to view sources.",
    terravynDoes:
      "Searches the live web for each region, reads returned pages safely, checks your attached files, retries weak searches, and records what is still missing.",
    youGet:
      "Full visibility into every query searched, every source reviewed, and any gaps where reliable evidence could not be found.",
  },
  {
    num: 5,
    title: "Compare scores, adjust weights & test prices",
    pageLabel: "Score Table & Price Test",
    youDo:
      "Review the 0–100 ranking table, move sliders (or choose a strategy preset) to emphasize what matters most, and test alternate price ranges before committing.",
    terravynDoes:
      "Recalculates overall rankings instantly using transparent weighted math and lets you preview how changing your price range affects scores.",
    youGet:
      "Side-by-side clarity across regions, plus the option to compare two saved runs (v1 vs v2) on the Compare page.",
  },
  {
    num: 6,
    title: "Review, share & make the final call",
    pageLabel: "Report & Approval",
    youDo:
      "Read the summary and cited links, flag inaccurate or outdated claims, leave team comments, download CSV/HTML/PDF, or share an expiring read-only link.",
    terravynDoes:
      "Pauses at awaiting approval until an authorized person decides — nothing is assumed final until your team signs off.",
    youGet:
      "An approved plan, a recorded rejection reason, or a focused feedback re-run for deeper investigation.",
  },
];

const SCORING_AREAS = [
  {
    key: "demand",
    label: "Customer Demand",
    pct: 35,
    desc: "Checks how strongly buyers in that region are looking for and adopting products like yours.",
  },
  {
    key: "competitors",
    label: "Competition",
    pct: 25,
    desc: "Looks at existing players, pricing pressure, and how crowded the market already is.",
  },
  {
    key: "regulations",
    label: "Rules & Requirements",
    pct: 20,
    desc: "Reviews local laws, approvals, safety rules, or privacy hurdles you need to clear.",
  },
  {
    key: "distribution",
    label: "Ways to Sell",
    pct: 20,
    desc: "Evaluates how practical it is to reach customers, deliver orders, or work with partners.",
  },
];

export function HowItWorksPage() {
  const { user } = useAuth();

  return (
    <div className="how-page">
      <section className="card how-hero" aria-label="How Terravyn works overview">
        <span className="eyebrow">Complete Walkthrough</span>
        <h1>How Terravyn works — what it does and how to use it</h1>
        <p className="muted-text how-hero-sub">
          Terravyn turns a tough market-launch question into a clear, step-by-step
          research workflow. Below is the exact flow from your product idea to a
          verified, team-approved launch decision.
        </p>

        <div className="how-jump-links" aria-label="Jump to section">
          <a href="#end-to-end-flow" className="btn-secondary btn-sm">
            Visual Flow
          </a>
          <a href="#step-by-step" className="btn-secondary btn-sm">
            6 Detailed Steps
          </a>
          <a href="#how-scoring-works" className="btn-secondary btn-sm">
            How Scoring Works
          </a>
          <a href="#team-roles" className="btn-secondary btn-sm">
            Team Roles
          </a>
        </div>
      </section>

      <section
        className="card"
        id="end-to-end-flow"
        aria-label="End-to-end visual flow"
      >
        <div className="how-section-head">
          <span className="eyebrow">Big Picture</span>
          <h2>End-to-End Flow Diagram</h2>
          <p className="muted-text">
            Every research run follows these four stages — no guesswork and no hidden
            steps.
          </p>
        </div>

        <div className="arch-flow">
          <div className="arch-node">
            <span className="arch-node-label">Stage 1 · Input</span>
            <h3>You define the scope</h3>
            <ul>
              <li>Product &amp; target customer</li>
              <li>Price range</li>
              <li>1–5 regions to compare</li>
              <li>Optional company files</li>
            </ul>
          </div>

          <div className="arch-node arch-node--accent">
            <span className="arch-node-label">Stage 2 · Research</span>
            <h3>Live evidence gathering</h3>
            <ul>
              <li>Creates tailored questions</li>
              <li>Searches live web sources</li>
              <li>Reads attached documents</li>
              <li>Streams progress live</li>
            </ul>
          </div>

          <div className="arch-node arch-node--accent">
            <span className="arch-node-label">Stage 3 · Analysis</span>
            <h3>Scoring &amp; source checks</h3>
            <ul>
              <li>Scores 4 business areas</li>
              <li>Links claims to sources</li>
              <li>Removes unsupported claims</li>
              <li>Lists unresolved gaps</li>
            </ul>
          </div>

          <div className="arch-node">
            <span className="arch-node-label">Stage 4 · Decision</span>
            <h3>Human review &amp; action</h3>
            <ul>
              <li>Team comments &amp; disputes</li>
              <li>Adjust weights &amp; price tests</li>
              <li>Export or share read-only link</li>
              <li>Approve, reject, or rerun</li>
            </ul>
          </div>
        </div>
      </section>

      <section className="card" id="step-by-step" aria-label="6 detailed usage steps">
        <div className="how-section-head">
          <span className="eyebrow">Step-by-Step Guide</span>
          <h2>How to use Terravyn from start to finish</h2>
          <p className="muted-text">
            Each step shows what you do, what Terravyn handles behind the scenes, and
            what you get out of it.
          </p>
        </div>

        <ol className="guide-step-list">
          {DETAILED_STEPS.map((step) => (
            <li key={step.num} className="guide-step-card">
              <div className="guide-step-header">
                <span className="guide-step-num">{step.num}</span>
                <h3>{step.title}</h3>
                <span className="guide-step-route">Screen: {step.pageLabel}</span>
              </div>

              <div className="guide-trio">
                <div className="guide-trio-box">
                  <span className="guide-trio-label">What you do</span>
                  <p>{step.youDo}</p>
                </div>
                <div className="guide-trio-box">
                  <span className="guide-trio-label">What Terravyn does</span>
                  <p>{step.terravynDoes}</p>
                </div>
                <div className="guide-trio-box">
                  <span className="guide-trio-label">What you get</span>
                  <p>{step.youGet}</p>
                </div>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className="card" id="how-scoring-works" aria-label="How scoring works">
        <div className="how-section-head">
          <span className="eyebrow">Transparent Math</span>
          <h2>How every region gets its 0–100 score</h2>
          <p className="muted-text">
            Default weights are shown below. Inside any analysis, you can drag sliders
            or pick a preset to re-rank markets instantly.
          </p>
        </div>

        <div
          className="weight-bar-visual"
          role="img"
          aria-label="Default weights: 35% Customer Demand, 25% Competition, 20% Rules and Requirements, 20% Ways to Sell"
        >
          {SCORING_AREAS.map((area) => (
            <div
              key={area.key}
              className={`weight-seg weight-seg--${area.key}`}
              style={{ width: `${area.pct}%` }}
            >
              {area.pct}% {area.label}
            </div>
          ))}
        </div>

        <div className="weight-legend-grid">
          {SCORING_AREAS.map((area) => (
            <div key={area.key} className="weight-legend-card">
              <div className="weight-legend-head">
                <span
                  className={`weight-dot weight-seg--${area.key}`}
                  aria-hidden="true"
                />
                <span>
                  {area.label} ({area.pct}%)
                </span>
              </div>
              <p>{area.desc}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="card" aria-label="Trust and safety guarantees">
        <div className="how-section-head">
          <span className="eyebrow">Built for Trust</span>
          <h2>Why you can rely on the results</h2>
        </div>

        <div className="trust-grid">
          <div className="trust-card">
            <h3>Real Sources, Not Guesses</h3>
            <p>
              Claims must point to recorded findings and links collected during the run.
              Unsupported statements are removed automatically.
            </p>
          </div>
          <div className="trust-card">
            <h3>Honest About Gaps</h3>
            <p>
              If a search comes up empty or fails, Terravyn tells you clearly under Open
              Gaps instead of filling in made-up numbers.
            </p>
          </div>
          <div className="trust-card">
            <h3>Human Approval Required</h3>
            <p>
              Every finished run pauses for your review so you can comment, adjust
              weights, rerun with feedback, or reject before acting.
            </p>
          </div>
        </div>
      </section>

      <section className="card" id="team-roles" aria-label="Team roles and permissions">
        <div className="how-section-head">
          <span className="eyebrow">Collaboration</span>
          <h2>Team Roles &amp; Permissions</h2>
          <p className="muted-text">
            When you share an analysis inside a Team workspace, each person gets the
            right level of access.
          </p>
        </div>

        <div className="roles-table-wrap">
          <table className="roles-table">
            <thead>
              <tr>
                <th>Role</th>
                <th>View &amp; Comment</th>
                <th>Save Weights</th>
                <th>Approve / Reject</th>
                <th>Rerun / Delete / Manage Team</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>
                  <span className="badge badge--owner">owner</span>
                </td>
                <td>Yes</td>
                <td>Yes</td>
                <td>Yes</td>
                <td>Yes</td>
              </tr>
              <tr>
                <td>
                  <span className="badge badge--approver">approver</span>
                </td>
                <td>Yes</td>
                <td>Yes</td>
                <td>Yes</td>
                <td>No</td>
              </tr>
              <tr>
                <td>
                  <span className="badge badge--viewer">viewer</span>
                </td>
                <td>Yes</td>
                <td>No</td>
                <td>No</td>
                <td>No</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section className="card how-cta-band" aria-label="Get started">
        <div>
          <h2>{user ? "Ready to start a live run?" : "Ready to try it for real?"}</h2>
          <p className="muted-text">
            {user
              ? "Enter your product and target regions to launch your next research run."
              : "Create your free account and run real research on your own product."}
          </p>
        </div>
        <div className="page-header-actions">
          {user ? (
            <>
              <Link to="/new" className="btn-primary">
                + New Analysis
              </Link>
              <Link to="/dashboard" className="btn-secondary">
                Back to Dashboard
              </Link>
            </>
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
        </div>
      </section>
    </div>
  );
}

export default HowItWorksPage;
