import { useAuth } from "../../context/AuthContext";
import { Link } from "../../router/Router";
import "./LandingPage.css";

const QUICK_STEPS = [
  { num: 1, title: "Enter product", note: "Add price range & 1–5 regions." },
  { num: 2, title: "Add files", note: "Optional internal PDFs or CSVs." },
  { num: 3, title: "Live research", note: "Real web sources & progress." },
  { num: 4, title: "Compare scores", note: "Adjust weights & test prices." },
  { num: 5, title: "Review & decide", note: "Comment, share, and approve." },
];

const CAPABILITIES = [
  {
    title: "Live Web Research",
    description:
      "Fetches fresh articles and sources for any country or region you type — from major markets to emerging ones.",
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
        <circle cx="12" cy="12" r="10" />
        <path d="M2 12h20" />
        <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10Z" />
      </svg>
    ),
  },
  {
    title: "Your Own Documents",
    description:
      "Upload private PDF, CSV, TXT, or Markdown files so reports factor in your real sales data, pricing, and notes.",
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
        <path d="M16 13H8" />
        <path d="M16 17H8" />
      </svg>
    ),
  },
  {
    title: "Custom Priority Sliders",
    description:
      "Weight demand, competition, local rules, and sales channels to match your strategy — rankings update instantly.",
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
        <line x1="4" x2="20" y1="6" y2="6" />
        <line x1="4" x2="20" y1="12" y2="12" />
        <line x1="4" x2="20" y1="18" y2="18" />
        <circle cx="9" cy="6" r="2" fill="currentColor" />
        <circle cx="15" cy="12" r="2" fill="currentColor" />
        <circle cx="11" cy="18" r="2" fill="currentColor" />
      </svg>
    ),
  },
  {
    title: "Price-Range Testing",
    description:
      "Simulate how moving from budget to premium or enterprise affects each region before committing a launch price.",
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
        <line x1="12" x2="12" y1="2" y2="22" />
        <path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
      </svg>
    ),
  },
  {
    title: "Side-by-Side Run Comparison",
    description:
      "Compare two saved analyses to spot score changes, ranking shifts, and how your strategy evolved over time.",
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
        <rect width="7" height="16" x="3" y="4" rx="1" />
        <rect width="7" height="16" x="14" y="4" rx="1" />
      </svg>
    ),
  },
  {
    title: "Export & Shareable Links",
    description:
      "Download clean CSV, HTML, or PDF reports, or send expiring read-only links to managers and partners.",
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
        <path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8" />
        <polyline points="16 6 12 2 8 6" />
        <line x1="12" x2="12" y1="2" y2="15" />
      </svg>
    ),
  },
];

const COMPARISONS = [
  {
    before: "Days spent juggling browser tabs and spreadsheets",
    after: "Structured multi-region research organized in one workspace",
  },
  {
    before: "Confident-sounding answers with no proof behind them",
    after: "Every claim tied to real sources, with missing info flagged clearly",
  },
  {
    before: "Scattered approval threads over chat and email",
    after: "Role-based team reviews, comments, and final sign-off in one place",
  },
];

const AUDIENCES = [
  {
    title: "Founders & Product Teams",
    description:
      "Pick your next launch market with confidence instead of guessing where to spend budget first.",
  },
  {
    title: "Strategy & Market Analysts",
    description:
      "Combine public web research with internal files, test price changes, and compare revisions cleanly.",
  },
  {
    title: "Leaders & Stakeholders",
    description:
      "Review concise cited reports, ask questions in comments, and approve or request updates quickly.",
  },
];

const FAQS = [
  {
    q: "Do I need any technical skills to use Terravyn?",
    a: "No. Just enter your product, price range, target customers, and up to 5 regions. Everything runs through plain-English screens, visual scores, and clickable sources.",
  },
  {
    q: "Where does the research come from?",
    a: "Terravyn searches the live web for every region you enter, reads relevant pages, and optionally checks private documents you upload. If reliable evidence is missing, it flags the gap instead of guessing.",
  },
  {
    q: "Are my uploaded documents and analyses private?",
    a: "Yes. Every file, report, and comment stays private to your account unless you explicitly share an analysis with a team workspace or create an expiring read-only link. You can also export or delete your data anytime from Settings.",
  },
  {
    q: "Can my whole team review and approve reports together?",
    a: "Yes. Create a team workspace and assign roles — owners manage everything, approvers can approve or reject plans, and viewers can read and leave comments.",
  },
];

export function LandingPage() {
  const { user } = useAuth();

  return (
    <div className="landing-page">
      <section className="card landing-hero" aria-label="Product overview">
        <div className="landing-hero-copy">
          <span className="eyebrow">Plan Your Next Market Launch</span>
          <h1 className="landing-hero-title">
            Know which market to launch in next — backed by real sources.
          </h1>
          <p className="muted-text landing-hero-subtitle">
            Compare countries and regions across demand, competition, local rules, and
            sales channels. Every report links to real evidence and waits for your
            team&apos;s sign-off.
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
            <Link to="/how-it-works" className="btn-secondary">
              How It Works
            </Link>
          </div>

          <div className="landing-hero-trust" aria-label="Key highlights">
            <span>✓ Live web sources</span>
            <span>✓ Private file uploads</span>
            <span>✓ Team approvals &amp; roles</span>
          </div>
        </div>

        <div className="landing-feature-card">
          <p className="landing-feature-card-title">What you get in every report</p>
          <ul className="landing-features">
            <li>
              <strong>Clear 0–100 rankings</strong>
              <span>See which region leads and adjust priorities with sliders.</span>
            </li>
            <li>
              <strong>Verified sources &amp; gaps</strong>
              <span>Every claim links to real proof; missing info is flagged.</span>
            </li>
            <li>
              <strong>Team review &amp; approval</strong>
              <span>Comment, share read-only links, and approve before investing.</span>
            </li>
          </ul>
        </div>
      </section>

      <section className="card" aria-label="Quick steps to use Terravyn">
        <div className="landing-strip-head">
          <h2>How Terravyn works in 5 quick steps</h2>
          <Link to="/how-it-works" className="btn-secondary btn-sm">
            See Detailed Visual Guide →
          </Link>
        </div>

        <ol className="landing-strip">
          {QUICK_STEPS.map((step) => (
            <li key={step.num} className="landing-strip-item">
              <span className="landing-strip-num">{step.num}</span>
              <strong>{step.title}</strong>
              <span>{step.note}</span>
            </li>
          ))}
        </ol>
      </section>

      <section className="card" aria-label="Key capabilities">
        <div className="landing-section-head">
          <div>
            <span className="eyebrow">Everything In One Place</span>
            <h2>Built to take you from question to confident decision</h2>
          </div>
        </div>

        <div className="capabilities-grid">
          {CAPABILITIES.map((item) => (
            <div key={item.title} className="capability-card">
              <span className="capability-icon">{item.icon}</span>
              <h3>{item.title}</h3>
              <p>{item.description}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="card" aria-label="Why teams switch to Terravyn">
        <div className="landing-section-head">
          <div>
            <span className="eyebrow">Why Terravyn</span>
            <h2>A better way than guesswork or messy spreadsheets</h2>
          </div>
        </div>

        <div className="compare-strip-grid">
          {COMPARISONS.map((row) => (
            <div key={row.after} className="compare-strip-card">
              <span className="compare-strip-before">{row.before}</span>
              <span className="compare-strip-after">{row.after}</span>
            </div>
          ))}
        </div>
      </section>

      <section className="card" aria-label="Who uses Terravyn">
        <div className="landing-section-head">
          <div>
            <span className="eyebrow">Who It&apos;s For</span>
            <h2>Designed for teams making real launch decisions</h2>
          </div>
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

      <section className="card" aria-label="Frequently asked questions">
        <div className="landing-section-head">
          <div>
            <span className="eyebrow">FAQ</span>
            <h2>Common questions</h2>
          </div>
        </div>

        <div className="faq-list">
          {FAQS.map((item) => (
            <details key={item.q} className="faq-item">
              <summary>{item.q}</summary>
              <p>{item.a}</p>
            </details>
          ))}
        </div>
      </section>

      <section className="card landing-cta-band" aria-label="Get started">
        <div>
          <h2>Ready to pick your next market?</h2>
          <p className="muted-text">
            {user
              ? "Jump straight into a new multi-region comparison."
              : "Create a free account and start your first real market comparison today."}
          </p>
        </div>
        <div className="page-header-actions">
          {user ? (
            <>
              <Link to="/new" className="btn-primary">
                + New Analysis
              </Link>
              <Link to="/dashboard" className="btn-secondary">
                Go to Dashboard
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

export default LandingPage;
