function weighted(score, weight) {
  return Number((score * weight).toFixed(2));
}

function buildScore(region, summary, scores, findingIdsByTopic, openGaps = []) {
  const weights = {
    demand: 0.35,
    competitors: 0.25,
    regulations: 0.2,
    distribution: 0.2,
  };
  const topicScores = {};
  let overall = 0;
  const cited = [];
  for (const [topic, weight] of Object.entries(weights)) {
    const { score, rationale } = scores[topic];
    const ws = weighted(score, weight);
    overall += ws;
    const fids = findingIdsByTopic[topic] ?? [];
    cited.push(...fids);
    topicScores[topic] = {
      topic,
      score,
      weight,
      weighted_score: ws,
      rationale,
      finding_ids: fids,
    };
  }
  return {
    region,
    overall_score: Number(overall.toFixed(2)),
    summary,
    topic_scores: topicScores,
    cited_finding_ids: Array.from(new Set(cited)),
    open_gaps: openGaps,
  };
}

function buildComparison(regionOrder, regionScores, agentStates) {
  const sorted = [...regionOrder].sort(
    (a, b) => regionScores[b].overall_score - regionScores[a].overall_score
  );
  const rows = sorted.map((region, idx) => {
    const rs = regionScores[region];
    const state = agentStates[region];
    return {
      region,
      rank: idx + 1,
      status: state.status,
      overall_score: rs.overall_score,
      topic_scores: {
        demand: rs.topic_scores.demand.score,
        competitors: rs.topic_scores.competitors.score,
        regulations: rs.topic_scores.regulations.score,
        distribution: rs.topic_scores.distribution.score,
      },
      finding_count: state.findings.length,
      open_gap_count: state.open_gaps.length,
      cited_finding_ids: rs.cited_finding_ids,
    };
  });

  const topicLeaders = {};
  for (const topic of ["demand", "competitors", "regulations", "distribution"]) {
    const ranked = [...rows].sort(
      (a, b) => b.topic_scores[topic] - a.topic_scores[topic] || a.rank - b.rank
    );
    topicLeaders[topic] = {
      topic,
      leader_region: ranked[0].region,
      top_score: ranked[0].topic_scores[topic],
      runner_up_region: ranked[1]?.region ?? null,
      margin:
        ranked.length >= 2
          ? Number(
              (ranked[0].topic_scores[topic] - ranked[1].topic_scores[topic]).toFixed(2)
            )
          : 0,
    };
  }

  return {
    recommended_region: rows[0].region,
    runner_up_region: rows[1]?.region ?? null,
    leader_margin:
      rows.length >= 2
        ? Number((rows[0].overall_score - rows[1].overall_score).toFixed(2))
        : 0,
    score_spread:
      rows.length >= 2
        ? Number(
            (rows[0].overall_score - rows[rows.length - 1].overall_score).toFixed(2)
          )
        : 0,
    regions: rows,
    topic_leaders: topicLeaders,
  };
}

function makeWaterBottleDemo() {
  const agentStates = {
    "Western Europe": {
      region: "Western Europe",
      status: "completed",
      findings: [
        {
          id: "demo-wb-eu-demand",
          region: "Western Europe",
          topic: "demand",
          claim: "Strong commuter demand for durable, connected reusable bottles.",
          evidence:
            "Sample EU urban retail index highlights steady growth in premium/mid-range reusable drinkware.",
          source_url: "https://example.com/demo/eu-drinkware-demand",
          confidence: "high",
        },
        {
          id: "demo-wb-eu-reg",
          region: "Western Europe",
          topic: "regulations",
          claim: "Optional Bluetooth telemetry triggers GDPR consent checks.",
          evidence:
            "Sample compliance review notes explicit opt-in consent is required for hydration app data.",
          source_url: "https://example.com/demo/eu-gdpr-iot",
          confidence: "high",
        },
        {
          id: "demo-wb-eu-dist",
          region: "Western Europe",
          topic: "distribution",
          claim: "DTC webstores and specialty lifestyle retailers lead conversion.",
          evidence:
            "Sample channel check shows localized EU fulfillment reduces return friction.",
          source_url: "https://example.com/demo/eu-channels",
          confidence: "medium",
        },
      ],
      open_gaps: ["Verify country-specific VAT handling for direct bundles."],
    },
    "North America": {
      region: "North America",
      status: "completed",
      findings: [
        {
          id: "demo-wb-na-demand",
          region: "North America",
          topic: "demand",
          claim: "High commuter and gym adoption at the $35–$55 mid-range band.",
          evidence:
            "Sample category tracker shows repeat gifting and workplace wellness demand.",
          source_url: "https://example.com/demo/na-drinkware",
          confidence: "high",
        },
        {
          id: "demo-wb-na-comp",
          region: "North America",
          topic: "competitors",
          claim: "Crowded mid-range shelf requires clear battery-life differentiation.",
          evidence:
            "Sample SKU audit finds several established insulated brands competing on colorways.",
          source_url: "https://example.com/demo/na-competitors",
          confidence: "medium",
        },
      ],
      open_gaps: ["Confirm retail slotting fees for nationwide sporting goods chains."],
    },
    "Southeast Asia": {
      region: "Southeast Asia",
      status: "completed",
      findings: [
        {
          id: "demo-wb-sea-demand",
          region: "Southeast Asia",
          topic: "demand",
          claim: "Growing metro demand with noticeable sensitivity above $40.",
          evidence:
            "Sample marketplace review favors lower entry price tiers outside major capitals.",
          source_url: "https://example.com/demo/sea-drinkware",
          confidence: "medium",
        },
      ],
      open_gaps: ["Country-by-country RF certification lead times remain unverified."],
    },
  };

  const regionScores = {
    "Western Europe": buildScore(
      "Western Europe",
      "Leads overall on commuter demand, regulatory clarity, and DTC readiness.",
      {
        demand: { score: 88, rationale: "Strong sustainability-led commuter demand." },
        competitors: {
          score: 76,
          rationale: "Healthy whitespace in connected mid-tier.",
        },
        regulations: {
          score: 84,
          rationale: "Predictable CE/GDPR compliance checklist.",
        },
        distribution: {
          score: 88,
          rationale: "Mature EU specialty retail & DTC reach.",
        },
      },
      {
        demand: ["demo-wb-eu-demand"],
        regulations: ["demo-wb-eu-reg"],
        distribution: ["demo-wb-eu-dist"],
      },
      agentStates["Western Europe"].open_gaps
    ),
    "North America": buildScore(
      "North America",
      "Strong second market with higher competition in the mid-range tier.",
      {
        demand: { score: 82, rationale: "Broad commuter and fitness demand." },
        competitors: { score: 68, rationale: "Crowded insulated bottle incumbents." },
        regulations: {
          score: 78,
          rationale: "Standard FCC & food-contact compliance.",
        },
        distribution: {
          score: 82,
          rationale: "Fast nationwide e-commerce fulfillment.",
        },
      },
      {
        demand: ["demo-wb-na-demand"],
        competitors: ["demo-wb-na-comp"],
      },
      agentStates["North America"].open_gaps
    ),
    "Southeast Asia": buildScore(
      "Southeast Asia",
      "Attractive upside but price-sensitive with open RF approval gaps.",
      {
        demand: { score: 74, rationale: "Rising metro adoption, price-sensitive." },
        competitors: {
          score: 64,
          rationale: "Aggressive low-cost marketplace alternatives.",
        },
        regulations: { score: 56, rationale: "Fragmented national RF approvals." },
        distribution: { score: 68, rationale: "Marketplace-led regional reach." },
      },
      { demand: ["demo-wb-sea-demand"] },
      agentStates["Southeast Asia"].open_gaps
    ),
  };

  const regions = ["Western Europe", "North America", "Southeast Asia"];
  return {
    id: "demo-water-bottle",
    product: "Insulated smart water bottle",
    price_band: "mid-range",
    target_customer: "Urban commuters",
    regions,
    status: "approved",
    approved_region: "Western Europe",
    approved_at: "2026-12-15T09:30:00Z",
    approval_note: "Sample demo decision — prioritize EU launch pilot.",
    created_at: "2026-12-15T09:00:00Z",
    agent_states: agentStates,
    region_scores: regionScores,
    comparison: buildComparison(regions, regionScores, agentStates),
    report: {
      generated_at: "2026-12-15T09:12:00Z",
      recommended_region: "Western Europe",
      executive_summary:
        "Western Europe ranks first (84.20 / 100) with strong urban sustainability demand and lower mid-tier saturation than North America. North America is a viable phase-two market once battery-life positioning is proven.",
      key_claims: [
        {
          statement:
            "Western Europe shows sustained commuter demand for durable connected bottles.",
          finding_id: "demo-wb-eu-demand",
          confidence: "high",
        },
        {
          statement:
            "Optional hydration-tracking telemetry requires explicit GDPR consent flows.",
          finding_id: "demo-wb-eu-reg",
          confidence: "high",
        },
        {
          statement:
            "North America incumbents create stronger shelf pressure in the mid-range band.",
          finding_id: "demo-wb-na-comp",
          confidence: "medium",
        },
      ],
      region_plans: [
        {
          region: "Western Europe",
          rank: 1,
          overall_score: 84.2,
          recommendation: "Launch DTC pilot across UK, Germany, and Netherlands.",
          claims: [
            {
              statement: "DTC and lifestyle retailers lead initial conversion.",
              finding_id: "demo-wb-eu-dist",
              confidence: "medium",
            },
          ],
          open_gaps: agentStates["Western Europe"].open_gaps,
          next_steps: [
            "Complete GDPR opt-in UX review for companion app.",
            "Confirm country-specific VAT registration thresholds.",
          ],
        },
        {
          region: "North America",
          rank: 2,
          overall_score: 77.6,
          recommendation: "Enter as phase two with battery-life differentiation.",
          claims: [
            {
              statement: "Strong gifting and workplace wellness demand.",
              finding_id: "demo-wb-na-demand",
              confidence: "high",
            },
          ],
          open_gaps: agentStates["North America"].open_gaps,
          next_steps: ["Evaluate specialty retail pilot vs. direct marketplace."],
        },
        {
          region: "Southeast Asia",
          rank: 3,
          overall_score: 66.4,
          recommendation:
            "Defer until lower-cost SKU and RF certifications are mapped.",
          claims: [
            {
              statement: "Noticeable price sensitivity above $40 outside major hubs.",
              finding_id: "demo-wb-sea-demand",
              confidence: "medium",
            },
          ],
          open_gaps: agentStates["Southeast Asia"].open_gaps,
          next_steps: ["Validate country-level RF approval lead times."],
        },
      ],
      markdown:
        "## Market-Entry Report (Sample Demo)\n\n**Recommended Region:** Western Europe (84.20 / 100)\n\n1. **Western Europe** — 84.20\n2. **North America** — 77.60\n3. **Southeast Asia** — 66.40\n",
    },
    trace: [
      {
        id: "demo-wb-t1",
        seq: 1,
        kind: "plan",
        stage: "research_plan",
        region: null,
        topic: null,
        summary: "Planned 4 topic checks across 3 regions.",
        details: {
          regions,
          topics: ["demand", "competitors", "regulations", "distribution"],
        },
        timestamp: "2026-12-15T09:00:05Z",
      },
      {
        id: "demo-wb-t2",
        seq: 2,
        kind: "action",
        stage: "tool_call",
        region: "Western Europe",
        topic: "demand",
        summary: 'web_search("Western Europe smart reusable bottle demand")',
        details: { cached: false },
        timestamp: "2026-12-15T09:00:12Z",
      },
      {
        id: "demo-wb-t3",
        seq: 3,
        kind: "observation",
        stage: "tool_result",
        region: "Western Europe",
        topic: "demand",
        summary:
          "Wrapped external snippet in <untrusted_evidence>; recorded finding demo-wb-eu-demand.",
        details: { fenced: true, confidence: "high" },
        timestamp: "2026-12-15T09:00:19Z",
      },
      {
        id: "demo-wb-t4",
        seq: 4,
        kind: "decision",
        stage: "region_scored",
        region: "Western Europe",
        topic: null,
        summary: "Scored Western Europe: 84.20 / 100 (citations verified).",
        details: { overall_score: 84.2 },
        timestamp: "2026-12-15T09:01:02Z",
      },
    ],
  };
}

function makeColdChainDemo() {
  const agentStates = {
    "North America": {
      region: "North America",
      status: "completed",
      findings: [
        {
          id: "demo-cc-na-demand",
          region: "North America",
          topic: "demand",
          claim:
            "Biopharma and grocery logistics fleets actively modernize cold-chain monitoring.",
          evidence:
            "Sample enterprise survey notes rising investment in real-time excursion alerts.",
          source_url: "https://example.com/demo/na-cold-chain",
          confidence: "high",
        },
        {
          id: "demo-cc-na-dist",
          region: "North America",
          topic: "distribution",
          claim:
            "System integrators and fleet telematics partners accelerate enterprise rollout.",
          evidence:
            "Sample channel check confirms integrator-led RFPs shorten sales cycles.",
          source_url: "https://example.com/demo/na-integrators",
          confidence: "high",
        },
      ],
      open_gaps: [],
    },
    "Southeast Asia": {
      region: "Southeast Asia",
      status: "completed",
      findings: [
        {
          id: "demo-cc-sea-demand",
          region: "Southeast Asia",
          topic: "demand",
          claim: "Expanding refrigerated food export hubs drive initial adoption.",
          evidence:
            "Sample outlook cites multi-country warehouse expansion; exact TAM unverified.",
          source_url: "https://example.com/demo/sea-cold-chain",
          confidence: "medium",
        },
      ],
      open_gaps: ["Verify country-level enterprise TAM and telecom certifications."],
    },
  };

  const regionScores = {
    "North America": buildScore(
      "North America",
      "Ready for enterprise launch via established cold-chain integrators.",
      {
        demand: { score: 85, rationale: "Active fleet modernization budgets." },
        competitors: {
          score: 74,
          rationale: "Differentiable via automated compliance logs.",
        },
        regulations: {
          score: 82,
          rationale: "Clear FDA/FSMA traceability guidelines.",
        },
        distribution: { score: 85, rationale: "Mature B2B integrator ecosystem." },
      },
      {
        demand: ["demo-cc-na-demand"],
        distribution: ["demo-cc-na-dist"],
      }
    ),
    "Southeast Asia": buildScore(
      "Southeast Asia",
      "Strong growth tailwinds offset by fragmented telecom approvals.",
      {
        demand: { score: 76, rationale: "Export cold-storage investment growing." },
        competitors: {
          score: 66,
          rationale: "Mix of global vendors and local hardware resellers.",
        },
        regulations: {
          score: 55,
          rationale: "Per-country radio-type approvals add lead time.",
        },
        distribution: {
          score: 62,
          rationale: "Requires regional integrator partnerships.",
        },
      },
      { demand: ["demo-cc-sea-demand"] },
      agentStates["Southeast Asia"].open_gaps
    ),
  };

  const regions = ["North America", "Southeast Asia"];
  return {
    id: "demo-cold-chain",
    product: "B2B cold-chain telemetry sensor",
    price_band: "enterprise",
    target_customer: "Cold-storage logistics operators",
    regions,
    status: "approved",
    approved_region: "North America",
    approved_at: "2026-12-16T14:20:00Z",
    approval_note: "Sample demo decision — focus enterprise pilot in North America.",
    created_at: "2026-12-16T14:00:00Z",
    agent_states: agentStates,
    region_scores: regionScores,
    comparison: buildComparison(regions, regionScores, agentStates),
    report: {
      generated_at: "2026-12-16T14:15:00Z",
      recommended_region: "North America",
      executive_summary:
        "North America leads by 15.20 points due to mature integrator channels and clear traceability requirements. Southeast Asia offers secondary growth once country-level RF certification timelines are resolved.",
      key_claims: [
        {
          statement: "Enterprise fleets prioritize real-time excursion alerting.",
          finding_id: "demo-cc-na-demand",
          confidence: "high",
        },
        {
          statement: "Integrator partnerships reduce enterprise deployment cycles.",
          finding_id: "demo-cc-na-dist",
          confidence: "high",
        },
      ],
      region_plans: [
        {
          region: "North America",
          rank: 1,
          overall_score: 81.65,
          recommendation: "Co-sell with 2–3 regional cold-chain system integrators.",
          claims: [
            {
              statement: "Integrator-led RFPs speed up rollouts.",
              finding_id: "demo-cc-na-dist",
              confidence: "high",
            },
          ],
          open_gaps: [],
          next_steps: ["Package automated audit-export pilot for biopharma prospects."],
        },
        {
          region: "Southeast Asia",
          rank: 2,
          overall_score: 66.45,
          recommendation:
            "Run discovery with export warehouse operators in Singapore first.",
          claims: [
            {
              statement: "Refrigerated export hubs drive early interest.",
              finding_id: "demo-cc-sea-demand",
              confidence: "medium",
            },
          ],
          open_gaps: agentStates["Southeast Asia"].open_gaps,
          next_steps: ["Scope local telecom type-approval costs."],
        },
      ],
      markdown:
        "## Market-Entry Report (Sample Demo)\n\n**Recommended Region:** North America (81.65 / 100)\n\n1. **North America** — 81.65\n2. **Southeast Asia** — 66.45\n",
    },
    trace: [
      {
        id: "demo-cc-t1",
        seq: 1,
        kind: "plan",
        stage: "research_plan",
        region: null,
        topic: null,
        summary:
          "Planned enterprise demand, competitor, regulatory, and integrator research.",
        details: { regions },
        timestamp: "2026-12-16T14:00:08Z",
      },
      {
        id: "demo-cc-t2",
        seq: 2,
        kind: "observation",
        stage: "retry_requested",
        region: "Southeast Asia",
        topic: "demand",
        summary:
          "Initial query returned empty; retried with broader ASEAN logistics keywords.",
        details: { attempt: 2, recovered: true },
        timestamp: "2026-12-16T14:00:25Z",
      },
      {
        id: "demo-cc-t3",
        seq: 3,
        kind: "decision",
        stage: "region_scored",
        region: "North America",
        topic: null,
        summary: "Scored North America: 81.65 / 100 (citations verified).",
        details: { overall_score: 81.65 },
        timestamp: "2026-12-16T14:01:10Z",
      },
    ],
  };
}

export const DEMO_PRESETS = [
  {
    id: "demo-water-bottle",
    label: "Smart Water Bottle",
    tagline: "Consumer DTC · 3 regions",
    analysis: makeWaterBottleDemo(),
  },
  {
    id: "demo-cold-chain",
    label: "Cold-Chain IoT Sensor",
    tagline: "B2B Enterprise · 2 regions",
    analysis: makeColdChainDemo(),
  },
];
