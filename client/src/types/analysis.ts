export type Topic = "demand" | "competitors" | "regulations" | "distribution";
export type Confidence = "low" | "medium" | "high";
export type TraceKind = "plan" | "action" | "observation" | "decision";
export type AnalysisStatus =
  | "pending"
  | "running"
  | "awaiting_approval"
  | "approved"
  | "failed";

export interface Finding {
  id: string;
  region: string;
  topic: Topic;
  claim: string;
  evidence: string;
  source_url: string | null;
  confidence: Confidence;
  observed_at: string;
}

export interface ResearchQuestion {
  topic: Topic;
  question: string;
}

export interface AgentState {
  region: string;
  status: "planning" | "researching" | "completed" | "failed";
  findings: Finding[];
  open_gaps: string[];
  tool_calls: number;
  questions: ResearchQuestion[];
  current_question_index: number;
}

export interface TopicScore {
  topic: Topic;
  score: number;
  weight: number;
  weighted_score: number;
  rationale: string;
  finding_ids: string[];
}

export interface RegionScore {
  region: string;
  overall_score: number;
  summary: string;
  topic_scores: Record<Topic, TopicScore>;
  cited_finding_ids: string[];
  open_gaps: string[];
  scored_at: string;
}

export interface ReportClaim {
  statement: string;
  finding_id: string;
  confidence: Confidence;
}

export interface RegionEntryPlan {
  region: string;
  rank: number;
  overall_score: number;
  recommendation: string;
  claims: ReportClaim[];
  open_gaps: string[];
  next_steps: string[];
}

export interface MarketEntryPlan {
  executive_summary: string;
  recommended_region: string | null;
  key_claims: ReportClaim[];
  region_plans: RegionEntryPlan[];
  markdown: string;
  generated_at: string;
}

export interface RegionComparisonRow {
  region: string;
  rank: number;
  status: "planning" | "researching" | "completed" | "failed";
  overall_score: number;
  topic_scores: Record<Topic, number>;
  finding_count: number;
  open_gap_count: number;
  cited_finding_ids: string[];
}

export interface TopicLeader {
  topic: Topic;
  leader_region: string | null;
  top_score: number;
  runner_up_region: string | null;
  margin: number;
}

export interface RegionComparison {
  regions: RegionComparisonRow[];
  recommended_region: string | null;
  runner_up_region: string | null;
  score_spread: number;
  leader_margin: number;
  topic_leaders: Record<Topic, TopicLeader>;
  markdown_table: string;
  compared_at: string;
}

export interface TraceEvent {
  id: string;
  seq: number;
  kind: TraceKind;
  stage: string;
  region: string | null;
  topic: Topic | null;
  summary: string;
  details: Record<string, unknown>;
  timestamp: string;
}

export interface Analysis {
  id: string;
  product: string;
  price_band: string;
  target_customer: string;
  regions: string[];
  status: AnalysisStatus;
  agent_states: Record<string, AgentState>;
  region_scores: Record<string, RegionScore>;
  comparison: RegionComparison | null;
  report: MarketEntryPlan | null;
  trace: TraceEvent[];
  error: string | null;
  approval_note: string | null;
  approved_region: string | null;
  approved_at: string | null;
  created_at: string;
}

export interface CreateAnalysisRequest {
  product: string;
  price_band: string;
  target_customer: string;
  regions: string[];
}

export interface ApproveAnalysisRequest {
  note?: string | null;
  approved_region?: string | null;
}
