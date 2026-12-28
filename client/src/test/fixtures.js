export function makeUser(overrides = {}) {
  return {
    id: "user-1",
    name: "Alex Rivera",
    email: "alex@terravyn.test",
    created_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

export function makeFinding(overrides = {}) {
  return {
    id: "f-na-demand",
    region: "North America",
    topic: "demand",
    claim: "Strong B2B buyer adoption across metro hubs.",
    evidence: "Regional adoption benchmark grew 18% YoY in 2025.",
    source_url: "https://www.example.com/na-demand",
    confidence: "high",
    ...overrides,
  };
}

export function makeRegionScore(
  region = "North America",
  score = 82.5,
  overrides = {}
) {
  const fId = `f-${region.toLowerCase().replace(/\s+/g, "-")}-demand`;
  return {
    region,
    overall_score: score,
    summary: `${region} demonstrates strong demand and channel fit.`,
    topic_scores: {
      demand: {
        topic: "demand",
        score: score + 2,
        weight: 0.35,
        weighted_score: Number(((score + 2) * 0.35).toFixed(2)),
        rationale: "High customer willingness to pay.",
        finding_ids: [fId],
      },
      competitors: {
        topic: "competitors",
        score: score - 4,
        weight: 0.25,
        weighted_score: Number(((score - 4) * 0.25).toFixed(2)),
        rationale: "Moderate competitive intensity.",
        finding_ids: [],
      },
      regulations: {
        topic: "regulations",
        score,
        weight: 0.2,
        weighted_score: Number((score * 0.2).toFixed(2)),
        rationale: "Standard labeling compliance applies.",
        finding_ids: [],
      },
      distribution: {
        topic: "distribution",
        score: score - 1,
        weight: 0.2,
        weighted_score: Number(((score - 1) * 0.2).toFixed(2)),
        rationale: "Established specialty retail partners.",
        finding_ids: [],
      },
    },
    cited_finding_ids: [fId],
    open_gaps: [],
    ...overrides,
  };
}

export function makeReport(overrides = {}) {
  return {
    generated_at: "2026-12-01T10:12:00Z",
    recommended_region: "North America",
    executive_summary:
      "North America leads on weighted readiness with validated demand and distribution.",
    key_claims: [
      {
        statement:
          "North America leads demand readiness with 18% annual adoption growth.",
        finding_id: "f-north-america-demand",
        confidence: "high",
      },
    ],
    region_plans: [
      {
        region: "North America",
        rank: 1,
        overall_score: 82.5,
        recommendation: "Launch first via regional B2B resellers.",
        claims: [
          {
            statement: "Metro hubs drive primary demand.",
            finding_id: "f-north-america-demand",
            confidence: "high",
          },
        ],
        open_gaps: ["Confirm distributor slotting fees."],
        next_steps: ["Shortlist 3 national specialty distributors."],
      },
      {
        region: "Western Europe",
        rank: 2,
        overall_score: 74.0,
        recommendation: "Enter in phase two after packaging localization.",
        claims: [
          {
            statement: "Localized compliance increases onboarding lead time.",
            finding_id: "f-western-europe-regulations",
            confidence: "medium",
          },
        ],
        open_gaps: [],
        next_steps: ["Prepare EU packaging specs."],
      },
    ],
    markdown: "# Market Entry Plan\n\nRecommended: North America",
    ...overrides,
  };
}

export function makeAnalysis(overrides = {}) {
  const naFinding = makeFinding({
    id: "f-north-america-demand",
    region: "North America",
    topic: "demand",
  });
  const weFinding = makeFinding({
    id: "f-western-europe-regulations",
    region: "Western Europe",
    topic: "regulations",
    claim: "EU packaging directives require translated safety labels.",
    evidence: "Regional trade guide notes mandatory multilingual labeling.",
    source_url: null,
    confidence: "medium",
  });

  return {
    id: "analysis-1",
    user_id: "user-1",
    product: "Insulated Bottle",
    price_band: "mid-range",
    target_customer: "Urban commuters",
    regions: ["North America", "Western Europe"],
    status: "awaiting_approval",
    created_at: "2026-12-01T10:05:00Z",
    approved_at: null,
    approved_region: null,
    approval_note: null,
    rejected_at: null,
    rejection_reason: null,
    feedback: null,
    error: null,
    agent_states: {
      "North America": {
        region: "North America",
        status: "completed",
        findings: [naFinding],
        open_gaps: [],
      },
      "Western Europe": {
        region: "Western Europe",
        status: "completed",
        findings: [weFinding],
        open_gaps: ["Verify import tariff classification."],
      },
    },
    region_scores: {
      "North America": makeRegionScore("North America", 82.5),
      "Western Europe": makeRegionScore("Western Europe", 74.0, {
        cited_finding_ids: ["f-western-europe-regulations"],
      }),
    },
    comparison: {
      recommended_region: "North America",
      runner_up_region: "Western Europe",
      leader_margin: 8.5,
      score_spread: 8.5,
      topic_leaders: {
        demand: {
          topic: "demand",
          leader_region: "North America",
          top_score: 84.5,
          runner_up_region: "Western Europe",
          margin: 8.5,
        },
        competitors: {
          topic: "competitors",
          leader_region: "North America",
          top_score: 78.5,
          runner_up_region: "Western Europe",
          margin: 8.5,
        },
        regulations: {
          topic: "regulations",
          leader_region: "North America",
          top_score: 82.5,
          runner_up_region: "Western Europe",
          margin: 8.5,
        },
        distribution: {
          topic: "distribution",
          leader_region: "North America",
          top_score: 81.5,
          runner_up_region: "Western Europe",
          margin: 8.5,
        },
      },
      regions: [
        {
          region: "North America",
          rank: 1,
          status: "completed",
          overall_score: 82.5,
          topic_scores: {
            demand: 84.5,
            competitors: 78.5,
            regulations: 82.5,
            distribution: 81.5,
          },
          finding_count: 1,
          open_gap_count: 0,
          cited_finding_ids: ["f-north-america-demand"],
        },
        {
          region: "Western Europe",
          rank: 2,
          status: "completed",
          overall_score: 74.0,
          topic_scores: {
            demand: 76.0,
            competitors: 70.0,
            regulations: 74.0,
            distribution: 73.0,
          },
          finding_count: 1,
          open_gap_count: 1,
          cited_finding_ids: ["f-western-europe-regulations"],
        },
      ],
    },
    report: makeReport(),
    trace: [
      {
        id: "t-1",
        seq: 1,
        kind: "plan",
        stage: "research_plan",
        region: null,
        topic: null,
        summary: "Planned research across 2 regions.",
        details: { regions: ["North America", "Western Europe"] },
        timestamp: "2026-12-01T10:05:10Z",
      },
      {
        id: "t-2",
        seq: 2,
        kind: "observation",
        stage: "research_finding",
        region: "North America",
        topic: "demand",
        summary: "Recorded demand signal in North America.",
        details: {},
        timestamp: "2026-12-01T10:06:00Z",
      },
    ],
    ...overrides,
  };
}
