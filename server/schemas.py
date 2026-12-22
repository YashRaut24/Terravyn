from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

Topic = Literal["demand", "competitors", "regulations", "distribution"]
Confidence = Literal["low", "medium", "high"]
TraceKind = Literal["plan", "action", "observation", "decision"]
AnalysisStatus = Literal[
    "pending",
    "running",
    "awaiting_approval",
    "approved",
    "rejected",
    "cancelled",
    "failed",
]
MAX_REGIONS_PER_ANALYSIS = 5


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Finding(Schema):
    id: str = Field(default_factory=lambda: str(uuid4()))
    region: str
    topic: Topic
    claim: str
    evidence: str
    source_url: str | None = None
    confidence: Confidence
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ResearchQuestion(Schema):
    topic: Topic
    question: str


class RegionPlan(Schema):
    region: str
    questions: list[ResearchQuestion] = Field(min_length=1)


class ResearchPlan(Schema):
    regions: list[RegionPlan] = Field(min_length=1)


class TopicScore(Schema):
    topic: Topic
    score: float = Field(ge=0, le=100)
    weight: float = Field(gt=0, le=1)
    weighted_score: float = Field(ge=0, le=100)
    rationale: str = Field(min_length=1)
    finding_ids: list[str] = Field(default_factory=list)


class RegionScore(Schema):
    region: str
    overall_score: float = Field(ge=0, le=100)
    summary: str = Field(min_length=1)
    topic_scores: dict[Topic, TopicScore]
    cited_finding_ids: list[str] = Field(default_factory=list)
    open_gaps: list[str] = Field(default_factory=list)
    scored_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReportClaim(Schema):
    statement: str = Field(min_length=1)
    finding_id: str = Field(min_length=1)
    confidence: Confidence


class RegionEntryPlan(Schema):
    region: str
    rank: int = Field(ge=1)
    overall_score: float = Field(ge=0, le=100)
    recommendation: str = Field(min_length=1)
    claims: list[ReportClaim] = Field(default_factory=list)
    open_gaps: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)


class MarketEntryPlan(Schema):
    executive_summary: str = Field(min_length=1)
    recommended_region: str | None = None
    key_claims: list[ReportClaim] = Field(default_factory=list)
    region_plans: list[RegionEntryPlan] = Field(min_length=1)
    markdown: str = Field(min_length=1)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RegionComparisonRow(Schema):
    region: str
    rank: int = Field(ge=1)
    status: Literal["planning", "researching", "completed", "failed"]
    overall_score: float = Field(ge=0, le=100)
    topic_scores: dict[Topic, float]
    finding_count: int = Field(ge=0)
    open_gap_count: int = Field(ge=0)
    cited_finding_ids: list[str] = Field(default_factory=list)


class TopicLeader(Schema):
    topic: Topic
    leader_region: str | None = None
    top_score: float = Field(ge=0, le=100)
    runner_up_region: str | None = None
    margin: float = Field(ge=0, le=100)


class RegionComparison(Schema):
    regions: list[RegionComparisonRow] = Field(min_length=1)
    recommended_region: str | None = None
    runner_up_region: str | None = None
    score_spread: float = Field(ge=0, le=100)
    leader_margin: float = Field(ge=0, le=100)
    topic_leaders: dict[Topic, TopicLeader]
    markdown_table: str = Field(min_length=1)
    compared_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AgentState(Schema):
    region: str
    status: Literal["planning", "researching", "completed", "failed"] = "planning"
    findings: list[Finding] = Field(default_factory=list)
    open_gaps: list[str] = Field(default_factory=list)
    tool_calls: int = Field(default=0, ge=0)
    questions: list[ResearchQuestion] = Field(default_factory=list)
    current_question_index: int = Field(default=0, ge=0)


class TraceEvent(Schema):
    id: str = Field(default_factory=lambda: str(uuid4()))
    seq: int = Field(ge=1)
    kind: TraceKind
    stage: str
    region: str | None = None
    topic: Topic | None = None
    summary: str
    details: dict[str, object] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UsageMetrics(Schema):
    llm_calls: int = Field(default=0, ge=0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    tool_calls: int = Field(default=0, ge=0)
    search_cache_hits: int = Field(default=0, ge=0)
    total_duration_ms: float = Field(default=0.0, ge=0.0)
    llm_latency_ms: float = Field(default=0.0, ge=0.0)
    stage_durations_ms: dict[str, float] = Field(default_factory=dict)
    model_usage: dict[str, dict[str, int | float]] = Field(default_factory=dict)


class ScoringWeights(Schema):
    demand: float = Field(default=0.35, ge=0.0)
    competitors: float = Field(default=0.25, ge=0.0)
    regulations: float = Field(default=0.20, ge=0.0)
    distribution: float = Field(default=0.20, ge=0.0)

    def as_normalized_dict(self) -> dict[Topic, float]:
        total = self.demand + self.competitors + self.regulations + self.distribution
        if total <= 0:
            raise ValueError("At least one scoring weight must be greater than zero.")
        return {
            "demand": self.demand / total,
            "competitors": self.competitors / total,
            "regulations": self.regulations / total,
            "distribution": self.distribution / total,
        }


class Analysis(Schema):
    id: str = Field(default_factory=lambda: str(uuid4()))
    owner_id: str | None = None
    product: str
    price_band: str
    target_customer: str
    regions: list[str] = Field(min_length=1)
    status: AnalysisStatus = "pending"
    plan: ResearchPlan | None = None
    agent_states: dict[str, AgentState] = Field(default_factory=dict)
    region_scores: dict[str, RegionScore] = Field(default_factory=dict)
    scoring_weights: ScoringWeights | None = None
    document_ids: list[str] = Field(default_factory=list)
    workspace_id: str | None = None
    comparison: RegionComparison | None = None
    report: MarketEntryPlan | None = None
    trace: list[TraceEvent] = Field(default_factory=list)
    metrics: UsageMetrics = Field(default_factory=UsageMetrics)
    error: str | None = None
    error_code: str | None = None
    feedback: str | None = None
    approval_note: str | None = None
    approved_region: str | None = None
    approved_at: datetime | None = None
    rejection_reason: str | None = None
    rejected_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AnalysisSummary(Schema):
    id: str
    owner_id: str | None = None
    product: str
    price_band: str
    target_customer: str
    regions: list[str]
    status: AnalysisStatus
    recommended_region: str | None = None
    recommended_score: float | None = None
    error: str | None = None
    error_code: str | None = None
    approved_region: str | None = None
    approved_at: datetime | None = None
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    total_duration_ms: float = 0.0
    created_at: datetime


class AnalysisListResponse(Schema):
    items: list[AnalysisSummary]
    next_cursor: str | None = None
    has_more: bool = False
    total: int = 0


class CreateAnalysisRequest(Schema):
    product: str = Field(min_length=1, max_length=200)
    price_band: str = Field(min_length=1, max_length=80)
    target_customer: str = Field(min_length=1, max_length=200)
    regions: list[str] = Field(min_length=1, max_length=MAX_REGIONS_PER_ANALYSIS)
    scoring_weights: ScoringWeights | None = None
    document_ids: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("product", "price_band", "target_customer")
    @classmethod
    def _strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank")
        return cleaned

    @field_validator("regions")
    @classmethod
    def _validate_regions(cls, regions: list[str]) -> list[str]:
        cleaned_regions: list[str] = []
        seen: set[str] = set()
        for region in regions:
            cleaned = region.strip()
            if not cleaned:
                raise ValueError("Region names must not be blank")
            if len(cleaned) > 80:
                raise ValueError("Region names must be 80 characters or fewer")
            if cleaned in seen:
                raise ValueError(f"Duplicate region: {cleaned!r}")
            seen.add(cleaned)
            cleaned_regions.append(cleaned)
        return cleaned_regions


class ApproveAnalysisRequest(Schema):
    note: str | None = None
    approved_region: str | None = None

    @field_validator("note", "approved_region")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class RejectAnalysisRequest(Schema):
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class RerunAnalysisRequest(Schema):
    feedback: str = Field(min_length=1, max_length=1000)

    @field_validator("feedback")
    @classmethod
    def _strip_feedback(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("feedback must not be blank")
        return cleaned


class WhatIfPriceRequest(Schema):
    price_band: str = Field(min_length=1, max_length=80)
    re_research: bool = True
    regenerate_report: bool = True
    save: bool = False

    @field_validator("price_band")
    @classmethod
    def _strip_price_band(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("price_band must not be blank")
        return cleaned


class WhatIfRegionResult(Schema):
    region: str
    baseline_overall_score: float = Field(ge=0, le=100)
    what_if_score: RegionScore
    score_delta: float


class WhatIfResponse(Schema):
    analysis_id: str
    baseline_price_band: str
    what_if_price_band: str
    comparison: RegionComparison
    regions: list[WhatIfRegionResult]
    report: MarketEntryPlan | None = None
    new_findings_count: int = 0
    saved: bool = False
    metrics: UsageMetrics | None = None


class ObservabilitySummary(Schema):
    total_analyses: int = 0
    completed_analyses: int = 0
    failed_analyses: int = 0
    total_llm_calls: int = 0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_tokens: int = 0
    total_estimated_cost_usd: float = 0.0
    avg_duration_ms: float = 0.0
    avg_llm_latency_ms: float = 0.0
    total_search_cache_hits: int = 0
    feedback_thumbs_up: int = 0
    feedback_thumbs_down: int = 0
    disputed_claims_count: int = 0
    disputed_inaccurate_count: int = 0
    disputed_stale_count: int = 0


class UserPublic(Schema):
    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    email: str
    email_verified: bool = False
    email_verified_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UserRecord(UserPublic):
    password_hash: str


class ActionStatusResponse(Schema):
    status: str
    message: str
    dev_token: str | None = None


class ConfirmTokenRequest(Schema):
    token: str = Field(min_length=16, max_length=256)

    @field_validator("token")
    @classmethod
    def _strip_token(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("token must not be blank")
        return cleaned


class ForgotPasswordRequest(Schema):
    email: str = Field(min_length=3, max_length=254)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class ResetPasswordRequest(Schema):
    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("token")
    @classmethod
    def _strip_token(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("token must not be blank")
        return cleaned


class DeleteAccountRequest(Schema):
    password: str = Field(min_length=1, max_length=128)


class UserDataExportResponse(Schema):
    exported_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    user: UserPublic
    analyses: list[dict[str, object]] = Field(default_factory=list)
    traces: list[dict[str, object]] = Field(default_factory=list)


class CreateShareLinkRequest(Schema):
    expires_in_hours: int = Field(default=168, ge=1, le=720)


class UpdateScoringWeightsRequest(Schema):
    weights: ScoringWeights


class UploadDocumentRequest(Schema):
    filename: str = Field(min_length=1, max_length=160)
    content_base64: str = Field(min_length=1, max_length=3_000_000)

    @field_validator("filename")
    @classmethod
    def _clean_filename(cls, value: str) -> str:
        cleaned = value.strip().replace("\\", "/").split("/")[-1]
        if not cleaned or cleaned in {".", ".."}:
            raise ValueError("Invalid filename.")
        return cleaned


class DocumentSummary(Schema):
    id: str
    filename: str
    file_type: str
    size_bytes: int
    chunk_count: int
    created_at: datetime


class DocumentSearchRequest(Schema):
    query: str = Field(min_length=1, max_length=400)
    top_k: int = Field(default=5, ge=1, le=10)
    document_ids: list[str] | None = None


class DocumentChunkResult(Schema):
    document_id: str
    filename: str
    chunk_index: int
    score: float
    content: str


class ReportFeedbackRequest(Schema):
    vote: Literal["up", "down", "clear"]
    note: str | None = Field(default=None, max_length=500)


class ClaimDisputeRequest(Schema):
    finding_id: str = Field(min_length=1, max_length=160)
    reason: Literal["inaccurate", "stale", "unsupported", "clear"]
    note: str | None = Field(default=None, max_length=500)


class ClaimDisputeRecord(Schema):
    finding_id: str
    reason: Literal["inaccurate", "stale", "unsupported"]
    note: str | None = None
    updated_at: datetime


class AnalysisFeedbackResponse(Schema):
    report_vote: Literal["up", "down"] | None = None
    claim_disputes: dict[str, ClaimDisputeRecord] = Field(default_factory=dict)


class UpdateProfileRequest(Schema):
    name: str = Field(min_length=2, max_length=100)

    @field_validator("name")
    @classmethod
    def _strip_profile_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Name must be at least 2 characters long")
        return cleaned


class ChangePasswordRequest(Schema):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class SessionSummary(Schema):
    id: str
    created_at: datetime
    expires_at: datetime
    is_current: bool = False


class QuotaBucketStatus(Schema):
    scope: str
    used: int
    limit: int
    remaining: int
    window_seconds: int


class UserQuotaResponse(Schema):
    window_seconds: int
    buckets: list[QuotaBucketStatus]


class NotificationPreferencesRequest(Schema):
    email_on_complete: bool = False
    email_on_failure: bool = False
    webhook_url: str | None = Field(default=None, max_length=2048)
    webhook_secret: str | None = Field(default=None, max_length=256)
    clear_webhook_secret: bool = False
    webhook_events: list[Literal["awaiting_approval", "failed"]] = Field(
        default_factory=lambda: ["awaiting_approval", "failed"]
    )

    @field_validator("webhook_url")
    @classmethod
    def _strip_webhook_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class NotificationPreferencesResponse(Schema):
    email_on_complete: bool = False
    email_on_failure: bool = False
    webhook_url: str | None = None
    has_webhook_secret: bool = False
    webhook_events: list[Literal["awaiting_approval", "failed"]] = Field(
        default_factory=lambda: ["awaiting_approval", "failed"]
    )


class NotificationTestResponse(Schema):
    email_sent: bool = False
    webhook_sent: bool = False
    errors: list[str] = Field(default_factory=list)


WorkspaceRole = Literal["owner", "approver", "viewer"]


class WorkspaceMember(Schema):
    user_id: str
    name: str
    email: str
    role: WorkspaceRole


class WorkspaceSummary(Schema):
    id: str
    name: str
    owner_id: str
    my_role: WorkspaceRole
    members: list[WorkspaceMember] = Field(default_factory=list)
    created_at: datetime


class CreateWorkspaceRequest(Schema):
    name: str = Field(min_length=2, max_length=100)

    @field_validator("name")
    @classmethod
    def _strip_ws_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Workspace name must be at least 2 characters long")
        return cleaned


class AddWorkspaceMemberRequest(Schema):
    email: str = Field(min_length=3, max_length=254)
    role: Literal["approver", "viewer"] = "viewer"

    @field_validator("email")
    @classmethod
    def _validate_member_email(cls, value: str) -> str:
        return _normalize_email(value)


class UpdateWorkspaceMemberRoleRequest(Schema):
    role: Literal["approver", "viewer"]


class AnalysisComment(Schema):
    id: str
    analysis_id: str
    author_id: str
    author_name: str
    author_role: str
    body: str
    created_at: datetime


class CreateCommentRequest(Schema):
    body: str = Field(min_length=1, max_length=1000)

    @field_validator("body")
    @classmethod
    def _strip_comment_body(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Comment must not be empty")
        return cleaned


class ShareLinkListItem(Schema):
    id: str
    analysis_id: str
    expires_at: datetime
    created_at: datetime


class ShareLinkResponse(ShareLinkListItem):
    token: str
    share_url: str


class SharedAnalysisSnapshot(Schema):
    analysis_id: str
    product: str
    price_band: str
    target_customer: str
    regions: list[str]
    status: AnalysisStatus
    approved_region: str | None = None
    approved_at: datetime | None = None
    approval_note: str | None = None
    agent_states: dict[str, AgentState] = Field(default_factory=dict)
    region_scores: dict[str, RegionScore] = Field(default_factory=dict)
    scoring_weights: ScoringWeights | None = None
    document_ids: list[str] = Field(default_factory=list)
    workspace_id: str | None = None
    comparison: RegionComparison | None = None
    report: MarketEntryPlan | None = None
    trace: list[TraceEvent] = Field(default_factory=list)
    created_at: datetime
    expires_at: datetime


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if (
        not cleaned
        or " " in cleaned
        or "@" not in cleaned
        or cleaned.startswith("@")
        or cleaned.endswith("@")
    ):
        raise ValueError("Please enter a valid email address")
    local, domain = cleaned.split("@", 1)
    if not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
        raise ValueError("Please enter a valid email address")
    return cleaned


class RegisterRequest(Schema):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name must not be blank")
        return cleaned

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class LoginRequest(Schema):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class AuthResponse(Schema):
    token: str
    user: UserPublic
