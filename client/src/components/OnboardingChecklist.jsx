import "./OnboardingChecklist.css";

const STARTER_TEMPLATES = [
  {
    id: "tpl-bottle",
    title: "Smart Water Bottle",
    subtitle: "mid-range · Urban commuters",
    product: "Insulated smart water bottle",
    price_band: "mid-range",
    target_customer: "Urban commuters",
    regions: ["North America", "Western Europe"],
  },
  {
    id: "tpl-sensor",
    title: "Cold-Chain IoT Sensor",
    subtitle: "enterprise · Logistics operators",
    product: "B2B cold-chain telemetry sensor",
    price_band: "enterprise",
    target_customer: "Cold-storage logistics operators",
    regions: ["North America", "Southeast Asia"],
  },
  {
    id: "tpl-tablet",
    title: "Language Learning Tablet",
    subtitle: "premium · Adult learners",
    product: "AI-guided language learning tablet",
    price_band: "premium",
    target_customer: "Adult self-paced learners",
    regions: ["Western Europe", "North America", "Southeast Asia"],
  },
];

export function OnboardingChecklist({ onUseTemplate, onDismiss }) {
  return (
    <section className="card onboarding-card" aria-label="Getting started guide">
      <div className="onboarding-header">
        <div>
          <span className="eyebrow">First Run Guide</span>
          <h2>Launch your first market-entry analysis</h2>
          <p className="muted-text">
            Pick a starter template below to pre-fill the form, or enter your own
            product and target regions directly.
          </p>
        </div>
        {onDismiss && (
          <button type="button" className="btn-secondary btn-sm" onClick={onDismiss}>
            Hide guide
          </button>
        )}
      </div>

      <ol className="onboarding-steps">
        <li>
          <span className="onboarding-step-num">1</span>
          <span>Describe your product, price band, and customer segment.</span>
        </li>
        <li>
          <span className="onboarding-step-num">2</span>
          <span>Choose 1–5 regions to compare side by side.</span>
        </li>
        <li>
          <span className="onboarding-step-num">3</span>
          <span>
            Watch the live research trace, review citations, and approve the winner.
          </span>
        </li>
      </ol>

      <div className="onboarding-templates" role="group" aria-label="Starter templates">
        {STARTER_TEMPLATES.map((tpl) => (
          <button
            key={tpl.id}
            type="button"
            className="template-card"
            onClick={() => onUseTemplate(tpl)}
          >
            <strong>{tpl.title}</strong>
            <span className="muted-text">{tpl.subtitle}</span>
            <span className="template-card-cta">Use template →</span>
          </button>
        ))}
      </div>
    </section>
  );
}

export default OnboardingChecklist;
