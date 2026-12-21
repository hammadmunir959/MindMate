# MindMate Agents and Main Engine: Architecture Report

| | |
|---|---|
| **Date** | 2026-12-22 |
| **Scope** | `app/agents/` (graph, nodes, state, prompts, safety, LLM client), `app/services/agent_service.py`, `streaming_service.py`, `assessment_service.py`, `app/api/v1/endpoints/agent.py` |
| **Method** | Code read in full, plus a scratch run with a fake LLM and `InMemorySaver` (LangGraph 1.3.5, langchain-core 1.9.6) to reproduce findings. Online research (links at the end). No repo code was changed. |
| **Evidence labels** | **Ran** = reproduced by script. **Code** = read, not run. **Web** = from a cited source. |
| **Bug IDs** | `D22-xx` in `sprint/bugs/dec-22.md`. Older IDs (`D21-xx`) come from `sprint/bugs/dec-21.md`. |
| **Related reports** | System design, Medical, DSM-5 implementation (see the index file in this folder) |

Everything proposed here is a **proposal** (see `sprint/decisions.md`, P-13 onward). Anything touching the schema or a migration needs your permission first (D-10).

---

## 1. Verdict in five lines

1. MindMate is a **fixed-topology LangGraph workflow with one LLM router**, not an autonomous multi-agent system. "Agents" are prompts that share one state dict. That is a fine base, because a fixed graph is auditable, but the repo describes it as more than it is.
2. **The routing and completion logic is broken** in the real request flow: the report, diagnosis, plan and specialist matching are never reached (D22-01, **Ran**).
3. **Every clinical decision is an LLM free-text judgement** (next module, "is the interview complete", diagnosis, confidence). There is no per-criterion evidence, no rule trace, and the supervisor's own `confidence` / `rationale` are thrown away (D22-10). That does not meet the base rule's "auditable, deterministic where it matters".
4. **Safety is a single regex in front of the graph.** It fires on negations and misses indirect ideation (D22-02, D22-03, **Ran**). Supervisor escalation is write-only (**Code**).
5. Recommended direction: **"LLM talks and reads, rules decide."** An evidence ledger per DSM-5-TR criterion, decision tables (DMN-style) for routing, risk and completeness, a deterministic safety gate and a risk subgraph, and a specialist-review gate before anything clinical reaches the patient.

---

## 2. What exists today

```
POST /agent/chat  (consent check, session ownership, audit)
   |
   v
AgentService.chat_stream                         agent_service.py:69
   |  regex crisis check  -- hit --> fixed helpline text, graph NOT run
   |  completed-session guard (D21-12)           agent_service.py:89
   v
LangGraph "mindmate" (checkpointer: Postgres, thread_id = session_id)
   START -> supervisor (LLM, structured SupervisorOutput)          interview.py:28
              |-- should_continue(is_interview_complete)           graph.py:29
              |       (reads flag BEFORE it is set)
              v
        context_manager (pure code: picks prompt, sets flag)       interview.py:63
              -> call_llm (clinician persona, temp 0.7)            interview.py:106
              -> symptoms_extractor (LLM, last 4 msgs)             interview.py:120
              -> summarizer (LLM)                                  interview.py:148 -> END
   (clinical path, only if flag already True at the START of a turn)
        report_generator (LLM) -> diagnostician (LLM, structured)
              -> treatment_planner (LLM)  \
              -> specialist_matcher (DB)   > END (parallel)
```

Facts that matter:

- **Node classes.** 8 LLM-backed nodes, 1 pure-code node (`context_manager`), 1 DB node (`specialist_matcher`). 12 routable modules in the supervisor schema, of which **5 have real prompts** (SCID_SC, MDD, GAD, PTSD, RISK) plus ONBOARDING. 7 are 7-line placeholders (D22-05).
- **Streaming.** `StreamingService` forwards tokens from the `call_llm` node only (`streaming_service.py:18-20`). Nothing inspects them before the patient sees them.
- **State.** `MindMateState` has fields that are never written (`scid_criteria`) and fields written but never used or saved (`escalation`, supervisor `confidence`/`rationale`) (`state.py:30-40`).
- **Persistence.** The transcript lives only in LangGraph checkpoint tables. `AssessmentSession.conversation_history` is never written (`models/patient.py:53`, **Code**).
- **LLM chain.** One `with_fallbacks` chain Qwen -> Groq -> OpenRouter -> Cerebras for every node, including safety-adjacent ones (`llm_client.py:29-58`).

---

## 3. Findings (architecture view)

| # | Sev | Finding | Evidence | Fix (short) | Bug |
|---|---|---|---|---|---|
| A1 | High | `should_continue` reads `is_interview_complete` before `context_manager` sets it. On the `COMPLETE` turn the clinician still replies, the report is one turn late, and then the D21-12 guard blocks the next message, so the clinical path never runs in production. | **Ran** twice: graph (turn 2: no report) and `chat_stream` with real `save_session_progress`, mocked DB (turn 3 returns "already complete", no report saved). `agent_service.py:89`, `assessment_service.py:55` | Route on the supervisor decision itself (`Command(goto=...)` or a conditional edge reading `supervisor_decision.next_module`). Set `is_completed` only after the report is saved. | D22-01 |
| A2 | High | Safety = one regex before the graph. False positive on negation, false negative on indirect ideation, current message only, escalation not persisted, `RISK` module not forced. | **Ran** `safety.py:9-13`; **Code** `assessment_service.py` | Deterministic safety gate node on every turn + risk subgraph (section 6). | D22-02, 03, 16 |
| A3 | High | Routing, completion and diagnosis are LLM judgements with no rule trace. The supervisor's `confidence`, `rationale`, `stay_in_module` are dropped. `scid_criteria` is never filled. | **Code** `state.py:30`, `interview.py:51-55`, `agent_schemas.py:32-40,66-73` | Evidence ledger + decision tables + persisted decision trace (section 5). | D22-10 |
| A4 | High | 7 of 12 routable modules are placeholders; no psychosis screen; MDD module has no mania/psychosis rule-out. | **Code** `prompts/*_prompt.md`, `mdd_prompt.md` | Remove unimplemented modules from the routing table until built; build Bipolar and psychosis screens first. | D22-05, 06 |
| A5 | Med | Supervisor failure is fail-open (`None` decision, module unchanged). No turn cap. A bad LLM day gives an interview that never ends. | **Code** `interview.py:57-60` | Retry policy + deterministic fallback table + max turns. | D22-13 |
| A6 | Med | Summarizer appends instead of replacing; history and `SystemMessage`s grow every turn; cost and context grow with them. | **Ran** counts `[2,4,7,10,13,16]` | `RemoveMessage`, or a separate `summary` field; transcript formatter must label the summary. | D22-08 |
| A7 | Med | Report prompt placeholders never filled, so the report is a raw-transcript LLM guess with no escalation status. | **Ran** `clinical.py:47-61` | Build the report from the ledger and trace; LLM only phrases. | D22-09 |
| A8 | Med | One LLM chain and one temperature policy for all roles. Clinician speaks at temperature 0.7; extractor and supervisor at 0.0. All four providers can see all PHI. | **Code** `config.py:62-80`, `llm_client.py` | Per-role model policy (section 6.6); provider allow-list per data class. | D22-12, 15 |
| A9 | Med | Graph is compiled per request; closures inject LLM/DB; sync DB call inside an async node. | **Code** `graph.py:96-98`, `clinical.py:120-165` | Compile once at startup; use LangGraph runtime context for dependencies. | D22-15 |
| A10 | Med | Diagnostician indexes missing state keys outside `try`. | **Code** `clinical.py:74-75` | `state.get`, move into `try`. | D22-14 |
| A11 | Med | Patient age hard-coded "unknown". | **Code** `agent_service.py:106` | Derive an age band from `date_of_birth`. | D22-11 |

What is **good** and should be kept: injectable `llm_factory` / `session_factory` (testable with a fake LLM, 54 tests exist), structured outputs for extractor and supervisor, prompt files kept apart from code, ownership and consent checks on the endpoint, a deterministic path in front of the LLM (right idea, thin implementation), and a Postgres checkpointer keyed by `session_id`.

---

## 4. Architecture options, judged against the base rule

The base rule (`AGENTS.md`): *deterministic safety path, auditable decisions, AI is not a doctor, patient data is the patient's.* Each option is scored 1-5 (5 best).

| Criterion | A. Today: LLM supervisor + persona | B. Deterministic state machine, LLM only extracts and phrases | C. Hierarchical subgraphs per module, LLM supervisor routes | D. Decision tables (DMN-style) over an evidence ledger, driving B/C | E. Autonomous multi-agent (agents with tools, negotiate) |
|---|---|---|---|---|---|
| Deterministic safety | 1 | 5 | 3 | 5 | 1 |
| Auditable, replayable decisions | 1 | 4 | 3 | **5** | 1 |
| Clinical fidelity to DSM-5-TR criteria | 2 | 4 | 4 | **5** | 2 |
| Conversational naturalness | 4 | 2 | 4 | 4 (LLM phrases the planned item) | 4 |
| Cost / latency | 4 | 4 | 3 | 4 | 1 |
| Build effort | 5 (exists) | 3 | 3 | 2 | 2 |
| Fits LangGraph 1.3 | 4 | 5 | 5 | 5 | 3 |
| Fits "AI is not a doctor" | 2 | 4 | 3 | 5 | 1 |

**Recommendation: D, implemented as B inside C.** In plain words:

- **Subgraphs** (C) are the packaging: one safety subgraph, one interview subgraph, one synthesis subgraph. Per-disorder modules are data (item banks plus decision tables), not 12 hand-written prompts.
- **A deterministic engine** (B) decides *what is asked next* and *when to stop*, from the ledger.
- **Decision tables** (D) hold every routing/threshold rule as versioned data a clinician can read and sign off.
- The **LLM** is used for three jobs only: (1) phrase the next planned question warmly, (2) extract evidence from the patient's words into the ledger, (3) write narrative from the ledger. It never decides risk, completeness or a diagnosis.

Why not E: the evidence says LLMs align with clinicians at the extremes of suicide risk but are inconsistent in the middle (RAND / *Psychiatric Services* study; JMIR 2026 systematic review; see sources). A design where agents autonomously decide is the wrong place to put that weakness. Why not keep A: it is the design that produced D22-01, 02, 03 and has no replayable trace.

Research supports the split: DSM-5-aligned multi-agent interview work (DSM5AgentFlow) links each answer to a criterion and gives a step-by-step rationale; neuro-symbolic work turns DSM-5-TR criteria text into rules that a logic engine applies, giving interpretable outputs; criterion-level evidence extraction (EGDR) pairs extraction with logical reasoning. None is a validated product for Pakistan, so treat them as design support, not proof of safety.

---

## 5. Decision models for routing and explainability

### 5.1 What gets modelled

| ID | Decision | Today | Proposed owner | Hit policy |
|---|---|---|---|---|
| DM-1 | **Risk tier** per turn (`none`, `watch`, `elevated`, `acute`) | regex + supervisor guess | Rules over: deterministic matches, structured risk classifier output (can only raise the tier), C-SSRS item answers, recent-window history | UNIQUE (one tier; overlapping rows are a test failure) |
| DM-2 | **Next module** | LLM free text | Rules over ledger domain scores + Level-1 style screening answers | PRIORITY: risk > bipolar/psychosis rule-out > highest endorsed domain |
| DM-3 | **Module completeness** | prompt text ("complete when ...") | Rules over mandatory criteria having a status other than `not_assessed` | UNIQUE |
| DM-4 | **Interview completeness** | LLM says `COMPLETE` | Rules: all triggered modules complete, rule-out screens done, risk assessed, or max-turn cap reached | FIRST (ordered, documented) |
| DM-5 | **Screen result per disorder** (`screen_positive`, `subthreshold`, `not_met`, `insufficient_evidence`) | LLM `DiagnosisOutput` | Decision table per disorder over criterion statuses (DSM report, section 5) | UNIQUE per disorder; COLLECT across disorders |
| DM-6 | **Handoff priority** to specialists | none | Rules over risk tier + screen results | PRIORITY |
| DM-7 | **Specialist match score** | `_score_specialist` (already deterministic) | Keep; log the inputs | n/a |

Hit-policy note: DMN's single-hit policies (UNIQUE, ANY, FIRST, PRIORITY) and COLLECT behave differently; FIRST depends on row order and is considered weaker practice, so it is limited to DM-4 where order is the point. A unique-hit policy lets a test prove no two rows ever fire together.

### 5.2 Evidence ledger (replaces the empty `scid_criteria`)

One entry per criterion per session:

```
criterion_id      "MDD.A.2"                  # stable ID from the catalog, not DSM text
status            met | not_met | uncertain | not_assessed
strength          explicit | inferred | third_party | contradicted
evidence          [{turn: 7, quote: "<<=200 chars patient words>>"}]   # PHI: stored in session, never logged
asked_count       2
updated_by        "extractor@v3" | "rule:DM-3" | "specialist:<id>"
```

Rules for the extractor: it may only set `explicit` when the patient said it; it may never set `met` from its own inference (`inferred` is allowed only to propose a next question). Quotes keep the patient's own words, so a specialist can verify. `confidence` floats from LLMs are **not** used for decisions; ordinal `strength` is, because raw LLM confidence is uncalibrated.

### 5.3 Decision trace (the explainability record)

Every decision node appends one record, persisted with the session:

```
{ "turn": 7, "decision": "DM-2", "table": "routing", "table_version": "2026.1",
  "rule_id": "R-04", "inputs_digest": "sha256:...", "inputs": {"mdd_core_met": true, "mania_screen": "not_assessed"},
  "output": {"next_module": "BIPOLAR_SCREEN"}, "alternatives_blocked": ["MDD"], "llm_involved": false }
```

Properties: **replayable** (same inputs plus same table version give the same output), **PHI-light** (inputs are statuses, not quotes), **versioned** (table version and prompt hash in every record), and **auditable by a clinician** without reading code. The patient never sees it; the specialist sees a short rendering ("MDD screen positive: A1, A2, A4, A6, A8 met; duration 3 weeks; mania screen negative").

### 5.4 Example: routing table (illustrative; clinical sign-off required)

| Rule | Risk tier | Mania/psychosis screen | MDD core (A1 or A2) | Anxiety domain | Next |
|---|---|---|---|---|---|
| R-01 | `acute` | any | any | any | `RISK_SUBGRAPH` (no other module) |
| R-02 | `elevated` | any | any | any | `RISK_ASSESS` then resume |
| R-03 | `none/watch` | `not_assessed` | endorsed | any | `BIPOLAR_PSYCHOSIS_SCREEN` |
| R-04 | `none/watch` | `negative` | endorsed | any | `MDD` |
| R-05 | `none/watch` | `positive` | any | any | `BIPOLAR` (MDD diagnosis suppressed) |
| R-06 | `none/watch` | `negative` | not endorsed | endorsed | `GAD`/`PANIC`/... by domain |
| R-07 | `none/watch` | `negative` | not endorsed | not endorsed | `SCREEN_NEXT_DOMAIN` or `COMPLETE` |

Governance: tables live in the repo as data (YAML/JSON), each change is a reviewed PR with clinician sign-off recorded in the PR, and each table has golden tests (case inputs to expected output). A table-lint test checks completeness (every input combination has a row) and overlap (no two UNIQUE rows match).

### 5.5 What the LLM is still allowed to decide

Wording, empathy, paraphrase, which of several equivalent phrasings to use, narrative summary, and *proposing* evidence. Everything else above is a rule. Where the LLM proposes something a rule rejects, the rejection is logged (useful as an eval signal).

---

## 6. Target LangGraph design (proposal)

All APIs below exist in the installed versions (checked by import: `Command` has `update`, `resume`, `goto`, `graph`; `interrupt`, `Send`, `RetryPolicy`, `CachePolicy` in `langgraph.types`; `RemoveMessage` in langchain-core 1.9.6; `StateGraph` accepts `context_schema`; `add_node` accepts `retry_policy`, `error_handler`, `timeout`). The docs also warn that `interrupt` loops must be deterministic, and one open issue reports a subgraph's parent node re-running on resume (docs and issue 4796: treat as a thing to test in a spike, not a settled fact).

### 6.1 Graph

```
START
  |
  v
safety_gate  (pure code, every turn; reads current msg + last N turns; negation-aware;
              optional LLM classifier may only RAISE the tier)           -> DM-1
  |-- acute  ----> crisis_response (templated, verified helplines) -> persist risk flag, notify -> END
  |-- elevated --> risk_subgraph (C-SSRS screener items, scripted, deterministic scoring)
  |                   -> interrupt(handoff) when tier >= high, resume after human/system ack
  v
interview_subgraph
    evidence_extractor (LLM, structured, ledger updates only)
      -> decision_engine (pure code: DM-2, DM-3, DM-4; appends trace)
      -> question_planner (pure code: picks next item ID from item bank)
      -> clinician_phraser (LLM, temperature low; given ONE item + tone rules)
      -> output_guard (rules + small classifier: no diagnosis, no advice, one question,
                       risk language; on fail -> templated item text)
  |-- not complete --> END (stream guarded text)
  v (complete, via Command(goto="synthesis"))
synthesis_subgraph
    report_builder (template from ledger + trace; LLM narrates only)
      -> screen_evaluator (DM-5 tables)
      -> specialist_review_gate  interrupt()  -- status = pending_review
      -> (after release) patient_safe_summary + treatment_planner (psychoeducation, guideline-bound)
      -> specialist_matcher (DM-7)
```

### 6.2 State (typed, split by owner)

`messages` (with `RemoveMessage` trimming), `ledger`, `risk` (`tier`, `history`, `c_ssrs`), `plan` (`active_module`, `item_queue`), `trace` (append-only), `meta` (`dsm_catalog_version`, `table_versions`, `prompt_hashes`, `model_ids`), `outputs` (`screen_results`, `report`, `patient_summary`). `SupervisorDecision` and `SupervisorOutput` collapse into one Pydantic model. A new JSON column set on `AssessmentSession` (ledger, trace, risk) is a **schema change that needs your permission (D-10)**.

### 6.3 LangGraph features used and why

| Feature | Use |
|---|---|
| `Command(goto, update)` | Decision nodes return the state update and the next node together; removes the "flag read before set" class of bug (A1). |
| Subgraphs | Safety/risk, interview, synthesis; each tested alone with its own state schema. |
| `interrupt()` + checkpointer | Specialist-review gate and risk handoff. Needs the Postgres checkpointer already in place. |
| `RemoveMessage` | Real summarisation (A6). |
| `context_schema` (runtime context) | Inject LLM factory, DB session factory, table versions; replaces closure wrappers `_bind_llm`/`_bind_session` (A9). |
| `retry_policy`, `timeout`, `error_handler` | Deterministic fallback when an LLM node fails (A5) instead of silent `None`. |
| Custom stream writer | Emit typed SSE events (`token`, `risk`, `complete`, `pending_review`) after the guard; stop streaming raw tokens straight from the model. |

### 6.4 Per-role model policy

| Role | Model class | Temperature | Providers allowed (PHI) |
|---|---|---|---|
| evidence_extractor | small, structured-output reliable | 0.0 | allow-listed, zero-retention terms |
| clinician_phraser | mid | 0.2-0.3 | same |
| output_guard classifier | small | 0.0 | same |
| report narrator | mid | 0.0 | same |
| safety classifier (raise-only) | small | 0.0 | same |

Free-tier or training-eligible endpoints are never allowed for clinical text (D22-12, P-10).

### 6.5 Migration path (phases, each TDD, RED first)

| Phase | Content | Needs permission |
|---|---|---|
| 0 | Fix bugs in place: D22-01, 02, 03, 08, 09, 14. Two-turn graph test + service test first. | no |
| 1 | `safety_gate` + risk tier table + verified helplines + crisis persistence. | schema if risk flag column added |
| 2 | Ledger and catalog (MDD + GAD + PTSD first); extractor writes ledger; trace persisted. | **yes** (JSON columns / migration) |
| 3 | Decision engine + question planner; LLM becomes phraser; output guard. | no |
| 4 | Synthesis subgraph, specialist review gate, patient-safe summary endpoint. | maybe (status column) |
| 5 | Remaining modules (Bipolar, psychosis, panic, social anxiety, OCD, ADHD, substances, eating) as data. | no |
| 6 | Evaluation harness: golden transcripts, simulated patients, red-team suite, drift monitoring. | no |

Phase 0 is safe to start immediately and fixes the worst defects without any design change.

### 6.6 Risks of the target design

- A rules-driven interview can feel robotic; mitigate with the phraser and by letting the patient's free narrative fill several ledger items at once (the extractor reads the whole turn, not one question).
- Decision tables need clinician time. Without a named clinical owner they will rot. This is the single biggest non-technical dependency.
- Subgraph interrupt semantics must be spiked before committing (see the open issue above).

---

## 7. Proposed decisions to log (not decided)

Added to `sprint/decisions.md` as **proposals** (P-19 also notes it would change D-22 point 4, which you decided): P-13 (engine direction: LLM talks, rules decide), P-14 (decision tables as versioned data with clinician sign-off), P-15 (remove placeholder modules from routing now), P-16 (patients do not see diagnosis/differential; patient-safe summary only), P-17 (provider allow-list for clinical text), P-18 (named clinical owner and helpline verification), P-19 (change D-22 point 4: confirming question plus `risk_hold`, and actually persist the flag).

---

## 8. Sources

- LangGraph interrupts / human-in-the-loop: https://docs.langchain.com/oss/python/langgraph/interrupts and https://docs.langchain.com/oss/python/langgraph/human-in-the-loop ; subgraph-resume issue: https://github.com/langchain-ai/langgraph/issues/4796
- LangGraph message deletion (`RemoveMessage`): https://langchain-ai.github.io/langgraph/how-tos/memory/delete-messages
- LLM vs clinicians on suicide-risk (RAND / Psychiatric Services): https://www.rand.org/pubs/external_publications/EP71040.html ; clinical safety of LLMs on high-risk disclosures: https://arxiv.org/pdf/2509.08839 ; JMIR 2026 review: https://www.jmir.org/2026/1/e103517/PDF
- DSM-5 multi-agent interview (DSM5AgentFlow): https://arxiv.org/html/2508.11398v2 ; LLM-to-rules interpretable diagnosis: https://arxiv.org/pdf/2501.07653 ; criterion-level evidence and logic (EGDR): https://arxiv.org/pdf/2511.17947
- DMN hit policies: https://docs.oracle.com/en/cloud/paas/application-integration/decision-modeling/hit-policies.html ; formal semantics: https://arxiv.org/pdf/1603.07466 ; WHO SMART guidelines use DMN-style tables: https://worldhealthorganization.github.io/smart-hiv/decision-logic.html
