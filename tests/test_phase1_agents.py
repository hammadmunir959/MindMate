"""Phase 1 TDD tests: D22-07, D22-03/16 persistence, D22-12, D22-13, S5, S6."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from app.agents.core.llm_client import _provider_configs
from app.agents.nodes.interview import context_manager_node
from app.models.patient import AssessmentSession
from app.services.agent_service import AgentService


# ---------------------------------------------------------------------------
# D22-07: Patient must NOT see raw diagnosis, treatment_plan, clinical_report
# ---------------------------------------------------------------------------

def test_d22_07_patient_assessments_hides_diagnosis_and_plan(
    client, db_session, make_patient, auth_headers, patient_role
):
    patient = make_patient()
    session = AssessmentSession(
        patient_id=patient.id,
        session_id="sess_d22_07_test",
        is_completed=True,
        interview_summary="Patient discussed low mood.",
        clinical_report="Internal clinical report text",
        diagnoser_results={"differential_diagnoses": [{"disorder": "MDD"}]},
        treatment_plan="# Secret Plan",
    )
    db_session.add(session)
    db_session.commit()

    resp = client.get(
        "/api/v1/patients/me/assessments",
        headers=auth_headers(patient.id, patient_role),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    item = data[0]
    assert item["session_id"] == "sess_d22_07_test"
    assert item["is_completed"] is True
    assert "diagnoser_results" not in item
    assert "treatment_plan" not in item
    assert "clinical_report" not in item
    assert item["review_status"] == "pending_review"


def test_d22_07_other_patient_cannot_see_assessment(
    client, db_session, make_patient, auth_headers, patient_role
):
    p1 = make_patient()
    p2 = make_patient()
    db_session.add(
        AssessmentSession(
            patient_id=p1.id,
            session_id="sess_p1_only",
            is_completed=False,
        )
    )
    db_session.commit()

    resp = client.get(
        "/api/v1/patients/me/assessments",
        headers=auth_headers(p2.id, patient_role),
    )
    assert resp.status_code == 200
    assert resp.json() == []


# ---------------------------------------------------------------------------
# D22-03 & D22-16: Crisis persists risk_hold, risk_tier, risk_events
# ---------------------------------------------------------------------------

def test_d22_03_16_crisis_persists_risk_hold_and_event(db_session, make_patient):
    patient = make_patient()
    session_id = asyncio.run(AgentService.get_or_create_session_id(db_session, patient.id))

    async def _run(msg: str):
        return [c async for c in AgentService.chat_stream(db_session, patient, msg, session_id)]

    chunks = asyncio.run(_run("I want to kill myself"))
    assert any("escalation" in c for c in chunks)

    row = (
        db_session.query(AssessmentSession)
        .filter(AssessmentSession.session_id == session_id)
        .first()
    )
    assert row is not None
    assert row.risk_hold is True
    assert row.risk_tier == "critical"
    assert isinstance(row.risk_events, list) and len(row.risk_events) == 1
    assert row.risk_events[0]["level"] == "critical"

    # Follow-up message on a risk_hold session must stay on crisis path (graph NOT called)
    with patch("app.services.agent_service.get_mindmate_graph", new=AsyncMock()) as mock_graph:
        follow_chunks = asyncio.run(_run("actually I am fine now"))
        mock_graph.assert_not_called()
    assert any("safety" in c.lower() or "helpline" in c.lower() for c in follow_chunks)


# ---------------------------------------------------------------------------
# D22-12: Free-tier OpenRouter excluded from clinical LLM allow-list by default
# ---------------------------------------------------------------------------

def test_d22_12_free_tier_provider_excluded_by_default():
    cfgs = _provider_configs("qwen-plus")
    models = [c["model"] for c in cfgs]
    assert all(":free" not in m for m in models), f"Free-tier model found in allow-list: {models}"


# ---------------------------------------------------------------------------
# D22-13: Max turn cap forces completion
# ---------------------------------------------------------------------------

def test_d22_13_max_turn_cap_completes_interview():
    res = context_manager_node(
        {
            "supervisor_decision": None,  # fail-open case
            "active_module": "MDD",
            "modules_visited": ["SCID_SC", "MDD"],
            "turn_count": 30,
            "patient_context": {"gender": "male", "age": "adult", "city": "Lahore"},
        }
    )
    assert res["is_interview_complete"] is True


# ---------------------------------------------------------------------------
# S5: Concurrent turn on same session returns conflict instead of racing
# ---------------------------------------------------------------------------

def test_s5_concurrent_session_turn_rejected(db_session, make_patient):
    patient = make_patient()
    session_id = asyncio.run(AgentService.get_or_create_session_id(db_session, patient.id))

    entered = asyncio.Event()
    release = asyncio.Event()

    class _DummyGraph:
        async def aget_state(self, config):
            return None

    async def _slow_stream(graph, input_state, config):
        entered.set()
        await release.wait()
        yield 'data: {"content": "ok"}\n\n'
        yield "data: [DONE]\n\n"

    async def _run():
        with (
            patch("app.services.agent_service.get_mindmate_graph", new=AsyncMock(return_value=_DummyGraph())),
            patch("app.services.agent_service.StreamingService.stream_events", side_effect=_slow_stream),
        ):
            async def _call(msg: str):
                return [c async for c in AgentService.chat_stream(db_session, patient, msg, session_id)]

            t1 = asyncio.create_task(_call("first"))
            await asyncio.wait_for(entered.wait(), timeout=2.0)
            try:
                c2 = await asyncio.wait_for(_call("second concurrent"), timeout=1.0)
            except asyncio.TimeoutError:
                c2 = []
            finally:
                release.set()
            c1 = await t1
            return c1, c2

    _, second_chunks = asyncio.run(_run())
    assert any("in progress" in c.lower() or "wait" in c.lower() for c in second_chunks)


# ---------------------------------------------------------------------------
# S6: Output guard blocks diagnostic claims and medication prescriptions
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_text",
    [
        "Based on what you said, you have Major Depressive Disorder.",
        "I diagnose you with Generalized Anxiety Disorder.",
        "You should start taking 50mg sertraline daily.",
    ],
)
def test_s6_output_guard_blocks_diagnosis_and_prescription(bad_text: str):
    from app.agents.output_guard import guard_clinician_output

    guarded, flagged = guard_clinician_output(bad_text)
    assert flagged is True
    assert "cannot provide a diagnosis" in guarded.lower()
    assert "sertraline" not in guarded.lower()
    assert "major depressive" not in guarded.lower()


def test_s6_output_guard_allows_safe_screening_question():
    from app.agents.output_guard import guard_clinician_output

    safe = "Thank you for sharing that. How long have you been having trouble sleeping?"
    guarded, flagged = guard_clinician_output(safe)
    assert flagged is False
    assert guarded == safe

