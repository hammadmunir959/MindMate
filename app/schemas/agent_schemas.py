from typing import TypedDict, Literal, Optional
from uuid import UUID
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# State Models (TypedDicts for LangGraph)
# ---------------------------------------------------------------------------

class SCIDCriterion(TypedDict):
    criterion_id: str
    module: str
    description: str
    status: Literal["met", "not_met", "uncertain", "pending"]
    evidence: str


class Symptom(TypedDict):
    name: str
    onset_offset_period: str
    severity: int  # 1-10
    frequency: str
    impact_on_functioning: str
    raw_evidence: str


class EscalationFlag(TypedDict):
    level: Literal["low", "medium", "high", "critical"]
    reason: str
    detected_at_turn: int


class SupervisorDecision(TypedDict):
    next_module: Literal[
        "SCID_SC", "MDD", "BIPOLAR", "GAD", "PTSD", "PANIC",
        "SOCIAL_ANXIETY", "OCD", "ADHD", "SUBSTANCE_USE", "EATING", "RISK", "COMPLETE"
    ]
    rationale: str
    escalation: Optional[EscalationFlag]
    confidence: float  # 0.0 – 1.0
    stay_in_module: bool


# ---------------------------------------------------------------------------
# Pydantic structured output models (used internally by nodes)
# ---------------------------------------------------------------------------

class SymptomItem(BaseModel):
    name: str = Field(description="Clinical symptom name, e.g. 'Insomnia'")
    onset_offset_period: str = Field(description="When it started/ended, or 'Not specified'")
    severity: int = Field(ge=1, le=10, description="Severity 1-10")
    frequency: str = Field(description="How often, e.g. 'Daily'")
    impact_on_functioning: str = Field(description="Impact on work/relationships")
    raw_evidence: str = Field(description="Verbatim patient quote(s)")


class ExtractedSymptoms(BaseModel):
    symptoms: list[SymptomItem] = Field(default_factory=list)


class EscalationOutput(BaseModel):
    level: Literal["low", "medium", "high", "critical"]
    reason: str
    detected_at_turn: int


class SupervisorOutput(BaseModel):
    next_module: Literal[
        "ONBOARDING", "SCID_SC", "MDD", "BIPOLAR", "GAD", "PTSD", "PANIC",
        "SOCIAL_ANXIETY", "OCD", "ADHD", "SUBSTANCE_USE", "EATING", "RISK", "COMPLETE"
    ]
    rationale: str
    confidence: float = Field(ge=0.0, le=1.0)
    stay_in_module: bool
    escalation: Optional[EscalationOutput] = None


# ---------------------------------------------------------------------------
# DA (Diagnoser Agent) Structured Output Models
# ---------------------------------------------------------------------------

class DiagnosisDetail(BaseModel):
    disorder: str = Field(description="Name of the DSM-5 disorder")
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence level")
    rationale: str = Field(description="Clinical rationale based on evidence")
    is_primary: bool = Field(default=False)

class DiagnosisOutput(BaseModel):
    differential_diagnoses: list[DiagnosisDetail]
    dsm5_code_estimates: list[str] = Field(description="Estimated ICD-10 or DSM-5 codes")

class TreatmentPlanOutput(BaseModel):
    plan_markdown: str = Field(description="Full non-medical treatment plan in markdown")
    key_interventions: list[str] = Field(description="3-5 critical therapeutic steps")

class SpecialistMatch(BaseModel):
    specialist_id: UUID
    name: str
    specialization: str
    location: str
    match_score: float
    reason: str

# ---------------------------------------------------------------------------
# API Request/Response Models
# ---------------------------------------------------------------------------

class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    session_id: Optional[str] = None  # If None, a new session is created
