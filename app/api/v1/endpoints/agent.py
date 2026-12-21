from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.v1 import deps
from app.models.enums import USERTYPE
from app.models.patient import Patient
from app.schemas.agent_schemas import ChatRequest
from app.services.agent_service import AgentService
from app.services.audit_service import AuditService
from app.services.consent_service import AI_SCREENING_CONSENT, ConsentService

router = APIRouter()


@router.post("/chat")
async def chat_with_agent(
    *,
    db: Session = Depends(deps.get_db),
    current_patient: Patient = Depends(deps.get_current_patient),
    request: ChatRequest,
) -> Any:
    """
    Streaming endpoint for chatting with the MindMate clinical screening agent.
    Enforces explicit AI screening consent (Story 19) and logs PHI-safe session access (Story 21).
    """
    if not ConsentService.has_active_consent(db, current_patient.id, AI_SCREENING_CONSENT):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Explicit AI screening consent is required before starting a chat session.",
        )

    session_id = await AgentService.get_or_create_session_id(
        db,
        current_patient.id,
        request.session_id,
    )
    AuditService.record_phi_access(
        db,
        actor_id=current_patient.id,
        actor_role=USERTYPE.PATIENT,
        action="ai_chat_turn",
        resource_type="assessment_session",
        resource_id=current_patient.id,
    )

    return StreamingResponse(
        AgentService.chat_stream(
            db=db,
            patient=current_patient,
            message=request.message,
            session_id=session_id,
        ),
        media_type="text/event-stream",
    )
