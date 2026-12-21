import asyncio

from langchain_core.messages import HumanMessage

from app.agents.graph import build_mindmate_graph
from app.schemas.agent_schemas import ExtractedSymptoms, SupervisorOutput


def test_graph_runs_single_turn_with_fake_llm(make_fake_llm):
    fake_factory = make_fake_llm(
        structured_outputs={
            SupervisorOutput: SupervisorOutput(
                next_module="SCID_SC",
                rationale="Initial screening turn.",
                confidence=0.9,
                stay_in_module=False,
            ),
            ExtractedSymptoms: ExtractedSymptoms(symptoms=[]),
        },
        reply_text="Thank you for sharing. How long have you felt this way?",
    )

    graph = build_mindmate_graph(checkpointer=None, llm_factory=fake_factory)
    result = asyncio.run(
        graph.ainvoke(
            {
                "messages": [HumanMessage(content="I have been feeling low lately.")],
                "turn_count": 0,
                "active_module": "ONBOARDING",
                "system_prompt": "",
                "patient_context": {"gender": "male", "age": 28, "city": "Lahore"},
                "supervisor_decision": None,
                "modules_visited": [],
                "symptoms": [],
                "is_interview_complete": False,
                "interview_summary": None,
                "clinical_report": None,
            }
        )
    )

    assert result["active_module"] == "SCID_SC"
    assert result["is_interview_complete"] is False
    assert result["turn_count"] == 1
    assert any(
        "Thank you for sharing" in getattr(m, "content", "") for m in result["messages"]
    )

