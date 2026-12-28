export const TOPIC_KEYS = ["demand", "competitors", "regulations", "distribution"];

export const DEFAULT_WEIGHTS = {
  demand: 35,
  competitors: 25,
  regulations: 20,
  distribution: 20,
};

export const WEIGHT_PRESETS = [
  {
    id: "balanced",
    label: "Balanced",
    description: "Default 35 / 25 / 20 / 20",
    weights: { demand: 35, competitors: 25, regulations: 20, distribution: 20 },
  },
  {
    id: "fintech",
    label: "Regulatory-Heavy (Fintech)",
    description: "20 / 15 / 50 / 15",
    weights: { demand: 20, competitors: 15, regulations: 50, distribution: 15 },
  },
  {
    id: "cpg",
    label: "Distribution-Heavy (CPG)",
    description: "25 / 20 / 10 / 45",
    weights: { demand: 25, competitors: 20, regulations: 10, distribution: 45 },
  },
  {
    id: "saas",
    label: "Demand-Led (SaaS)",
    description: "50 / 20 / 15 / 15",
    weights: { demand: 50, competitors: 20, regulations: 15, distribution: 15 },
  },
  {
    id: "moat",
    label: "Competitive Moat",
    description: "25 / 45 / 15 / 15",
    weights: { demand: 25, competitors: 45, regulations: 15, distribution: 15 },
  },
];

export function extractInitialWeights(analysis) {
  const saved = analysis?.scoring_weights;
  if (!saved || typeof saved !== "object") {
    return { ...DEFAULT_WEIGHTS };
  }
  const normalized = normalizeWeights(saved);
  return toPercentMap(normalized);
}

export function normalizeWeights(raw) {
  const values = {};
  let total = 0;
  for (const key of TOPIC_KEYS) {
    const num = Number(raw?.[key] ?? 0);
    const safe = Number.isFinite(num) && num > 0 ? num : 0;
    values[key] = safe;
    total += safe;
  }
  if (total <= 0) {
    return {
      demand: 0.35,
      competitors: 0.25,
      regulations: 0.2,
      distribution: 0.2,
    };
  }
  return {
    demand: values.demand / total,
    competitors: values.competitors / total,
    regulations: values.regulations / total,
    distribution: values.distribution / total,
  };
}

export function toPercentMap(normalized) {
  const scaled = {};
  let sum = 0;
  for (const key of TOPIC_KEYS) {
    const rounded = Math.round((normalized[key] ?? 0) * 100);
    scaled[key] = rounded;
    sum += rounded;
  }
  const diff = 100 - sum;
  if (diff !== 0) {
    const topKey = TOPIC_KEYS.reduce((best, key) =>
      scaled[key] >= scaled[best] ? key : best
    );
    scaled[topKey] = Math.max(0, scaled[topKey] + diff);
  }
  return scaled;
}

export function weightsEqual(a, b) {
  const na = normalizeWeights(a);
  const nb = normalizeWeights(b);
  return TOPIC_KEYS.every((key) => Math.abs(na[key] - nb[key]) < 0.001);
}
