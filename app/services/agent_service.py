import json
import logging
import uuid
from datetime import date
from typing import AsyncGenerator, Optional
from uuid import UUID

from fastapi import HTTPException, status
from langchain_core.messages import HumanMessage
from sqlalchemy.orm import Session

from app.agents.graph import get_mindmate_graph
from app.agents.safety import detect_crisis_risk, format_crisis_message
from app.db.helpers import active
from app.models.enums import USERTYPE
from app.models.patient import AssessmentSession, Patient
from app.services.assessment_service import AssessmentService
from app.services.audit_service import AuditService
from app.services.streaming_service import StreamingService

logger = logging.getLogger(__name__)


def _derive_age_band(dob: Optional[date]) -> str:
    """Derive a coarse age band from DOB without exposing the raw date to LLMs (D22-11)."""
    if not dob:
        return "unknown"
    today = date.today()
    years = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    if years < 12:
        return "child"
    if years < 18:
        return "adolescent"
    if years < 65:
        return "adult"
    return "older_adult"


class AgentService:
    # S5: lightweight per-session concurrency guard (prevents overlapping writes on one thread_id)
    _in_flight_sessions: set[str] = set()
    @staticmethod
    async def get_or_create_session_id(
        db: Session,
        patient_id: UUID,
        session_id: Optional[str] = None,
    ) -> str:
        """
        Create a patient-owned AssessmentSession when session_id is omitted,
        or enforce strict ownership when a client provides one (D21-01, D21-02).
        """
        if not session_id:
            new_session_id = f"sess_{uuid.uuid4().hex}"
            db_session = AssessmentSession(
                patient_id=patient_id,
                session_id=new_session_id,
                is_completed=False,
            )
            db.add(db_session)
            db.commit()
            return new_session_id

        existing = active(
            db.query(AssessmentSession).filter(AssessmentSession.session_id == session_id),
            AssessmentSession,
        ).first()
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Assessment session not found.",
            )
        if existing.patient_id != patient_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to access this assessment session.",
            )
        return existing.session_id

    @staticmethod
    async def chat_stream(
        db: Session,
        patient: Patient,
        message: str,
        session_id: str,
    ) -> AsyncGenerator[str, None]:
        """Execute deterministic safety check, then stream the agent graph response."""
        existing = active(
            db.query(AssessmentSession).filter(AssessmentSession.session_id == session_id),
            AssessmentSession,
        ).first()

        crisis_flag = detect_crisis_risk(message)
        if crisis_flag is not None or (existing and existing.risk_hold):
            effective_flag = crisis_flag or {
                "level": existing.risk_tier if existing and existing.risk_tier != "none" else "high",
                "reason": "Session is on active safety risk hold",
                "detected_at_turn": 0,
            }
            logger.warning("Deterministic crisis escalation triggered for session %s", session_id)
            crisis_text = format_crisis_message()
            if existing:
                existing.risk_hold = True
                existing.risk_tier = effective_flag["level"]
                events = list(existing.risk_events or [])
                events.append(effective_flag)
                existing.risk_events = events
                history = list(existing.conversation_history) if isinstance(existing.conversation_history, list) else []
                history.append({"role": "user", "content": message})
                history.append({"role": "assistant", "content": crisis_text})
                existing.conversation_history = history
                db.add(existing)
                db.commit()
            AuditService.record_phi_access(
                db,
                actor_id=patient.id,
                actor_role=USERTYPE.PATIENT,
                action="crisis_escalation_triggered",
                resource_type="assessment_session",
                resource_id=existing.id if existing else patient.id,
            )
            yield f"data: {json.dumps({'content': crisis_text, 'escalation': effective_flag, 'session_id': session_id})}\n\n"
            yield "data: [DONE]\n\n"
            return

        # D21-12: do not re-run clinical generation path on an already completed session
        if existing and existing.is_completed:
            completed_msg = (
                "This screening assessment is already complete. "
                "Please review your report, book a specialist, or start a new session."
            )
            yield f"data: {json.dumps({'content': completed_msg, 'is_completed': True})}\n\n"
            yield "data: [DONE]\n\n"
            return

        # S5: reject concurrent overlapping turn on the same session_id
        if session_id in AgentService._in_flight_sessions:
            busy_msg = "A response for this session is already in progress. Please wait a moment."
            yield f"data: {json.dumps({'error': busy_msg, 'status': 409})}\n\n"
            yield "data: [DONE]\n\n"
            return

        AgentService._in_flight_sessions.add(session_id)
        try:
            graph = await get_mindmate_graph()
            config = {"configurable": {"thread_id": session_id}}
            input_state = {
                "messages": [HumanMessage(content=message)],
                "patient_id": str(patient.id),
                "patient_context": {
                    "gender": patient.gender.value if patient.gender else "unknown",
                    "city": patient.city or "unknown",
                    "age": _derive_age_band(patient.date_of_birth),
                },
            }

            assistant_replies: list[str] = []
            async for chunk in StreamingService.stream_events(graph, input_state, config):
                if chunk.startswith("data: ") and not chunk.startswith("data: [DONE]"):
                    try:
                        parsed = json.loads(chunk[6:].strip())
                        if isinstance(parsed, dict) and parsed.get("content"):
                            assistant_replies.append(str(parsed["content"]))
                        if isinstance(parsed, dict) and "session_id" not in parsed:
                            parsed["session_id"] = session_id
                            yield f"data: {json.dumps(parsed)}\n\n"
                            continue
                    except ValueError:
                        pass
                yield chunk

            try:
                if existing:
                    history = list(existing.conversation_history) if isinstance(existing.conversation_history, list) else []
                    history.append({"role": "user", "content": message})
                    for reply in assistant_replies:
                        history.append({"role": "assistant", "content": reply})
                    existing.conversation_history = history
                    db.add(existing)
                    db.commit()
                final_state = await graph.aget_state(config)
                if final_state and final_state.values:
                    AssessmentService.save_session_progress(
                        session_id=session_id,
                        state=final_state.values,
                        db=db,
                    )
            except Exception as e:
                logger.error("Error saving agent progress: %s", type(e).__name__)
        finally:
            AgentService._in_flight_sessions.discard(session_id)
