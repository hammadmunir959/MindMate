"""Clinical output (DA) graph nodes: report, diagnosis, treatment plan, specialist matching."""

import json
import logging
from typing import Callable, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.core.llm_client import get_llm
from app.agents.prompts import format_transcript, load_prompt
from app.agents.state import MindMateState
from app.db.session import SessionLocal
from app.models.enums import AvailabilityStatusEnum
from app.models.specialist import Specialist
from app.schemas.agent_schemas import DiagnosisOutput, TreatmentPlanOutput

logger = logging.getLogger(__name__)

MAX_SPECIALIST_MATCHES = 3


def _score_specialist(specialist: Specialist, primary_disorder: str, city: str) -> tuple[float, str]:
    """Compute a simple deterministic match score based on city, diagnosis specialty, and availability (D21-11)."""
    score = 0.0
    reasons: list[str] = []

    if city and specialist.city and specialist.city.lower() == city.lower():
        score += 0.4
        reasons.append(f"Located in {specialist.city}")

    disorder_lower = primary_disorder.lower()
    specialties = specialist.specialties_in_mental_health or []
    if isinstance(specialties, list) and disorder_lower:
        if any(disorder_lower in str(item).lower() or str(item).lower() in disorder_lower for item in specialties):
            score += 0.4
            reasons.append(f"Specializes in {primary_disorder}")

    if specialist.availability_status == AvailabilityStatusEnum.ACCEPTING_NEW_PATIENTS:
        score += 0.2
        reasons.append("Accepting new patients")

    return round(min(score, 1.0), 2), "; ".join(reasons) or "Available verified specialist"


async def report_generator_node(
    state: MindMateState,
    llm_factory: Optional[Callable] = None,
) -> dict:
    """Generate the clinical screening report from the full transcript and session metadata (D22-01, D22-09)."""
    transcript = format_transcript(state.get("messages", []))
    llm = (llm_factory or get_llm)(temperature=0.0)
    sys_prompt_template = load_prompt("report_prompt.md")
    modules_val = ", ".join(state.get("modules_visited") or []) or "None recorded"
    summary_val = state.get("interview_summary") or "No summary recorded"
    symptoms_val = json.dumps(state.get("symptoms") or [], indent=2)
    escalation_val = json.dumps(state.get("escalation") or {"level": "none"}, indent=2)
    sys_prompt = sys_prompt_template.format(
        modules=modules_val,
        summary=summary_val,
        symptoms=symptoms_val,
        escalation=escalation_val,
    )
    response = await llm.ainvoke(
        [
            SystemMessage(content=sys_prompt),
            HumanMessage(content=transcript),
        ]
    )
    return {
        "clinical_report": response.content,
        "is_interview_complete": True,
    }


async def diagnostician_node(
    state: MindMateState,
    llm_factory: Optional[Callable] = None,
) -> dict:
    """Produce differential diagnosis estimates (for specialist review) (D22-14)."""
    try:
        llm = (llm_factory or get_llm)(temperature=0.0)
        structured_llm = llm.with_structured_output(DiagnosisOutput)

        sys_prompt = load_prompt("diagnostician_prompt.md")
        report_text = state.get("clinical_report") or "No clinical report available."
        symptoms_data = state.get("symptoms") or []
        user_content = (
            f"Clinical Report:\n{report_text}\n\n"
            f"Symptoms:\n{json.dumps(symptoms_data, indent=2)}"
        )

        diagnosis = await structured_llm.ainvoke(
            [
                SystemMessage(content=sys_prompt),
                HumanMessage(content=user_content),
            ]
        )
        return {"diagnosis": diagnosis}
    except Exception as e:
        logger.error("Diagnosis failed: %s", type(e).__name__)
        return {"errors": [type(e).__name__]}


async def treatment_planner_node(
    state: MindMateState,
    llm_factory: Optional[Callable] = None,
) -> dict:
    """Draft a non-medical treatment plan based on diagnosis and patient context."""
    if not state.get("diagnosis"):
        return {}
    llm = (llm_factory or get_llm)(temperature=0.0)
    structured_llm = llm.with_structured_output(TreatmentPlanOutput)

    sys_prompt = load_prompt("tpa_prompt.md")
    user_content = (
        f"Diagnosis:\n{json.dumps(state['diagnosis'].model_dump(), indent=2)}\n\n"
        f"Patient Context:\n{json.dumps(state['patient_context'], indent=2)}"
    )

    try:
        plan = await structured_llm.ainvoke(
            [
                SystemMessage(content=sys_prompt),
                HumanMessage(content=user_content),
            ]
        )
        return {"treatment_plan": plan.plan_markdown}
    except Exception as e:
        logger.error("Treatment planning failed: %s", type(e).__name__)
        return {}


async def specialist_matcher_node(
    state: MindMateState,
    session_factory: Optional[Callable[[], Session]] = None,
) -> dict:
    """Match publicly available specialists using diagnosis specialty and city (CQ-02, CQ-25, D21-11)."""
    diagnosis = state.get("diagnosis")
    if not diagnosis:
        return {}

    primary_disorder = ""
    if diagnosis.differential_diagnoses:
        primary_entry = next(
            (d for d in diagnosis.differential_diagnoses if d.is_primary),
            diagnosis.differential_diagnoses[0],
        )
        primary_disorder = primary_entry.disorder

    city = state["patient_context"].get("city", "")
    factory = session_factory or SessionLocal
    db = factory()
    try:
        query = select(Specialist).where(
            *Specialist.publicly_available_criteria(),
            Specialist.availability_status == AvailabilityStatusEnum.ACCEPTING_NEW_PATIENTS,
        )
        if city:
            query = query.where(func.lower(Specialist.city) == city.lower())

        result = db.execute(query).scalars().all()
        matches = []
        for s in result:
            score, reason = _score_specialist(s, primary_disorder, city)
            matches.append(
                {
                    "specialist_id": str(s.id),
                    "name": f"{s.first_name} {s.last_name}",
                    "specialization": s.specialist_type.value if s.specialist_type else None,
                    "location": s.city,
                    "match_score": score,
                    "reason": reason,
                }
            )
        matches.sort(key=lambda m: m["match_score"], reverse=True)
        return {"specialists": matches[:MAX_SPECIALIST_MATCHES]}
    except Exception as e:
        logger.error("Specialist matcher failed: %s", type(e).__name__)
        return {}
    finally:
        db.close()
