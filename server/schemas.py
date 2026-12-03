from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Finding(Schema):
    id: str = Field(default_factory=lambda: str(uuid4()))
    region: str
    topic: Literal["demand", "competitors", "regulations", "distribution"]
    claim: str
    evidence: str
    source_url: str | None = None
    confidence: Literal["low", "medium", "high"]
    observed_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

class ResearchQuestion(Schema):
    topic: Literal["demand", "competitors", "regulations", "distribution"]
    question: str


class RegionPlan(Schema):
    region: str
    questions: list[ResearchQuestion] = Field(min_length=1)


class ResearchPlan(Schema):
    regions: list[RegionPlan] = Field(min_length=1)
    
class AgentState(Schema):
    region: str
    status: Literal["planning", "researching", "completed", "failed"] = "planning"
    findings: list[Finding] = Field(default_factory=list)
    open_gaps: list[str] = Field(default_factory=list)
    tool_calls: int = Field(default=0, ge=0)
    questions: list[ResearchQuestion] = Field(default_factory=list)
    current_question_index: int = Field(default=0, ge=0)

class Analysis(Schema):
    id: str = Field(default_factory=lambda: str(uuid4()))
    product: str
    price_band: str
    target_customer: str
    regions: list[str] = Field(min_length=1)
    status: Literal[
        "pending", "running", "awaiting_approval", "approved", "failed"
    ] = "pending"
    agent_states: dict[str, AgentState] = Field(default_factory=dict)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )