"""
app/agents/graph.py
====================
Unified MindMate AI Orchestrator (wiring only; nodes live in app/agents/nodes/).
"""

from typing import Callable, Optional

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.agents.core.checkpoint import get_postgres_checkpointer
from app.agents.nodes.clinical import (
    diagnostician_node,
    report_generator_node,
    specialist_matcher_node,
    treatment_planner_node,
)
from app.agents.nodes.interview import (
    call_llm_node,
    context_manager_node,
    summarizer_node,
    supervisor_node,
    symptoms_extractor_node,
)
from app.agents.state import MindMateState


def should_continue(state: MindMateState) -> str:
    """Route to clinical report generation immediately when COMPLETE is decided (D22-01)."""
    decision = state.get("supervisor_decision") or {}
    if decision.get("next_module") == "COMPLETE" or state.get("is_interview_complete", False):
        return "report_generator"
    return "context_manager"


def build_mindmate_graph(
    checkpointer=None,
    llm_factory: Optional[Callable] = None,
    session_factory: Optional[Callable[[], Session]] = None,
):
    """Build and compile the MindMate StateGraph with injectable LLM and DB session factories."""
    builder = StateGraph(MindMateState)

    def _bind_llm(node_fn):
        if llm_factory is None:
            return node_fn

        async def _wrapped(state: MindMateState) -> dict:
            return await node_fn(state, llm_factory=llm_factory)

        return _wrapped

    def _bind_session(node_fn):
        if session_factory is None:
            return node_fn

        async def _wrapped(state: MindMateState) -> dict:
            return await node_fn(state, session_factory=session_factory)

        return _wrapped

    # Interview nodes
    builder.add_node("supervisor", _bind_llm(supervisor_node))
    builder.add_node("context_manager", context_manager_node)
    builder.add_node("call_llm", _bind_llm(call_llm_node))
    builder.add_node("symptoms_extractor", _bind_llm(symptoms_extractor_node))
    builder.add_node("summarizer", _bind_llm(summarizer_node))

    # Clinical output nodes
    builder.add_node("report_generator", _bind_llm(report_generator_node))
    builder.add_node("diagnostician", _bind_llm(diagnostician_node))
    builder.add_node("treatment_planner", _bind_llm(treatment_planner_node))
    builder.add_node("specialist_matcher", _bind_session(specialist_matcher_node))

    # Core loop
    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges("supervisor", should_continue)

    # Interaction path
    builder.add_edge("context_manager", "call_llm")
    builder.add_edge("call_llm", "symptoms_extractor")
    builder.add_edge("symptoms_extractor", "summarizer")
    builder.add_edge("summarizer", END)

    # Clinical path
    builder.add_edge("report_generator", "diagnostician")
    builder.add_edge("diagnostician", "treatment_planner")
    builder.add_edge("diagnostician", "specialist_matcher")
    builder.add_edge("treatment_planner", END)
    builder.add_edge("specialist_matcher", END)

    return builder.compile(checkpointer=checkpointer)


_COMPILED_GRAPH = None
_COMPILED_CHECKPOINTER_ID = None


async def get_mindmate_graph():
    """Return a cached compiled graph backed by the PostgreSQL checkpointer (D22-15)."""
    global _COMPILED_GRAPH, _COMPILED_CHECKPOINTER_ID
    checkpointer = await get_postgres_checkpointer()
    if _COMPILED_GRAPH is None or _COMPILED_CHECKPOINTER_ID != id(checkpointer):
        _COMPILED_GRAPH = build_mindmate_graph(checkpointer=checkpointer)
        _COMPILED_CHECKPOINTER_ID = id(checkpointer)
    return _COMPILED_GRAPH
