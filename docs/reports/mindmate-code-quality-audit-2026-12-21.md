# MindMate Backend: Code Quality Audit (SOLID, DRY, YAGNI)

| | |
|---|---|
| **Date** | 2026-12-21 |
| **Standard** | `.agents/skills/rules/coding-guidelines.md` and `engineering_standards.md` (SOLID, DRY, KISS, YAGNI, Ponytail ladder, nesting <= 3, cognitive complexity <= 15, type hints, no magic values, no dead code) |
| **Scope** | All of `app/` (47 Python files, ~3,480 lines), `seed_data.py`, `pyproject.toml`, `alembic/` |
| **Method** | Manual read plus tooling: `ruff 0.17.8` (rule `F`, and `C901` at threshold 8), a custom Python AST scan (unused definitions, function length, nesting depth, missing return types), and `grep` counts of repeated patterns. |
| **Not done** | The app was not run and there are no tests, so none of the refactors below are safe yet (see section 8). Functional bugs are in the companion report `mindmate-audit-2026-12-21.md` (IDs `D21-xx`). Finding IDs here are `CQ-xx`. |

> **Update (2026-12-22) — Refactor steps 1–7 complete & verified:**
> - **Step 1 (`T26-1`, YAGNI `CQ-29`–`CQ-34`):** Removed `app/core/logging_config.py`, unused schemas/enums/config/methods, and `passlib`; added missing direct deps (`langgraph`, `langchain-openai`, `langchain-core`, `bcrypt`, `python-dotenv`, `alembic`); upgraded all packages to latest (`fastapi 0.168.4`, `sqlalchemy 2.1.10`, `pydantic 2.14.4`, `starlette 1.11.2`, `pytest 9.2.0`). `uvx ruff check app --select F` → **0 findings** (down from 47).
> - **Step 2 (`T26-2`):** Disposable Postgres test harness (`tests/conftest.py` + `FakeLLM`) created and expanded to **50 passing tests** across 8 files.
> - **Step 3 (`T26-3`, DRY `CQ-01`–`CQ-06`):** Added `app/db/helpers.py` (`active()`, `apply_update()`), `Specialist.publicly_available_criteria()`, `CurrentUser`, `_current()` dependency factory, and `USERTYPE` enum consistency.
> - **Step 4 (`T26-4`, DIP `CQ-12`, `CQ-25`–`CQ-27`):** Injected optional `db`/`session_factory` (`AssessmentService`, `specialist_matcher_node`), `llm_factory` (`build_mindmate_graph`), table-driven `@lru_cache` LLM chain (`llm_client.py`), and `Mailer` protocol (`app/services/mailer.py`).
> - **Step 5 (`T26-5`, SRP `CQ-10`, `CQ-11`, `CQ-16`, `CQ-20`, `CQ-21`, `CQ-22`):** Split `graph.py` into `prompts.py`, `nodes/interview.py`, `nodes/clinical.py`, and wiring-only `graph.py`; added bulk `ForumService.format_questions_response()` (N+1 eliminated); moved role lookup tables and thin guards to routers/services; moved appointment email post-commit (`CQ-19`).
> - **Step 6 (`T26-6`, `CQ-07`, `CQ-09`, `CQ-13`):** Merged agent/LLM config into single `app/core/config.py::Settings` (re-export shim in `app/agents/core/config.py`), removed duplicate `logging.basicConfig`, added `app/api/v1/pagination.py` (`MAX_PAGE_SIZE=100`), and centralized OTP issuance/verification in `app/services/otp_service.py`.
> - **Step 7 (`T26-7`, `CQ-15`):** Decision `D-22` recorded (`is_deleted` + `account_status`/`status` authoritative; `is_active` deprecated without destructive drop).
> - **Remaining low-priority hygiene:** Full return-type annotation sweep (`CQ-36`) for Story 26 formal closeout.
> - *The sections below remain unchanged as the original 2026-12-21 baseline snapshot.*

---

## 1. Summary

The codebase is small and readable, and its layering is a good start: routers call services, services take the DB session as a parameter, schemas are separated by audience, and prompts live outside the code. The problems are **repetition and concentration**:

- **DRY is the weakest area.** The same rules are re-implemented in several places, and the copies have drifted apart. Two real bugs trace straight back to this: "approved specialist" is checked five different ways (D21-09, D21-11), and the soft-delete filter `is_deleted == False` is hand-typed 15 times and was forgotten in several lookups (D21-14).
- **SOLID: SRP and DIP are the main gaps.** `graph.py` does everything in 365 lines (prompt loading, nine nodes, a database query, graph wiring). Routers contain business rules. Services open their own database sessions and call global singletons (`SessionLocal`, `email_service`, `get_llm()`), which makes them impossible to fake in tests and caused the "progress is never saved" kind of problems.
- **YAGNI: about 300 lines of dead or speculative code**: an unused 131-line logging module, unused schemas, enums, config fields, a Redis setup, and an unused dependency.

| Principle | Score (0-5) | One-line reason |
|---|---|---|
| S: Single responsibility | 2 | `graph.py`, `AgentService`, `PatientService`, routers with business logic |
| O: Open/closed | 2.5 | Role `if/elif` chains in 4 places; module routing is a good counter-example |
| L: Liskov | 4 (low relevance) | No inheritance hierarchies; one watch item (`get_llm()` return type) |
| I: Interface segregation | 3 | Response schemas well split; services are fat static-method bags |
| D: Dependency inversion | 2 | Hard-wired singletons and `SessionLocal()` inside services and graph |
| DRY | 2 | 14 repeated patterns, several already causing bugs |
| YAGNI | 2.5 | ~300 lines dead or speculative, 47 ruff findings |
| KISS / hygiene | 3 | Short functions overall; 4 functions nest 4 deep; 31% lack return types |

**Counts:** 38 findings (DRY 15, SOLID 13, YAGNI 6, other guideline checks 4).

---

## 2. Tooling results

| Check | Result |
|---|---|
| `ruff --select F` | **47 findings** (46 auto-fixable): 45 unused imports, 1 unused variable (`primary`, `graph.py:279`), 1 redefinition (`EmailStr`, `config.py:6`). Note: the six model imports in `app/main.py:11-15` are intentional (they register models with `Base.metadata`) and should carry `# noqa: F401` and a comment instead of being deleted. |
| `ruff C901` (> 8) | Only 2 functions: `AssessmentService.save_session_progress` (10), `ForumService.format_question_response` (9). **Cognitive complexity limit (15) is met everywhere.** |
| Function length | Longest: `get_llm` 65 lines, `setup_logging` 56 (dead code), `save_session_progress` 49, `create_appointment` 44, `get_patient` 43, `login` 42. |
| Nesting depth (limit 3) | **4 functions break it:** `patients.get_patient` (`patients.py:52`), `auth.login` (`auth.py:16`), `forum.format_question_response` (`forum.py` service, `:151`), `streaming_service.stream_events`. |
| Missing return type hints | **38 of 123** functions (31%). |
| Unused definitions (AST scan, false positives removed) | 17 items, section 5. |

---

## 3. DRY: Don't Repeat Yourself

Severity = impact on correctness and maintenance. "Caused" means a bug in the functional audit is a direct result of the duplication.

| ID | Sev | Duplication | Evidence | Fix |
|---|---|---|---|---|
| CQ-01 | **High** | "Active record" filter typed by hand 15 times (`is_deleted == False`). Several lookups forgot it. **Caused D21-04, D21-14.** | `grep` across `app/`; missing in `patient_service.py:15,25`, `admin_service.py:13,23`, `appointment.py` (`get_appointment`) | One helper: `active(query, Model)` or a `Model.active()` classmethod, and use it everywhere. |
| CQ-02 | **High** | "Is this specialist approved / bookable?" implemented 5 ways with different subsets: forum endpoint checks `approval_status` only; forum service checks `is_verified` and `account_status`; directory checks all four; graph matcher checks only `approval_status` (as the string `"approved"`); booking checks nothing. **Caused D21-09, D21-11.** | `endpoints/forum.py:112`, `services/forum.py:91-99`, `specialist_service.py:70-76`, `graph.py:286`, `appointment.py:19` | One predicate on the model, for example `Specialist.is_publicly_available` (SQL expression) used by directory, forum, booking and matcher. |
| CQ-03 | Med | Three near-identical dependency functions (`get_current_patient`, `_specialist`, `_admin`): decode UUID, query by id and `is_deleted`, raise 404/403. About 55 lines that differ only in the model and role string. | `deps.py:34-89` | One factory: `_current(model, role)`; the three become one-liners. Also check `is_active`/`account_status` once (fixes D21-04 in one place). |
| CQ-04 | Med | The token's user id is converted to `UUID` by hand at 12 sites. | `grep UUID(current_user...)` in `forum.py`, `appointments.py`, `patients.py`, `specialists.py` | Make the dependency return a small `CurrentUser(id: UUID, role: USERTYPE)` object. |
| CQ-05 | Med | Role strings are compared as raw literals (7 sites: `user_role == "admin"`, `"patient"`, `"specialist"`) and as `USERTYPE.X.value` (9 sites) and as `USERTYPE.X` (str-enum, works by luck). Three styles for one concept. | `appointment.py` service, `appointments.py`, `forum.py`, `patients.py` | Use `USERTYPE` members only (it is a `str` enum). |
| CQ-06 | Med | Update-from-schema loop copy-pasted 4 times: `for f, v in data.model_dump(exclude_unset=True).items(): setattr(obj, f, v)`. | `patient_service.py:68`, `admin_service.py:49`, `specialist_service.py:87`, `appointment.py:114` | A small `apply_update(obj, schema)` helper, which can also reject privileged fields in one place. |
| CQ-07 | Med | "Create OTP, store on row, email it" repeated in patient and specialist registration. | `patient_service.py:41-58`, `specialist_service.py:17-47` | One `OtpService.issue(user)`; needed anyway for story 03 (verify, resend, expiry). |
| CQ-08 | Med | Login branches per role with the same 5 lines, plus three `get_*_by_email` lookups. | `auth.py:21-40`, `patient_service.py:24`, `admin_service.py:23`, `specialist_service.py:58` | A role-to-lookup mapping, or one `get_by_email(db, role, email)` that applies the active filter (CQ-01). |
| CQ-09 | Med | Pagination written 6 ways and exposed two ways: `skip/limit` (patients, specialists, admins) and `page/page_size` (forum, appointments, assessments). No maximum on any. | `grep .offset(`, endpoint signatures | One `Pagination` dependency with a maximum page size. |
| CQ-10 | Low | Transcript string `"Patient: ... / Clinician: ..."` built 3 times in the graph (4th inline loop in `supervisor_node`). | `graph.py:93, 170, 200, 225` | `format_transcript(messages)` helper. |
| CQ-11 | Low | Pakistan time `datetime.now(timezone(timedelta(hours=5)))` twice; "UTC+5" hard-coded. | `graph.py:75, 127` | One `pk_now()` and a named constant or `zoneinfo("Asia/Karachi")`. |
| CQ-12 | Med | Four copy-pasted `ChatOpenAI(...)` blocks, differing only in key, URL, model and timeouts. One 65-line function. | `llm_client.py:19-84` | Table-driven: a list of provider configs mapped to clients, then `.with_fallbacks(rest)`. Also removes the clients being rebuilt on every node call. |
| CQ-13 | Med | **Two `Settings` classes** that both read `.env`: `app/core/config.py` and `app/agents/core/config.py`. Two `logging.basicConfig` calls (`main.py:19`, `config.py:14`). Two session helpers (`get_db`, `get_sync_db_session`) with identical bodies. | files named | One settings object (sections for app, DB, LLM). One logging setup. Delete the duplicate session helper. |
| CQ-14 | Low | `get_db` imported two ways (`app.db.session` in 5 files vs `deps.get_db` in 3). | `grep get_db` | Pick one import path (through `deps`). |
| CQ-15 | Med | **Duplicated domain knowledge in the schema:** `Patient.is_active` plus `account_status`; `Admin.is_active` plus `status`; every user table also carries `is_deleted`. Three flags for "can this person act". Also a constant `user_type` column on each user table. | `models/patient.py`, `models/admin.py`, `models/specialist.py` | Decide one source of truth (sprint decision P-12). Needs migration permission (D-10). |

---

## 4. SOLID

### S: Single Responsibility

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| CQ-16 | **High** | `graph.py` has at least six reasons to change: prompt loading, module/prompt map, 9 node implementations, a direct database query inside `specialist_matcher_node`, conditional edges, graph construction and checkpointer wiring. | `graph.py` 365 lines, nodes at 70-310 | Split into `agents/prompts.py`, `agents/nodes/*.py` (one file per node group), `agents/graph.py` (wiring only) and a `SpecialistMatchingService`. |
| CQ-17 | Med | `PatientService` mixes four jobs: credential lookup, profile CRUD, assessment listing, and specialist-patient association. | `patient_service.py:12-122` | Move assessment queries to `AssessmentService`; association to an `AccessPolicy`. |
| CQ-18 | Med | `AgentService.chat_stream` builds graph input, streams, and persists; it also takes a `db` it never uses. | `agent_service.py:25-65` | Separate `build_input()`, stream, `persist_progress()`. |
| CQ-19 | Med | `AppointmentService.update_appointment` is "set fields + create meeting link + load users + send email" in one method, run before the commit. | `appointment.py:85-117` | Status change in the service; link and email as separate collaborators called afterwards. |
| CQ-20 | Med | `format_question_response` mixes querying and formatting and causes **N+1 queries**: one author query per question and one specialist query per answer (a page of 20 questions triggers 40+ queries). | `services/forum.py:151-187` | Load authors and specialists in bulk (join or `IN`), then format. |
| CQ-21 | **High** | **Business rules live in routers:** role dispatch in `get_patient` (43 lines, depth 4), the approved-specialist rule in `forum.create_answer`, status permissions in `appointments.update_appointment`, role dispatch in `auth.login`. Routers should only translate HTTP. | `patients.py:52`, `forum.py:112`, `appointments.py:66-76`, `auth.py:16` | Move rules to services or policy functions; router stays thin and testable. |

### O: Open/Closed

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| CQ-22 | Med | Adding a role (say `moderator`) means editing at least four `if/elif` chains (login, `get_patient`, `list_appointments`, appointment ownership). | `auth.py`, `patients.py`, `appointment.py` | Lookup tables (role to model/service) and policy objects. |
| Good | | `MODULE_PROMPT_FILES` (`graph.py:46`) lets a new clinical module be added by data (prompt file plus a map entry plus a supervisor schema value). Keep this pattern. | | |

### L: Liskov Substitution
No class hierarchies exist beyond the `BaseModel` mixin, so there is no real LSP violation. **Watch item (CQ-23, Low):** `get_llm()` returns a `RunnableWithFallbacks`, but callers treat it like a chat model (`.with_structured_output`, `.ainvoke`). If a fallback wrapper behaves differently (for example structured output on fallbacks), nodes break at runtime. Needs a runtime test. **Naming smell:** the mixin `BaseModel` (`models/base.py`) has the same name as Pydantic's `BaseModel`; rename to `AuditMixin` or `SoftDeleteMixin`.

### I: Interface Segregation
Positive: schemas are split by audience (`PatientResponse` vs `PatientSpecialistView`, `SpecialistListResponse` vs `SpecialistDetailResponse`); this is good ISP. Negative (CQ-24, Low): services are bags of static methods, so any caller depends on the whole class (`PatientService` has 9 methods). Splitting per CQ-17 fixes this.

### D: Dependency Inversion

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| CQ-25 | **High** | Services open their own sessions with `SessionLocal()` instead of receiving one: `AssessmentService.save_session_progress` and `specialist_matcher_node`. This bypasses the request transaction, hides failures (swallowed), and cannot be redirected to a test database. Related to D21-02. | `assessment_service.py:23`, `graph.py:284` | Pass a session (or a session factory) in. |
| CQ-26 | **High** | `get_llm()` is called directly inside every node (7 call sites) and rebuilds four `ChatOpenAI` clients each time. Nodes cannot be given a fake LLM, so the graph is untestable without real API keys. | `graph.py:71, 157, 173, 202, 227, 240, 258` | Build the graph with an injected `llm_factory` (`build_mindmate_graph(checkpointer, llm_factory, specialist_repo)`); cache clients. |
| CQ-27 | Med | `email_service` is a module-level singleton imported by three services; tests cannot swap it, and email failure is silent. | `appointment.py:13`, `patient_service.py:9`, `specialist_service.py:8` | Inject (FastAPI dependency or constructor) behind a tiny `Mailer` protocol. |
| CQ-28 | Med | Global `settings` imported in 11 modules; `CheckpointManager` keeps class-level global state. | grep | Acceptable for settings; for the checkpointer use an app-lifespan resource (`app.state`). |

---

## 5. YAGNI: dead or speculative code

All verified by an AST scan plus `grep` (referenced once = definition only). Roughly 300 lines (131 of them are the unused logging module).

| ID | Item | Where | Action |
|---|---|---|---|
| CQ-29 | **Entire module never imported:** `logging_config.py` (131 lines: `setup_logging`, `get_logger`) | `app/core/logging_config.py` | Delete, or use it instead of the two `basicConfig` calls (CQ-13). |
| CQ-30 | Unused code: `get_sync_db_session` (`db/session.py:43`), `PIAState` and `DAState` (`agent_schemas.py:45,64`; `MindMateState` replaced them), `SessionResponse` (`agent_schemas.py:149`), `AssessmentSessionCreate` (`schemas/patient.py:64`), `ForumService.get_answers` (`forum.py:124`), `StreamingService.create_streaming_response` (`streaming_service.py:34`), `get_fallback_llm` ("legacy wrapper", `llm_client.py`) | | Delete. |
| CQ-31 | Unused config: `async_database_url` (`config.py:126`), `redis_url` and all four `REDIS_*` fields, `ADMIN_REGISTRATION_KEY` and `_HASH` (read nowhere), `SUMMARIZE_EVERY_N`, `INITIAL_MODULE` (documented in `.env.example` and README but the code hard-codes `5`/`4` in the summarizer and `"ONBOARDING"`), plus the `.env.example` entries | `core/config.py`, `agents/core/config.py`, `.env.example` | Delete, or wire in (the admin key is a security fix for D21-08; the summarizer values should become settings). |
| CQ-32 | Unused enums: `PaymentMethodEnum`, `UrgencyLevelEnum`, `EmailVerificationStatusEnum`, `DocumentTypeEnum`, `TherapyMethodEnum` (`models/enums.py:42,51,81,88,97`); `LanguageEnum` is imported in `models/patient.py` but never used | | Delete now; re-add when payments (story 24) or typed documents arrive. |
| CQ-33 | Unused dependency: `passlib[bcrypt]` is in `pyproject.toml`; the code calls `bcrypt` directly. And `langgraph`, `langchain-openai`, `bcrypt`, `python-dotenv` are used but **not** listed (D21-15). | `pyproject.toml` | Swap the dependency list to match reality. |
| CQ-34 | 45 unused imports, one unused variable and one redefinition (ruff), including the `primary` computation in `specialist_matcher_node` that was meant to drive matching but is never used. | 47 sites | `ruff --fix`, then either use `primary` or delete it. |

Scaffolding that exists for a feature that is **not built**, kept deliberately: `EmailService.send_password_reset_otp` (needed by story 03), `AgentService.get_or_create_session_id` (async with two unused parameters; it is the stub that should create sessions, bug D21-02), `created_by`/`updated_by` columns (needed by story 21). Do not delete these; finish them.

---

## 6. Other guideline checks

| ID | Guideline | Finding |
|---|---|---|
| CQ-35 | Nesting <= 3 | Four functions reach depth 4 (section 2). All four are also in the SRP list, so splitting them fixes this. |
| CQ-36 | Type hints on all functions; avoid `Any` | 38 of 123 return types missing; endpoints return `Any`; several `Depends()` parameters untyped (`current_admin = Depends(...)`). |
| CQ-37 | No magic values | `5` and `4` in the summarizer, `[:3]` for matches, `pool_recycle=300`, `max_overflow=20`, `hours=5`, `0.7`, and the string `"approved"` instead of the enum (`graph.py:286`). |
| CQ-38 | Don't swallow exceptions; distinguish failures | 10 `except Exception` sites. Worst: `specialist_matcher_node` and `symptoms_extractor_node` return `{}` on any error, which hides real bugs (the UUID/JSON problem in D21-11 would never surface); `EmailService.send_email` returns `False` and no caller checks it; `save_session_progress` only logs. |

Other conventions: `id` shadows the builtin in route signatures; `skip/limit` and `page/page_size` mixed; endpoint `Optional[...]` style mixed.

---

## 7. What is good (keep)

- Clear folder layering (`api/`, `services/`, `schemas/`, `models/`, `agents/`).
- Services receive `db: Session` as a parameter (the right instinct; extend it to `AssessmentService` and the matcher).
- Audience-specific response schemas (privacy by design: `PatientSpecialistView`).
- `BaseModel` mixin gives every table `id`, timestamps and `is_deleted`.
- Prompts are external files, loaded by a small loader; modules are data-driven (`MODULE_PROMPT_FILES`).
- Structured outputs (`with_structured_output`) for every LLM output that drives logic.
- Cognitive complexity is within the limit everywhere (only two functions above 8).
- Config validators for `SECRET_KEY` length and DB password length.

---

## 8. Refactor plan

**Rule:** the project's TDD rule applies to refactors. There are no tests today, so **write characterization tests first**, then refactor under green (RED/GREEN/REFACTOR). The only changes safe without tests are the mechanical ones in step 1.

| Step | Work | Effort | Fixes |
|---|---|---|---|
| 1 | Mechanical clean-up: `ruff --fix` (45 imports), `# noqa` on the six model-registration imports, delete dead code (CQ-29 to CQ-32, CQ-34), swap `passlib` for the real dependency list (CQ-33, same as D21-15) | S | YAGNI findings |
| 2 | Characterization tests: auth, appointments, forum anonymity, patient views, fake-LLM graph run (needs CQ-26 first; start with a thin `llm_factory` parameter) | M | enables all below |
| 3 | DRY core: `active()` helper (CQ-01), specialist predicate (CQ-02), `CurrentUser` and role factory (CQ-03, 04, 05), `apply_update` (CQ-06) | M | D21-04, 09, 11, 14 |
| 4 | DIP: pass session into `AssessmentService` and matcher (CQ-25); `llm_factory` injection (CQ-26); `Mailer` (CQ-27) | M | D21-02, testability |
| 5 | SRP: split `graph.py` (CQ-16), thin routers (CQ-21), split `PatientService` (CQ-17), N+1 fix (CQ-20) | L | complexity, performance |
| 6 | Single `Settings` and logging (CQ-13), one pagination dependency (CQ-09), `OtpService` (CQ-07) | M | story 03, 20 |
| 7 | Schema flags clean-up (CQ-15). **Needs migration permission (D-10) and a user decision.** | M | |

Do the functional bug fixes (D21-01 to D21-05) and the refactor steps in the same order of the tests: write the failing test for the bug, fix it **in the already-deduplicated place** where possible (for example fix D21-04 once in `_current`, not three times in three getters).

---

## 9. Limits

- Static analysis only; nothing executed. Counts (15 `is_deleted` filters, 12 UUID parses, 38 of 123 hints) come from `grep` and AST scans of this commit.
- "Unused" means no other reference in `app/`, `alembic/` and `seed_data.py`. Anything used only by an external consumer (for example a frontend reading an enum) would not show up; there is no frontend in this repo.
- Severity reflects effect on correctness and change cost, not time to fix.
