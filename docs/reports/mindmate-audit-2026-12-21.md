# MindMate Backend: Audit Report

| | |
|---|---|
| **Date** | 2026-12-21 |
| **Repo** | `hammadmunir959/MindMate`, branch `main`, 1 commit (`8b479de`) |
| **Scope** | Whole repository (`app/`, `alembic/`, config, README, seed) |
| **Method** | Static code review only. The app was **not run** (no dependencies installed, no database, no LLM keys). `python -m compileall` passes. |
| **Evidence label** | Every finding is "Code" evidence (read, not reproduced) unless it says otherwise. |
| **Detail files** | Bugs: `sprint/bugs/dec-21.md` (30 items, IDs `D21-xx`). Stories: `sprint/userstories/`. Decisions: `sprint/decisions.md`. |

> **Update (2026-12-22) — All 30/30 audit findings resolved & verified:**
> - **Patient safety (`D21-05`, `D21-26`):** Deterministic English + Roman Urdu self-harm/crisis detector with fixed Pakistan helpline response (`app/agents/safety.py`) short-circuits `AgentService.chat_stream` before any LLM call; `escalation` propagated in `context_manager_node`.
> - **Patient privacy & sessions (`D21-01`, `D21-02`, `D21-12`, `D21-13`, `D21-27`, `D21-30`):** `AssessmentSession` rows created in Postgres, strict owner check (`403`/`404`) on client-supplied `session_id`, completed sessions short-circuit without re-running clinical nodes, streaming errors sanitized, `ChatRequest.message` length bounded (`1..4000`), and anonymous forum `author_name` fixed to `"Anonymous"`.
> - **Auth & onboarding (`D21-03`, `D21-04`, `D21-07`, `D21-08`, `D21-14`):** `POST /api/v1/auth/verify-otp`, `/resend-otp`, `/forgot-password`, and `/reset-password` implemented via `OtpService`; `is_account_enabled()` enforced on login and protected routes (pending specialists allowed per `D-22`); `hashed_password=None` returns `401`; `POST /admins/setup-superadmin` locked by `X-Admin-Registration-Key`; `active()` soft-delete filter applied across lookups.
> - **Appointments & matching (`D21-06`, `D21-09`, `D21-10`, `D21-11`, `D21-24`, `D21-25`):** Soft delete (`CANCELLED` + `is_deleted=True`), future `scheduled_at`, specialist eligibility & `ACCEPTING_NEW_PATIENTS` check, `assessment_session_id` ownership check, `with_for_update()` row lock, strict status transition matrix, patient reschedule block, HTTPS-only `meeting_link`, and diagnosis-scored JSON-safe specialist matching.
> - **Database, build & CI (`D21-15`, `D21-16`, `D21-17`, `D21-19`, `D21-20`, `D21-21`, `D21-22`, `D21-23`, `D21-28`, `D21-29`):** Missing deps (`langgraph`, `langchain-openai`, `langchain-core`, `bcrypt`, `python-dotenv`, `alembic`) added and all packages upgraded to latest in `uv.lock`; 4-revision Alembic chain (`3d88cd490aeb` → `15f3686d5775` → `a1b2c3d4e5f6` → `b2c3d4e5f6a7`) verified on clean Postgres (`upgrade`/`downgrade`); `Base.metadata.create_all` removed from `app/main.py`; `/health` checks DB; `.github/workflows/ci.yml` added; `seed_data.py` hardened; `README.md` corrected.
> - **V1 stories added & completed (Phase A):**
>   - **Story 19 (Consent):** `patient_consents` table + `ConsentService` + `POST/GET /patients/me/consent`; `POST /api/v1/agent/chat` enforces active `ai_screening` consent (`403` without consent or after revocation).
>   - **Story 20 (Hardening):** `SecurityHeadersMiddleware`, PHI-safe request logging, and `RateLimitMiddleware` (`app/core/middleware.py`).
>   - **Story 21 (PHI Audit):** `phi_access_logs` table + `AuditService` covering `GET /patients/{id}`, `GET /patients/me/assessments`, `GET /patients/my-patients`, `PATCH /patients/{id}`, `POST /agent/chat`, `PATCH /admins/specialists/{id}/approval`, and `crisis_escalation_triggered`; SuperAdmin-only `GET /admins/audit-logs`.
>   - **Story 05 (Admin Approval):** `PATCH /api/v1/admins/specialists/{id}/approval` (admin-only, audited).
>   - **Story 00 (Soft Delete):** Removed `cascade="all, delete-orphan"` from `Patient.assessment_sessions`.
> - **Verification:** `uvx ruff check app --select F` → `All checks passed!` · `uv run pytest tests/ -v` → **54 tests** passing across 9 files on disposable Postgres (`mindmate_test`) with `FakeLLM` (zero external API calls).
> - *The sections below remain unchanged as the original 2026-12-21 baseline snapshot.*

---

## 1. Executive summary

MindMate is a FastAPI backend for an AI-assisted mental-health screening and care platform. A patient chats with a multi-agent LangGraph "clinician", gets a structured screening report, a treatment plan and three matched specialists, then books an appointment. A forum, specialist approval workflow and email notifications round it out.

**Verdict: a promising prototype, not ready for real patients.** The platform plumbing (auth, roles, appointments, forum) is reasonably structured. But the parts that matter most for a mental-health product are broken or missing:

1. **Patient safety:** self-harm escalation depends only on an LLM choosing the `RISK` module. There is no deterministic check, no stored flag, no notification (D21-05, D21-26).
2. **Patient privacy:** a client-supplied `session_id` is used as the LangGraph thread id with no ownership check, so one patient can reach another patient's AI conversation (D21-01).
3. **Core flow is broken:** assessment sessions are never created, so AI progress is never saved and assessment history is always empty (D21-02).
4. **Onboarding is broken:** there is no OTP verification endpoint, so nobody ever becomes verified and the public specialist directory is always empty (D21-03).
5. **Build and ops:** dependencies are incomplete, the first Alembic migration is empty, there are zero tests, and CI does not exist (D21-15, D21-23, D21-21).

Counts: 29 findings (9 High, 14 Medium, 6 Low); one of them (D21-21, tests ignored by `.gitignore`) is already fixed. 0 tests. 31 HTTP routes. About 3,500 lines of Python.

---

## 2. What MindMate is

- **Product:** screening and care platform for mental health, centred on Pakistan (default country, Pakistan Standard Time in prompts, local payment enums).
- **Users:** Patient, Specialist (psychiatrist, psychologist, counselor, therapist, social worker), Admin and Super Admin.
- **It is not a diagnostic tool.** The AI produces screening output for specialist review. The code and prompts still use the word "diagnosis" (`DiagnosisOutput`, `diagnostician_prompt.md`); the product must label this clearly (see section 6).

### Technology

| Layer | Choice | Where |
|---|---|---|
| API | FastAPI, Pydantic v2 | `app/main.py`, `app/schemas/` |
| Auth | JWT (HS256, 30 min), bcrypt | `app/core/security.py`, `app/api/v1/deps.py` |
| Database | PostgreSQL, **sync** SQLAlchemy 2 (`psycopg2`) | `app/db/session.py` |
| Migrations | Alembic (2 revisions) | `alembic/versions/` |
| AI orchestration | LangGraph, async Postgres checkpointer | `app/agents/` |
| LLMs | OpenAI-compatible `ChatOpenAI`: Qwen (primary), Groq, OpenRouter, Cerebras fallbacks | `app/agents/core/llm_client.py` |
| Email | SMTP (`smtplib`) | `app/services/email.py` |
| Packaging | `uv`, hatchling | `pyproject.toml`, `uv.lock` |
| Tests / CI | **None** | |

---

## 3. Architecture

```
Client
  |  REST (JSON) + SSE for chat
  v
FastAPI  (/api/v1/...)
  |-- endpoints/  auth, patients, specialists, admins, appointments, forum, agent
  |-- deps.py     JWT decode -> role dependencies (patient / specialist / admin / superadmin)
  |-- services/   business logic (patient, specialist, admin, appointment, forum, email,
  |               agent_service, streaming_service, assessment_service)
  |-- models/     SQLAlchemy models (BaseModel: UUID id, timestamps, is_deleted)
  v
PostgreSQL  <---- LangGraph checkpointer (thread_id = session_id)
  ^
LangGraph graph (app/agents/graph.py)
  supervisor -> context_manager -> call_llm -> symptoms_extractor -> summarizer -> END
  supervisor --(COMPLETE)--> report_generator -> diagnostician -> treatment_planner -> END
                                                             \-> specialist_matcher -> END
```

Good design points: services are separated from routers; `BaseModel` gives every table `is_deleted` and audit-ish columns; structured outputs (`with_structured_output`) drive the supervisor, extractor, diagnosis and plan; prompts live in versionable markdown files; there is an LLM fallback chain.

---

## 4. Feature inventory

Legend: **Done** works as designed (by reading), **Partial** exists but has a defect or gap, **Missing** not present.

| # | Feature | Status | Notes |
|---|---|---|---|
| 1 | Patient registration | Partial | Works; sends OTP; no verify endpoint (D21-03) |
| 2 | Patient profile get / update | Done | Update fields are limited to safe ones |
| 3 | Patient-to-specialist limited view | Done | `PatientSpecialistView`, appointment-linked |
| 4 | Login (3 roles, unified) | Partial | Ignores blocked accounts, NULL password crash (D21-04, D21-07) |
| 5 | Email OTP verification | **Missing** | Endpoint absent (D21-03) |
| 6 | Password reset | **Missing** | `send_password_reset_otp` exists, never used |
| 7 | Specialist registration and profile | Done | Privileged fields are not in `SpecialistUpdate` |
| 8 | Specialist approval by admin | **Missing** | No endpoint changes `approval_status` |
| 9 | Specialist directory (public) | Partial | Correct filters, but always empty (D21-03) |
| 10 | Admin CRUD, super admin setup | Partial | Setup endpoint unauthenticated (D21-08) |
| 11 | Appointment booking | Partial | Collision check; no specialist validation (D21-09, D21-10) |
| 12 | Appointment lifecycle | Partial | No transition rules, reschedule bypass (D21-10, D21-24) |
| 13 | Online meeting link | Partial | Auto Jitsi link on approve; free-text override (D21-25) |
| 14 | Email notifications | Partial | OTP and appointment-confirmed only; no cancel, no reminders |
| 15 | Forum: anonymous questions | Done | Anonymity masking implemented |
| 16 | Forum: specialist answers | Partial | Permission checks present; no verified specialists exist (D21-03) |
| 17 | AI assessment chat (SSE) | Partial | Streams; ownership and save broken (D21-01, D21-02) |
| 18 | Symptom extraction, summarising | Done | Background-style nodes after each turn |
| 19 | Risk escalation | Partial | Prompt exists; no deterministic path (D21-05) |
| 20 | Clinical report and differential diagnosis | Partial | Generated; re-runs after completion (D21-12) |
| 21 | Treatment plan | Partial | Generated; save path broken (D21-02) |
| 22 | Specialist matching (top 3) | Partial | City-only, no filters, JSON bug (D21-11) |
| 23 | Assessment history | Partial | Endpoint ok; always empty (D21-02) |
| 24 | Audit log | **Missing** | Only `created_by`, `updated_by` columns (never filled by code) |
| 25 | Notifications to specialists/admins | **Missing** | |
| 26 | Payments | **Missing** | Payment enums and `consultation_fee` only |
| 27 | Admin dashboard / moderation | **Missing** | |
| 28 | Tests, CI, deployment | **Missing** | |

### API surface (31 routes)

| Area | Routes |
|---|---|
| Health | `GET /health` |
| Auth | `POST /auth/login` |
| Patients | `POST /patients/`, `GET /patients/me`, `GET /patients/my-patients`, `GET /patients/{id}`, `PATCH /patients/{id}`, `GET /patients/` (super admin), `GET /patients/me/assessments` |
| Specialists | `POST /specialists/`, `GET /specialists/`, `GET /specialists/{id}`, `PATCH /specialists/{id}`, `DELETE /specialists/{id}` |
| Admins | `POST /admins/`, `GET /admins/`, `GET /admins/{id}`, `PATCH /admins/{id}`, `POST /admins/setup-superadmin` |
| Appointments | `POST /appointments/`, `GET /appointments/me`, `GET /appointments/{id}`, `PATCH /appointments/{id}`, `DELETE /appointments/{id}` |
| Forum | `GET /forum/questions`, `GET /forum/questions/{id}`, `POST /forum/questions`, `DELETE /forum/questions/{id}`, `POST /forum/questions/{id}/answers`, `DELETE /forum/answers/{id}` |
| Agent | `POST /agent/chat` (SSE) |

### Data model (7 tables plus 4 LangGraph tables)

`patients`, `assessment_sessions` (JSON columns for symptoms, conversation, report, diagnosis, plan, specialists), `specialists` (rich profile, JSON documents), `admins`, `appointments`, `forum_questions`, `forum_answers`. All inherit `BaseModel` (`id` UUID, `created_at`, `updated_at`, `created_by`, `updated_by`, `is_deleted`).

### AI pipeline

- 13 modules routed by the supervisor: ONBOARDING, SCID_SC, MDD, BIPOLAR, GAD, PTSD, PANIC, SOCIAL_ANXIETY, OCD, ADHD, SUBSTANCE_USE, EATING, RISK. Criteria in `dsm_criteria.json` (keys: `modules`, `escalation_rules`, `operational_directives`).
- 21 prompt files under `app/agents/prompts/`.
- A summariser compresses history after more than 5 messages; the symptom extractor merges symptoms by name each turn.

---

## 5. Findings

Severity: **High** (health-data leak, patient safety, security, or core flow broken), **Medium** (feature broken), **Low** (minor). Full detail, file and line references: `sprint/bugs/dec-21.md`.

### 5.1 High

| ID | Finding |
|---|---|
| D21-01 | AI `session_id` from the client is trusted as the LangGraph thread id. Cross-patient access to a clinical conversation. |
| D21-02 | `AssessmentSession` rows are never created, so no AI progress is saved and history is empty. |
| D21-03 | No OTP verification endpoint. `is_verified` never becomes true. Directory empty, forum answering blocked. |
| D21-04 | Login ignores `is_deleted`, `is_active`, `account_status`, `approval_status`. |
| D21-05 | Risk escalation is LLM-only. No deterministic check, no stored flag, no alert. |
| D21-06 | Appointment delete is a hard delete (also against the project rule). |
| D21-23 | First Alembic migration is empty. Fresh DB plus `alembic upgrade head` fails; `create_all` is secretly required. |
| D21-24 | Patient can reschedule via `PATCH` and skip the collision check. |
| D21-15 | `pyproject.toml` and `uv.lock` miss `langgraph` and `langchain-openai`. **Reproduced:** after `uv sync`, `import app.main` fails with `No module named 'langgraph.graph'`. The app cannot start from a clean install. |

### 5.2 Medium

D21-07 (NULL password gives 500), D21-08 (open super admin setup), D21-09 (booking validates nothing about the specialist or session), D21-10 (race condition and no status transitions), D21-11 (specialist matcher ignores diagnosis, filters, and has a UUID JSON bug), D21-12 (clinical path re-runs after completion, stream is empty), D21-13 (internal error text streamed to client), D21-14 (lookups skip `is_deleted`), D21-16 (two schema sources), D21-21 (`.gitignore` had ignored `tests/`, `test_*.py`, `docs/`; **Fixed** on 2026-12-21, decision D-16), D21-22 (forum ids have no foreign keys), D21-25 (free-text meeting link), D21-26 (supervisor escalation output discarded), D21-28 (likely wrong OpenRouter base URL).

### 5.3 Low

D21-17 (README describes async SQLAlchemy and asyncpg, code is sync), D21-18 (`patient_id: Optional[int]`), D21-19 (`password123` in seed), D21-20 (unused Redis config), D21-27 (no message length cap), D21-29 (checkpoint tables created by migration and by `setup()`).

### 5.4 Cross-cutting concerns

| Area | Observation |
|---|---|
| **Privacy at rest** | Patient names, date of birth, CNIC and full conversations are stored in plain text columns. No encryption, no retention policy, no consent record. |
| **Third-party LLMs** | Clinical text is sent to up to four external providers. No consent screen, no data-processing review (decision P-10). |
| **Auth hardening** | No rate limiting or lockout, no refresh or revocation (30 min single JWT), OTP stored in plain text, no `jti`. |
| **Authorization** | Pattern is sound (role dependencies, owner checks on patients, appointments, forum). Gaps are the ones above plus `GET /patients/{id}` for admins returning full PHI with no audit trail. |
| **Observability** | Plain `logging`; no request ids, no metrics, `/health` does not check the database. |
| **Error handling** | Mixed. Email failures are swallowed silently (returns `False`, callers ignore it). Save failures are logged only. |
| **Email in request path** | SMTP calls are synchronous inside the request (10 s timeout). Slow SMTP slows registration and approval. |
| **Config** | `.env.example` SECRET_KEY placeholder is shorter than the 32-char validator allows (app refuses to start with it). `DEBUG=True` in example. |
| **Clinical content** | DSM criteria JSON and prompts are clinical material with no source, version or reviewer recorded. |

---

## 6. What needs to be developed

### Phase 0: Make it build and run (days)
1. Fix dependencies (`langgraph`, `langchain-openai`, `langchain-core`, `bcrypt`, `python-dotenv`) and regenerate `uv.lock`; add an import smoke test (D21-15).
2. Fix the first migration so a clean DB reaches head; decide on `create_all` (D21-23, D21-16). Needs your permission first (D-10).
3. Create `tests/` with a disposable Postgres fixture, a fake LLM and a first passing test; add CI (story 18).
4. Correct README and `.env.example` (D21-17, D21-28).

### Phase 1: Safety and privacy blockers (must finish before any real patient)
1. Session ownership and creation, progress save (D21-01, D21-02).
2. Deterministic risk path: classifier node, crisis response, stored flag, alert (D21-05, D21-26; story 13). Needs decision P-05 and verified helpline numbers.
3. Blocked-account checks in login and token use (D21-04, D21-07, D21-14).
4. Remove hard deletes (D21-06).
5. Consent for LLM use and a data-retention statement (P-10).
6. AI output labelled "screening, for specialist review" everywhere.

### Phase 2: Complete the core flows
1. OTP verify, resend, password reset (story 03).
2. Admin approval endpoints for specialists (story 05).
3. Booking validation, race-safe slots, status transitions, link validation (stories 08, 09; D21-09, 10, 24, 25).
4. Specialist matching on diagnosis, specialties, language, availability (story 15).
5. Do not re-run the clinical path after completion (D21-12).
6. Lock down `setup-superadmin` (D21-08).

### Phase 3: Production readiness
1. Rate limiting, token refresh or revocation, OTP hashing.
2. Audit log for admin and specialist access to patient data; fill `created_by`/`updated_by`.
3. Background email/jobs; reminders for appointments.
4. Encryption of sensitive columns; backups; retention.
5. Observability: request ids, metrics, DB-aware health check.
6. Role and owner isolation test suite; LLM evaluation set for the safety path (at least 20 English and Roman Urdu phrases).
7. Dockerfile and deployment pipeline.

### Phase 4: Product growth (V2/V3 ideas, not yet decided)
Payments (JazzCash, EasyPaisa enums already exist), forum moderation and reporting, Urdu support, follow-up assessments, specialist and admin dashboards, analytics.

### Needs from the product owner (see `sprint/decisions.md`, P-04 to P-10)
Specialist login before approval; who is alerted on risk; Urdu/RTL and frontend choice; LLM consent and retention policy; whether to drop `create_all`.

---

## 7. Readiness scorecard

| Area | Rating (0-5) | Reason |
|---|---|---|
| Code structure | 3 | Clear layering, readable, consistent naming |
| Authentication and authorization | 2 | Role model good; blocked accounts, OTP, hardening missing |
| Data model | 3 | Good base model; weak FKs and migration state |
| AI pipeline design | 3 | Sensible graph; weak persistence and safety |
| Clinical safety | 1 | No deterministic risk handling |
| Privacy and compliance | 1 | IDOR on sessions, plain-text PHI, no consent |
| Testing | 0 | None |
| Operations / CI / deployment | 0-1 | None; docs partly wrong |
| Feature completeness | 2 | Many flows exist, key ones are broken or missing |

---

## 8. Limits of this audit

- Only one finding was reproduced (D21-15, by running `uv sync` and `import app.main`). Everything else was not executed. Findings marked "Code" may be wrong in edge cases; each needs a failing test first (project TDD rule).
- Items needing a runtime check: SQL expression `duration_minutes * timedelta(minutes=1)` in the collision query; `.with_structured_output` on a `RunnableWithFallbacks`; whether the provider endpoints (especially OpenRouter, D21-28) are correct.
- Clinical correctness of the DSM-5 criteria and prompts, legal requirements for health data in Pakistan, and crisis helpline numbers were **not** assessed.
- LLM cost, latency and quality under load were not measured.
- `MindMate-v1` (private repo) and any frontend were not reviewed.

## 9. Suggested first actions

1. Approve Phase 0 and the migration change (D-10).
2. Answer P-04, P-05, P-10 so the safety and onboarding work can start.
3. Start with failing tests for D21-01, D21-02, D21-04 and D21-05, then fix in that order.
