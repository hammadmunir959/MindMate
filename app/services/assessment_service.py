"""
app/services/assessment_service.py
===================================
Service for managing AssessmentSession persistence.
"""

import logging
from typing import Optional

from sqlalchemy.orm import Session

from app.agents.state import MindMateState
from app.db.session import SessionLocal
from app.models.patient import AssessmentSession

logger = logging.getLogger(__name__)


class AssessmentService:
    @staticmethod
    def save_session_progress(
        session_id: str,
        state: MindMateState,
        db: Optional[Session] = None,
    ) -> bool:
        """
        Save current MindMateState results to the AssessmentSession.
        Accepts an injected SQLAlchemy Session for testability (CQ-25); falls back
        to SessionLocal when called outside a request session.
        """
        owns_session = db is None
        session_db = db if db is not None else SessionLocal()
        try:
            session = (
                session_db.query(AssessmentSession)
                .filter(AssessmentSession.session_id == session_id)
                .first()
            )
            if not session:
                logger.error("AssessmentSession %s not found.", session_id)
                return False

            report = state.get("clinical_report")
            if report:
                session.clinical_report = report

            summary = state.get("interview_summary")
            if summary:
                session.interview_summary = summary

            symptoms = state.get("symptoms")
            if symptoms:
                session.symptoms = [dict(s) for s in symptoms]

            ledger = state.get("evidence_ledger")
            if ledger:
                session.evidence_ledger = dict(ledger)

            trace = state.get("decision_trace")
            if trace:
                session.decision_trace = list(trace)

            engine_meta = state.get("engine_meta")
            if engine_meta:
                session.engine_meta = dict(engine_meta)

            is_completed = state.get("is_interview_complete")
            # D22-01: never lock a session as completed before clinical_report exists
            if is_completed is True:
                if session.clinical_report:
                    session.is_completed = True
            elif is_completed is False:
                session.is_completed = False

            diagnosis = state.get("diagnosis")
            if diagnosis:
                session.diagnoser_results = diagnosis.model_dump()

            plan = state.get("treatment_plan")
            if plan:
                session.treatment_plan = plan

            specialists = state.get("specialists")
            if specialists:
                session.recommended_specialists = specialists

            session_db.commit()
            logger.info("Saved session progress for ID %s", session_id)
            return True
        except Exception as e:
            logger.error("Error saving session progress: %s", type(e).__name__)
            session_db.rollback()
            return False
        finally:
            if owns_session:
                session_db.close()
