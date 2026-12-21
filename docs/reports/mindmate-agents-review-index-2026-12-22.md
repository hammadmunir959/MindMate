# MindMate Agents and Main Engine Review: Index (2026-12-22)

Review of `app/agents/` and the engine around it, with online research, an advisor review, and reproduction runs (fake LLM, LangGraph 1.3.5). **No repo code was changed.** Bugs are in `sprint/bugs/dec-22.md` (D22-01 to D22-16). Proposals are in `sprint/decisions.md` (P-13 to P-18); none is a decision yet.

| Report | Read it for |
|---|---|
| `mindmate-architecture-agents-2026-12-22.md` | Is it really multi-agent, option comparison, **decision models** (risk, routing, completeness), evidence ledger, decision trace, target LangGraph design, migration phases |
| `mindmate-system-design-agents-2026-12-22.md` | Request path, concurrency, streaming guard, persistence, failure modes, privacy data flow, observability, tests |
| `mindmate-medical-agents-2026-12-22.md` | Clinical hazard log, suicide-risk pathway, instruments and licences, cultural and legal context (Pakistan), specialist workflow, validation plan |
| `mindmate-dsm5-implementation-2026-12-22.md` | How to encode DSM-5-TR (criterion catalog, ledger, decision tables, hierarchy, coding, versioning), conformance gaps, backlog |

## Top findings (all in the bug file)

1. **Clinical path never runs end to end** (D22-01, reproduced through the real `AgentService.chat_stream` with a mocked DB over 3 turns). Report, diagnosis, plan, specialists are unreachable because completion is read before it is set, `is_completed=True` is saved, and the D21-12 guard then blocks the next message.
2. **Crisis detector** fires on negation and misses indirect ideation (D22-02, 03, reproduced); helpline numbers unverified (D22-04).
3. **Patient sees the AI's diagnosis and plan directly** (D22-07), against the base rule.
4. **7 of 12 routable modules are empty placeholders**, no psychosis screen, and the MDD module lacks DSM-5-TR criteria D and E (D22-05, 06).
5. **Summarizer does not compress** (D22-08, reproduced) and the **report prompt's placeholders are never filled** (D22-09, reproduced).
6. **No explainability trail** (D22-10): `scid_criteria` empty, supervisor confidence and rationale discarded.

## Recommended direction

"LLM talks and reads, rules decide": evidence ledger per criterion, versioned decision tables for routing, risk and completeness, deterministic safety gate and risk subgraph, specialist review gate before clinical content reaches the patient.

## Start without any design change (Phase 0)

D22-01, 02, 03, 08, 09, 14, 16, plus verified helplines (D22-04) and removing unimplemented modules from routing (D22-05). Each starts with a failing test.

## Needs your permission or decision

- Any schema or migration (ledger, trace, risk events, `pending_review` status): D-10.
- P-13 to P-19 in `sprint/decisions.md`. **P-19 would change a decision you already made (D-22 point 4, crisis = fixed message + flag):** the "+ flag" half of D-22 was never implemented (escalation is not persisted; D21-05/D21-26 are marked Fixed), and my reports propose replacing the hard stop on possible hits with a confirming question.
- Named clinical owner for rule sign-off, legal advice (s.325 restored by the Federal Shariat Court on 2026-05-18, appeal reported), licence checks (SCID naming, DSM text, instruments, DSM-5-TR Level 1 modification), provider terms (P-10).

## Limits of this review

- Not a clinician. Clinical rules are proposals. DSM facts are paraphrased from background knowledge and flagged **Memory**; verify against the licensed manual.
- Not verified: Umang helpline number, `1122`/`15` availability, ASRS, AUDIT-C, MDQ, SCOFF, EPDS licences, NICE NG222 content, September 2025 DSM-5-TR update body, Pakistani mental health statutes, Qwen/DashScope data terms, psycopg-pool 3.3 constructor behaviour.
- Reproductions use a fake LLM; real model behaviour will differ in wording, not in the graph-routing and message-handling defects.
