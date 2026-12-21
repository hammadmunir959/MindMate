"""Phase 0 TDD regression tests for MindMate agents & engine (D22-01 to D22-16)."""

import asyncio
from datetime import date
from typing import get_args
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.graph import build_mindmate_graph
from app.agents.nodes.clinical import diagnostician_node, report_generator_node
from app.agents.nodes.interview import summarizer_node
from app.agents.prompts import MODULE_PROMPT_FILES, format_transcript
from app.agents.safety import detect_crisis_risk
from app.models.audit import PhiAccessLog
from app.models.patient import AssessmentSession
from app.schemas.agent_schemas import (
    DiagnosisDetail,
    DiagnosisOutput,
    ExtractedSymptoms,
    SupervisorDecision,
    SupervisorOutput,
    TreatmentPlanOutput,
)
from app.services.agent_service import AgentService


class _SeqStructuredRunnable:
    def __init__(self, items: list):
        self._items = list(items)
        self._idx = 0

    async def ainvoke(self, messages):
        val = self._items[min(self._idx, len(self._items) - 1)]
        self._idx += 1
        return val


class _SequenceFakeLLM:
    """Fake LLM returning sequenced structured outputs and capturing prompts."""

    def __init__(
        self,
        structured_sequences: dict,
        reply_text: str = "I hear you. Can you tell me more?",
        captured_prompts: list | None = None,
    ):
        self._runnables = {
            schema: _SeqStructuredRunnable(seq)
            for schema, seq in structured_sequences.items()
        }
        self._reply_text = reply_text
        self.captured_prompts = captured_prompts if captured_prompts is not None else []

    def with_structured_output(self, schema):
        if schema not in self._runnables:
            raise AssertionError(f"Unexpected structured schema: {schema}")
        return self._runnables[schema]

    async def ainvoke(self, messages):
        self.captured_prompts.append(messages)
        return AIMessage(content=self._reply_text)


def _sample_diagnosis() -> DiagnosisOutput:
    return DiagnosisOutput(
        differential_diagnoses=[
            DiagnosisDetail(
                disorder="Major Depressive Disorder",
                confidence=0.8,
                rationale="Low mood and anhedonia for over 2 weeks.",
                is_primary=True,
            )
        ],
        dsm5_code_estimates=["F32.1"],
    )


def _sample_plan() -> TreatmentPlanOutput:
    return TreatmentPlanOutput(
        plan_markdown="# Care Plan\n- Follow up with specialist",
        key_interventions=["Psychoeducation", "Specialist referral"],
    )


# ---------------------------------------------------------------------------
# D22-01: Clinical path runs on the same turn COMPLETE is decided
# ---------------------------------------------------------------------------

def test_d22_01_complete_turn_runs_clinical_path_immediately():
    captured: list = []
    sup_seq = [
        SupervisorOutput(
            next_module="MDD",
            rationale="Core mood symptoms.",
            confidence=0.9,
            stay_in_module=False,
        ),
        SupervisorOutput(
            next_module="COMPLETE",
            rationale="All screening criteria gathered.",
            confidence=0.95,
            stay_in_module=False,
        ),
    ]
    llm = _SequenceFakeLLM(
        {
            SupervisorOutput: sup_seq,
            ExtractedSymptoms: [ExtractedSymptoms(symptoms=[])],
            DiagnosisOutput: [_sample_diagnosis()],
            TreatmentPlanOutput: [_sample_plan()],
        },
        reply_text="Thank you, I have completed the screening.",
        captured_prompts=captured,
    )
    saver = InMemorySaver()
    graph = build_mindmate_graph(
        checkpointer=saver,
        llm_factory=lambda **kw: llm,
    )
    config = {"configurable": {"thread_id": "t-d22-01"}}

    # Turn 1 -> MDD interview
    r1 = asyncio.run(
        graph.ainvoke(
            {
                "messages": [HumanMessage(content="I feel very sad lately.")],
                "turn_count": 0,
                "active_module": "ONBOARDING",
                "system_prompt": "",
                "patient_context": {"gender": "male", "age": "adult", "city": "Lahore"},
                "supervisor_decision": None,
                "modules_visited": [],
                "symptoms": [],
                "is_interview_complete": False,
                "interview_summary": None,
                "clinical_report": None,
            },
            config=config,
        )
    )
    assert r1["active_module"] == "MDD"
    assert r1["is_interview_complete"] is False

    # Turn 2 -> COMPLETE must run report_generator, diagnostician, treatment_planner
    r2 = asyncio.run(
        graph.ainvoke(
            {"messages": [HumanMessage(content="That covers everything.")]},
            config=config,
        )
    )
    assert r2["is_interview_complete"] is True
    assert r2.get("clinical_report"), "Report must be generated on the COMPLETE turn"
    assert r2.get("diagnosis") is not None, "Diagnosis must be generated on the COMPLETE turn"
    assert r2.get("treatment_plan"), "Treatment plan must be generated on the COMPLETE turn"


def test_d22_01_chat_stream_persists_report_on_complete_turn(db_session, make_patient):
    patient = make_patient()
    session_id = asyncio.run(
        AgentService.get_or_create_session_id(db_session, patient.id)
    )
    sup_seq = [
        SupervisorOutput(
            next_module="MDD",
            rationale="Mood symptoms.",
            confidence=0.9,
            stay_in_module=False,
        ),
        SupervisorOutput(
            next_module="COMPLETE",
            rationale="Screening complete.",
            confidence=0.95,
            stay_in_module=False,
        ),
    ]
    llm = _SequenceFakeLLM(
        {
            SupervisorOutput: sup_seq,
            ExtractedSymptoms: [ExtractedSymptoms(symptoms=[])],
            DiagnosisOutput: [_sample_diagnosis()],
            TreatmentPlanOutput: [_sample_plan()],
        },
        reply_text="Screening Report Content",
    )
    saver = InMemorySaver()
    graph = build_mindmate_graph(checkpointer=saver, llm_factory=lambda **kw: llm)

    async def _collect(msg: str) -> list[str]:
        chunks = []
        async for c in AgentService.chat_stream(db_session, patient, msg, session_id):
            chunks.append(c)
        return chunks

    with patch("app.services.agent_service.get_mindmate_graph", new=AsyncMock(return_value=graph)):
        asyncio.run(_collect("I have been feeling low."))
        asyncio.run(_collect("Yes, that is all."))

    row = (
        db_session.query(AssessmentSession)
        .filter(AssessmentSession.session_id == session_id)
        .first()
    )
    assert row is not None
    assert row.is_completed is True
    assert row.clinical_report, "clinical_report must be saved before session is locked complete"
    assert row.diagnoser_results is not None, "diagnoser_results must be saved"
    assert row.treatment_plan, "treatment_plan must be saved"


# ---------------------------------------------------------------------------
# D22-02 & D22-03: Crisis detector negation & indirect ideation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "text",
    [
        "No, I have never thought of suicide.",
        "I don't want to die, I just feel tired.",
        "I would never hurt myself.",
        "No self-harm or suicidal thoughts at all.",
    ],
)
def test_d22_02_crisis_detector_ignores_negations(text: str):
    assert detect_crisis_risk(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "I wish I could just disappear.",
        "There is no point in living anymore.",
        "Everyone would be better off without me.",
        "I'd be better off dead.",
    ],
)
def test_d22_03_crisis_detector_catches_indirect_ideation(text: str):
    flag = detect_crisis_risk(text)
    assert flag is not None
    assert flag["level"] in {"high", "critical"}


def test_d22_03_crisis_detector_uses_turn_index_and_history():
    flag = detect_crisis_risk(
        "I can't do this anymore.",
        recent_messages=["I have been thinking about ending it all."],
        turn_index=4,
    )
    assert flag is not None
    assert flag["detected_at_turn"] == 4


# ---------------------------------------------------------------------------
# D22-04: Configurable helplines with verified_on metadata
# ---------------------------------------------------------------------------

def test_d22_04_crisis_message_uses_config_helplines():
    from app.agents.safety import format_crisis_message

    msg = format_crisis_message()
    assert "Rozan" in msg
    assert "0304-111-1741" in msg


# ---------------------------------------------------------------------------
# D22-05: Unimplemented placeholder modules removed from routing
# ---------------------------------------------------------------------------

def test_d22_05_placeholder_modules_excluded_from_routing():
    placeholders = {
        "BIPOLAR",
        "PANIC",
        "SOCIAL_ANXIETY",
        "OCD",
        "ADHD",
        "SUBSTANCE_USE",
        "EATING",
    }
    assert placeholders.isdisjoint(set(MODULE_PROMPT_FILES.keys()))
    sup_choices = set(get_args(SupervisorOutput.model_fields["next_module"].annotation))
    assert placeholders.isdisjoint(sup_choices)
    dec_choices = set(get_args(SupervisorDecision.__annotations__["next_module"]))
    assert placeholders.isdisjoint(dec_choices)


# ---------------------------------------------------------------------------
# D22-08: Summarizer compresses messages instead of appending duplicates
# ---------------------------------------------------------------------------

def test_d22_08_summarizer_replaces_old_messages_and_labels_summary():
    llm = _SequenceFakeLLM({}, reply_text="Patient reports low mood for 3 weeks.")
    msgs = [
        HumanMessage(content=f"patient msg {i}", id=f"h{i}")
        for i in range(4)
    ] + [
        AIMessage(content=f"ai msg {i}", id=f"a{i}")
        for i in range(4)
    ]
    res = asyncio.run(
        summarizer_node({"messages": msgs, "interview_summary": None}, llm_factory=lambda **kw: llm)
    )
    # Must include RemoveMessage entries for compressed messages
    returned = res["messages"]
    removed = [m for m in returned if getattr(m, "type", "") == "remove"]
    summaries = [m for m in returned if getattr(m, "type", "") == "system"]
    assert len(removed) >= 4, "Summarizer must emit RemoveMessage for compressed messages"
    assert len(summaries) == 1

    # format_transcript must NOT label SystemMessage summary as 'Clinician:'
    transcript = format_transcript([SystemMessage(content="[CLINICAL SUMMARY]\nLow mood.")])
    assert not transcript.startswith("Clinician:")


# ---------------------------------------------------------------------------
# D22-09: Report prompt placeholders are filled
# ---------------------------------------------------------------------------

def test_d22_09_report_prompt_placeholders_are_filled():
    captured: list = []
    llm = _SequenceFakeLLM({}, reply_text="Formatted clinical report", captured_prompts=captured)
    asyncio.run(
        report_generator_node(
            {
                "messages": [HumanMessage(content="I feel down.")],
                "modules_visited": ["SCID_SC", "MDD"],
                "interview_summary": "Low mood for 3 weeks.",
                "symptoms": [{"name": "Low mood", "severity": 7}],
                "escalation": {"level": "medium", "reason": "Passive wish", "detected_at_turn": 2},
            },
            llm_factory=lambda **kw: llm,
        )
    )
    assert captured, "report_generator_node must invoke LLM"
    sys_content = captured[0][0].content
    for placeholder in ("{modules}", "{summary}", "{symptoms}", "{escalation}"):
        assert placeholder not in sys_content, f"Placeholder {placeholder} was not filled"
    assert "MDD" in sys_content
    assert "Passive wish" in sys_content


# ---------------------------------------------------------------------------
# D22-11: Age band derived from DOB (no raw DOB, no hard-coded 'unknown')
# ---------------------------------------------------------------------------

def test_d22_11_agent_service_sends_derived_age_band(db_session, make_patient):
    patient = make_patient()
    patient.date_of_birth = date(1995, 5, 10)
    db_session.commit()
    session_id = asyncio.run(AgentService.get_or_create_session_id(db_session, patient.id))

    captured_input: dict = {}

    class _DummyGraph:
        async def aget_state(self, config):
            return None

    async def _fake_stream(graph, input_state, config):
        captured_input.update(input_state)
        yield "data: [DONE]\n\n"

    with (
        patch("app.services.agent_service.get_mindmate_graph", new=AsyncMock(return_value=_DummyGraph())),
        patch("app.services.agent_service.StreamingService.stream_events", side_effect=_fake_stream),
    ):
        async def _run():
            return [c async for c in AgentService.chat_stream(db_session, patient, "Hello", session_id)]

        asyncio.run(_run())

    age_val = captured_input["patient_context"]["age"]
    assert age_val == "adult"
    assert "1995" not in str(captured_input["patient_context"])


# ---------------------------------------------------------------------------
# D22-14: diagnostician_node handles missing symptoms/clinical_report safely
# ---------------------------------------------------------------------------

def test_d22_14_diagnostician_handles_missing_keys():
    llm = _SequenceFakeLLM({DiagnosisOutput: [_sample_diagnosis()]})
    res = asyncio.run(diagnostician_node({}, llm_factory=lambda **kw: llm))
    assert "diagnosis" in res or "errors" in res


# ---------------------------------------------------------------------------
# D22-16: Crisis audit uses session.id (UUID), not patient.id
# ---------------------------------------------------------------------------

def test_d22_16_crisis_audit_records_session_id(db_session, make_patient):
    patient = make_patient()
    session_id = asyncio.run(AgentService.get_or_create_session_id(db_session, patient.id))
    session_row = (
        db_session.query(AssessmentSession)
        .filter(AssessmentSession.session_id == session_id)
        .first()
    )

    async def _run():
        return [
            c
            async for c in AgentService.chat_stream(
                db_session, patient, "I want to kill myself", session_id
            )
        ]

    asyncio.run(_run())

    audit = (
        db_session.query(PhiAccessLog)
        .filter(
            PhiAccessLog.actor_id == patient.id,
            PhiAccessLog.action == "crisis_escalation_triggered",
        )
        .first()
    )
    assert audit is not None
    assert audit.resource_id == session_row.id

