"""Interview (PIA) graph nodes: supervisor, context manager, clinician LLM, extractor, summarizer."""

import logging
from typing import Callable, Optional

from langchain_core.messages import HumanMessage, RemoveMessage, SystemMessage

from app.agents.core.config import settings
from app.agents.core.llm_client import get_llm
from app.agents.prompts import (
    MODULE_PROMPT_FILES,
    format_pk_temporal_context,
    format_transcript,
    load_base_prompt,
    load_dsm_criteria,
    load_prompt,
)
from app.agents.state import MindMateState
from app.schemas.agent_schemas import ExtractedSymptoms, SupervisorOutput

logger = logging.getLogger(__name__)

SUMMARIZE_TRIGGER_LENGTH = 5
SUMMARIZE_KEEP_RECENT = 4
EXTRACTOR_RECENT_WINDOW = 4


async def supervisor_node(
    state: MindMateState,
    llm_factory: Optional[Callable] = None,
) -> dict:
    """Choose the next clinical screening module based on conversation transcript."""
    llm = (llm_factory or get_llm)(temperature=0.0)
    structured_llm = llm.with_structured_output(SupervisorOutput)

    temporal_context = format_pk_temporal_context()
    sys_prompt_template = load_prompt("supervisor_prompt.md")
    system_prompt = sys_prompt_template.format(dsm_criteria=load_dsm_criteria())
    system_prompt = f"--- TEMPORAL CONTEXT: {temporal_context} ---\n\n{system_prompt}"

    transcript = format_transcript(state["messages"])
    context = (
        f"\nActive Module: {state.get('active_module', 'ONBOARDING')}\n"
        f"Modules Visited: {state.get('modules_visited', [])}\n"
        f"Turn Count: {state.get('turn_count', 0)}\n"
        f"Existing Symptoms: {len(state.get('symptoms', []))}\n\n"
        f"--- Conversation Transcript ---\n\n{transcript}"
    )

    try:
        result: SupervisorOutput = await structured_llm.ainvoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(content=context),
            ]
        )
        return {"supervisor_decision": result.model_dump()}
    except Exception as e:
        logger.error("Supervisor parsing failed: %s", type(e).__name__)
        return {"supervisor_decision": None}


def context_manager_node(state: MindMateState) -> dict:
    """Update active module, visited modules, completion flag, and composed system prompt."""
    decision = state.get("supervisor_decision")
    current_module = state.get("active_module", "ONBOARDING")
    modules_visited = list(state.get("modules_visited", []))
    turn_count = state.get("turn_count", 0)

    next_module = decision.get("next_module", current_module) if decision else current_module
    # D22-13: enforce deterministic max-turn cap so an interview can never loop forever
    is_complete = next_module == "COMPLETE" or turn_count >= settings.MAX_INTERVIEW_TURNS
    if is_complete:
        next_module = current_module

    if next_module != current_module and next_module not in modules_visited:
        modules_visited.append(next_module)

    pk_context_str = format_pk_temporal_context()
    p_context = state.get("patient_context", {})
    patient_info_str = (
        f"Gender: {p_context.get('gender', 'Unknown')}, "
        f"Age: {p_context.get('age', 'Unknown')}, "
        f"City: {p_context.get('city', 'Unknown')}"
    )

    base = load_base_prompt()
    module_file = MODULE_PROMPT_FILES.get(next_module, "onboarding_prompt.md")
    module_prompt = load_prompt(module_file)

    full_system_prompt = (
        f"--- TEMPORAL CONTEXT: {pk_context_str} ---\n"
        f"--- PATIENT DEMOGRAPHICS: {patient_info_str} ---\n\n"
        f"{base}\n\n---\n\n{module_prompt}"
    )

    result = {
        "system_prompt": full_system_prompt,
        "active_module": next_module,
        "modules_visited": modules_visited,
        "is_interview_complete": is_complete,
    }
    if decision and decision.get("escalation"):
        result["escalation"] = decision["escalation"]
    return result


async def call_llm_node(
    state: MindMateState,
    llm_factory: Optional[Callable] = None,
) -> dict:
    """Invoke the clinician persona LLM and increment turn_count."""
    full_messages = [SystemMessage(content=state["system_prompt"])] + list(state["messages"])
    llm = (llm_factory or get_llm)()
    response = await llm.ainvoke(full_messages)
    return {
        "messages": [response],
        "turn_count": state.get("turn_count", 0) + 1,
    }


async def symptoms_extractor_node(
    state: MindMateState,
    llm_factory: Optional[Callable] = None,
) -> dict:
    """Extract structured symptoms from the most recent conversation turns."""
    recent_msgs = state["messages"][-EXTRACTOR_RECENT_WINDOW:]
    transcript = format_transcript(recent_msgs)

    sys_prompt = load_prompt("extractor_prompt.md")
    llm = (llm_factory or get_llm)(model=settings.summarizer_llm_model, temperature=0.0)
    structured_llm = llm.with_structured_output(ExtractedSymptoms)

    try:
        extraction = await structured_llm.ainvoke(
            [
                SystemMessage(content=sys_prompt),
                HumanMessage(content=transcript),
            ]
        )
        existing = {s["name"]: s for s in state.get("symptoms", [])}
        for item in extraction.symptoms:
            existing[item.name] = item.model_dump()
        return {"symptoms": list(existing.values())}
    except Exception as e:
        logger.error("Symptom extraction failed: %s", type(e).__name__)
        return {}


async def summarizer_node(
    state: MindMateState,
    llm_factory: Optional[Callable] = None,
) -> dict:
    """Compress older messages into a clinical summary when history grows."""
    messages = list(state["messages"])
    if len(messages) <= SUMMARIZE_TRIGGER_LENGTH:
        return {}

    to_compress = messages[:-SUMMARIZE_KEEP_RECENT]
    to_keep = messages[-SUMMARIZE_KEEP_RECENT:]
    transcript = format_transcript(to_compress)

    llm = (llm_factory or get_llm)(model=settings.summarizer_llm_model, temperature=0.0)
    sys_prompt = load_prompt("summarizer_prompt.md")
    response = await llm.ainvoke(
        [
            SystemMessage(content=sys_prompt),
            HumanMessage(content=transcript),
        ]
    )

    summary_text = response.content
    summary_msg = SystemMessage(content=f"[CLINICAL SUMMARY]\n{summary_text}")

    # D22-08: emit RemoveMessage entries so add_messages actually trims old history
    removals = [
        RemoveMessage(id=m.id)
        for m in to_compress
        if getattr(m, "id", None) is not None
    ]
    existing = state.get("interview_summary") or ""
    return {
        "messages": removals + [summary_msg],
        "interview_summary": f"{existing}\n\n{summary_text}".strip(),
    }

