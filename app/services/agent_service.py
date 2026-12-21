import json
import logging
import uuid
from typing import AsyncGenerator, Optional
from uuid import UUID

from fastapi import HTTPException, status
from langchain_core.messages import HumanMessage
from sqlalchemy.orm import Session

from app.agents.graph import get_mindmate_graph
from app.agents.safety import CRISIS_RESPONSE_MESSAGE, detect_crisis_risk
from app.db.helpers import active
from app.models.enums import USERTYPE
from app.models.patient import AssessmentSession, Patient
from app.services.assessment_service import AssessmentService
from app.services.audit_service import AuditService
from app.services.streaming_service import StreamingService

logger = logging.getLogger(__name__)


class AgentService:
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
        crisis_flag = detect_crisis_risk(message)
        if crisis_flag is not None:
            logger.warning("Deterministic crisis escalation triggered for session %s", session_id)
            AuditService.record_phi_access(
                db,
                actor_id=patient.id,
                actor_role=USERTYPE.PATIENT,
                action="crisis_escalation_triggered",
                resource_type="assessment_session",
                resource_id=patient.id,
            )
            yield f"data: {json.dumps({'content': CRISIS_RESPONSE_MESSAGE, 'escalation': crisis_flag})}\n\n"
            yield "data: [DONE]\n\n"
            return

        # D21-12: do not re-run clinical generation path on an already completed session
        existing = active(
            db.query(AssessmentSession).filter(AssessmentSession.session_id == session_id),
            AssessmentSession,
        ).first()
        if existing and existing.is_completed:
            completed_msg = (
                "This screening assessment is already complete. "
                "Please review your report, book a specialist, or start a new session."
            )
            yield f"data: {json.dumps({'content': completed_msg, 'is_completed': True})}\n\n"
            yield "data: [DONE]\n\n"
            return

        graph = await get_mindmate_graph()
        config = {"configurable": {"thread_id": session_id}}
        input_state = {
            "messages": [HumanMessage(content=message)],
            "patient_id": str(patient.id),
            "patient_context": {
                "gender": patient.gender.value if patient.gender else "unknown",
                "city": patient.city or "unknown",
                "age": "unknown",
            },
        }

        async for chunk in StreamingService.stream_events(graph, input_state, config):
            yield chunk

        try:
            final_state = await graph.aget_state(config)
            if final_state and final_state.values:
                AssessmentService.save_session_progress(
                    session_id=session_id,
                    state=final_state.values,
                    db=db,
                )
        except Exception as e:
            logger.error("Error saving agent progress: %s", type(e).__name__)
