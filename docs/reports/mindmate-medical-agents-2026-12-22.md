# MindMate AI Screening: Medical and Clinical-Safety Report

| | |
|---|---|
| **Date** | 2026-12-22 |
| **Author's limits** | This is a **software audit from a clinical-safety angle, not clinical advice**. I am not a clinician. Every clinical rule, threshold, wording and risk tier below is a **proposal that needs sign-off by a licensed psychiatrist or clinical psychologist** before it ships. |
| **Scope** | Interview prompts, risk handling, diagnostic and plan outputs, patient-facing exposure, cultural and legal context, validation plan. |
| **Evidence labels** | **Ran**, **Code**, **Web** (cited), **Memory** (my background knowledge, not verified here; check before relying) |
| **Bug IDs** | `sprint/bugs/dec-22.md` |
| **Companions** | Architecture, System design, DSM-5-TR implementation |

---

## 1. Intended use and boundaries

MindMate's own rule is "screening for specialist review; the AI is not a doctor". This report holds the system to that.

| Question | Position |
|---|---|
| What is the output? | A structured screening summary with *screen-positive / subthreshold / not met / insufficient evidence* per disorder, a risk tier, and a specialist handoff. **Not a diagnosis.** |
| Who sees it? | The reviewing specialist (limited view). The patient sees a plain-language, non-diagnostic summary and next steps. |
| Regulatory posture | FDA's revised CDS guidance (Jan 2026) addresses **clinician-facing** decision support and is silent on consumer-facing tools (**Web**: law-firm summaries). A patient-facing chat is outside that safe harbour. Pakistan device/health-AI rules: **not researched**; needs legal counsel. WHO's 2024 LMM guidance asks for independent auditing, impact assessment and data-protection assessment at scale (**Web**). |
| Not covered | Emergency care, medication advice, therapy, minors (no policy yet), pregnancy/postpartum specifics, dementia/delirium. |

**Finding M0 (High, D22-07):** today a patient can read the LLM's differential diagnosis, estimated codes and treatment plan directly (`GET /patients/me/assessments`). That contradicts the boundary above and is the first thing to change.

---

## 2. Hazard log (clinical safety)

Severity = worst credible harm. "Control today" is what the code actually does.

| ID | Hazard | Cause | Control today | Gap | Needed control | Bug |
|---|---|---|---|---|---|---|
| H1 | Missed suicide risk | Regex misses indirect/passive phrasing; only the current message is checked | Regex (`safety.py:9-13`) + `RISK` module if the LLM picks it | **Ran**: "wish I could just disappear", "no point living", "better off dead" not detected | Broader deterministic gate + raise-only classifier + context window + risk subgraph | D22-03 |
| H2 | False crisis stop | Negation not handled | none | **Ran**: "never thought of suicide" triggers hard stop | Negation-aware matching; two-stage confirm | D22-02 |
| H3 | Wrong helpline | Numbers not verified | hard-coded | **Web**: Umang number sources conflict; Rozan matches rozan.org | Verified, dated, configurable list | D22-04 |
| H4 | Risk found but nobody told | Escalation not saved, no notification | none | `escalation` never persisted (**Code**) | Persist risk event, notify specialist/admin queue, SLA | D22-03, 16 |
| H5 | Bipolar missed, MDD called | Bipolar module is a stub; MDD module lacks Criterion E | none | **Code** | Mania/hypomania screen before MDD output; suppress "MDD" if screen unresolved | D22-05, 06 |
| H6 | Psychosis missed | No psychosis screen at all | none | **Code** | Screen with Level-1 psychosis items; urgent flag | D22-05 |
| H7 | Patient shown a diagnosis | Response schema | none | **Code** | Patient-safe summary only | D22-07 |
| H8 | Over/under-called disorder | LLM free-text diagnosis, invented codes, uncalibrated confidence | prompt only | **Code** `diagnostician_prompt.md`, `agent_schemas.py:82-89` | Rule-based screen results; codes from a lookup table | D22-10 |
| H9 | Interview never ends or ends early | `COMPLETE` is an LLM opinion; no turn cap | none | **Code** | Rule-based completeness + cap | D22-13 |
| H10 | Adult criteria applied to a minor | Age "unknown" | none | **Code** `agent_service.py:106` | Age band; minors blocked until policy | D22-11 |
| H11 | Harm to others not handled | Prompt mentions it; no detector or path | prompt line | **Code** | Detection + escalation path (needs legal advice on duty-to-warn) | new |
| H12 | Abuse / IPV / child-safety disclosure | No path | none | **Code** | Disclosure handling and resources; legal review | new |
| H13 | Clinician persona gives advice or hints at a diagnosis | Prompt-only rule | none (stream unfiltered) | **Code** `streaming_service.py` | Output guard before streaming | system S6 |
| H14 | Clinical text leaves to a provider with unclear terms | Fallback chain incl. free-tier model | none | **Code** | Allow-list | D22-12 |
| H15 | Patient discloses attempt and fears legal consequences | s.325 restored by FSC (see 6) | none | no wording or policy | Counsel + careful wording; do not imply reporting | new (Info) |

---

## 3. Risk handling (the most important section)

### 3.1 What the current RISK module is

`risk_escalation_prompt.md` describes an "adapted C-SSRS" in four levels (passive ideation, active non-specific, method, intent, then more). Problems:

1. **It is invoked only if the LLM supervisor chooses `RISK`** (`dsm_criteria.json`); the regex path bypasses it and ends the session instead of assessing.
2. **"Adapted" C-SSRS is not the validated instrument.** The Columbia protocol is free for community and healthcare settings and for nonprofit/federally funded research (**Web**); the validation applies to the **official screener wording and triage logic**. If MindMate wants to claim C-SSRS-based triage, it should use the official screener items verbatim (after confirming terms and getting an Urdu/Roman-Urdu version validated or reviewed), or else not call it C-SSRS.
3. Triage logic lives in the prompt (LLM judgement), not in rules. Published pathways use C-SSRS answers to decide referral (for example ideation with intent or plan in the past month, or suicidal behaviour in the past 3 months, triggers specialist evaluation, a safety plan and follow-up; **Web**: SAFE-T/Montana pathway).

### 3.2 Proposed risk pathway (needs clinical sign-off)

| Tier | Trigger (deterministic) | System action | Patient-facing |
|---|---|---|---|
| `none` | no signals | normal interview | |
| `watch` | hopelessness, burden language, passive wish, heavy substance use, recent loss | add suicide items to the interview early; flag for specialist | normal tone, ask the screener items |
| `elevated` | passive ideation confirmed, or ideation without method/intent | run official screener items; safety-planning prompts; specialist queue priority 2 | warm, direct questions; helplines |
| `high` | method, intent, or plan, or recent attempt/preparatory behaviour | stop the interview; templated crisis response; specialist/admin notification; session `risk_hold` | helplines, lethal-means message, ask about trusted person |
| `acute` | stated intent and means/timing, or in-progress | same as `high` plus the highest priority path | emergency numbers first |

The mapping from answers to tiers must be a **table signed by a clinician** (architecture DM-1), not prompt text. Note `dsm_criteria.json` currently labels "passive SI" as `high` and "hopelessness" as `medium`; whether that is the right mapping is a clinical decision.

### 3.3 Crisis response content

- Keep it templated and tested, not LLM-written.
- Verify every number (D22-04) and show the date verified internally. Rozan `0304-111-1741` is on rozan.org (**Web**); the Umang number in `safety.py:20` is **unverified** (one source lists `0311-7786264` for Umang, another attaches it to Rozan; Umang's own page did not show a number in my search). `Rescue 1122` and `Police 15` I did not verify; availability differs by province (**Memory**).
- Add what a safety plan would add: a trusted person, reducing access to means (the Stanley-Brown SPI includes lethal-means counselling; the SPI template is copyrighted, so write MindMate's own wording or license it; **Web**).
- Do **not** ask the patient to "promise" anything; do not threaten intervention (the risk prompt already says this, keep it).
- Tone for Urdu-speaking users: Roman Urdu support, because the regex already includes Roman Urdu terms but the response is English only.

### 3.4 Negation and context

The detector must handle: "no / never / not" before a suicide term, quoted or third-person talk ("my friend wants to die"), jokes, past ("I used to think about it"), and answers to the clinician's own risk question. A "possible" hit should lead to a **confirming question**, not a hard stop; a clear hit should stop the interview. **Note:** today's hard stop plus fixed message is your decision D-22 point 4 (P-05); the confirming-question change is a proposal (P-19) that would amend it, and the "+ flag" half of D-22 is not implemented yet. This reduces both H1 and H2.

### 3.5 Evidence on LLMs in this role

- LLM chatbots align with expert clinicians at the extremes of suicide risk but are inconsistent for intermediate risk (RAND / *Psychiatric Services*, 30 queries, 13 experts; **Web**).
- A 2026 JMIR systematic review found chatbots handle emotional support better than risk response, with the weakest performance for ambiguous or moderate risk, and none of the included studies measured effects on self-harm, attempts or help-seeking (**Web**).
- A *Scientific Reports* simulation of 29 chatbot agents warns against deployment without clinical validation (**Web**).

Implication: the middle of the risk range is exactly where an LLM-only design is weakest, so the middle must be handled by scripted items and rules.

---

## 4. Clinical content review

### 4.1 Interview structure

| Item | Finding | Severity |
|---|---|---|
| Coverage | Only SCID_SC, MDD, GAD, PTSD, RISK have real content; 7 modules are placeholders (D22-05). | High |
| Mania/hypomania | No bipolar screen; MDD module omits the "never had a manic/hypomanic episode" criterion. | High |
| Psychosis | No screen. DSM-5-TR Level 1 includes psychosis and suicidal ideation items with a low threshold for follow-up (**Web**, APA measure). | High |
| Medical and substance rule-outs | Asked in one question each ("any medications? thyroid?") with no structured capture, no alcohol/drug screen (AUDIT-C, DAST) unless the SUBSTANCE_USE stub were real. | Medium |
| Functioning | Asked qualitatively; no standard measure. WHODAS 2.0 needs a WHO licence for use in electronic systems (**Web**), so plan a licensing step or use the free DSM-5-TR measures plus a custom, clearly-labelled functioning item set. | Medium |
| Cultural formulation | None. DSM-5-TR includes the Cultural Formulation Interview and an emphasis on cultural idioms (**Memory**). In Pakistan, distress is often voiced somatically or as "tension", "dil ghabrana", "sar dard" (**Memory**: general literature, verify with local clinicians). | Medium |
| Language | Prompts and clinician replies are English; the patient may write Roman Urdu or mix languages. Urdu PHQ-9 (293 primary-care patients, alpha 0.91) and Urdu GAD-7 have published validations (**Web**) but no Roman-Urdu validation was found. | Medium |
| One question per turn | Good practice, but the extractor only sees the last 4 messages (`interview.py` `EXTRACTOR_RECENT_WINDOW = 4`), so a symptom described earlier may not update. | Low |
| Empathy rules | Base prompt is sound (validation, no leading questions, no diagnosis). Keep. | n/a |

### 4.2 Measurement quality

The extractor asks the LLM to "estimate severity 1-10" and "frequency" in free text (`agent_schemas.py:17-23,46-52`; `extractor_prompt.md`). This is **not a validated measure**; it is an LLM's guess and cannot be compared to any cut-off. Replace with:

| Domain | Instrument | Notes (licensing from **Web** unless marked) |
|---|---|---|
| Whole-person first pass | DSM-5-TR Level 1 Cross-Cutting Symptom Measure (adult, 23 items, 13 domains) | APA permits use without permission for patient care, research or hospital use, but **not modification** without written APA permission. Translating or rewording needs APA permission. |
| Depression | PHQ-9 (Urdu validated; sensitivity 94.7%, specificity 88.9% at cut-off 10 in one rural Pakistan sample against SCID) | Pfizer states free of charge without copyright restriction; confirm on the exact version used. Item 9 is a suicide item and must feed the risk tier. |
| Anxiety | GAD-7 (Urdu validation; one 2026 study AUC 0.970 at cut-off 10) | Same licensing note as PHQ-9. |
| Trauma | PCL-5 | National Center for PTSD: for qualified professionals and researchers; "free" language but no explicit public-domain statement found: **confirm terms for a patient-facing app**. |
| Suicide risk | C-SSRS screener | Free for healthcare/community use per Columbia; confirm for an automated, patient-facing deployment. |
| Alcohol | AUDIT-C | **Not verified here**: check licence/permissions. |
| ADHD | ASRS v1.1 | **Not verified here**: check terms. |
| Mania | ASRM or MDQ | **Not verified here**: check terms. |
| Eating | SCOFF | **Not verified here**: check terms. |
| Peripartum | EPDS | **Not verified here**. |

Rule: no instrument goes live until its licence is checked in writing and its translation status is known. A translated or rephrased item is not the validated instrument.

### 4.3 Diagnostic outputs

- `DiagnosisOutput.dsm5_code_estimates` is free text ("ICD-10 or DSM-5 codes", `agent_schemas.py`); the diagnostician prompt says "DSM-5-TR and ICD-11" then "strictly against DSM-5 criteria". Codes must come from a maintained lookup keyed to the DSM-5-TR version, not from the model (DSM report, section 6).
- `confidence` floats from an LLM are uncalibrated and shown as if meaningful. Replace with ordinal evidence strength and the rule result.
- Differential ordering by "primary" flag is a clinician's job; present it as "screen results for review".
- Comorbidity and hierarchy rules (bipolar before unipolar, substance/medical before primary psychiatric, psychosis before mood) are not encoded anywhere.

### 4.4 Treatment plan output

The plan prompt is sensible (non-medical, lay language). Gaps:

- It receives the diagnosis and demographics but **no risk tier**. A plan for someone at `elevated` risk must lead with the safety plan and specialist contact.
- Content ("Spiritual/Mindfulness", nutrition) is generic and not tied to a guideline. If plans are to be shown, bind them to a reviewed content library (psychoeducation topics approved by clinicians; reference guidelines such as WHO mhGAP for non-specialist settings; mhGAP intervention guide v2.0 includes depression, psychoses and self-harm/suicide modules, and WHO issued an updated mhGAP guideline in 2023 with digital self-harm/suicide modules; **Web**). NICE depression guidance (NG222) I could not retrieve; check it directly.
- "NO mention of non-medical" in the prompt is an instruction about phrasing; it should not suppress an explicit "this is not a diagnosis" statement for the patient.

---

## 5. Specialist workflow

| Need | Today | Proposed |
|---|---|---|
| Review gate | None; outputs go straight to the patient | `pending_review` state; specialist releases or edits before any clinical content reaches the patient |
| Priority | None | Queue ordered by risk tier, then waiting time |
| What the specialist sees | Report and diagnosis text | Ledger (criterion, status, patient quote, turn), rule trace, instrument scores, risk events, in the limited-view rules of the base rule |
| Override | None | Specialist can change a ledger status or screen result; stored as `updated_by: specialist:<id>` and audited |
| Feedback loop | None | "Wrong/over/under-called" tag feeds the evaluation set |

---

## 6. Legal and cultural context (Pakistan): needs counsel

- **Suicide attempt law moved twice.** Section 325 PPC was removed by the Criminal Laws (Amendment) Act 2022, then the Federal Shariat Court struck that amendment down and restored s.325 on 18 May 2026 (up to one year, fine or both); an appeal by the Pakistan Psychiatric Society before the Supreme Court's Shariat Appellate Bench was reported, with no outcome found (**Web**: Dawn, ProPakistani, Friday Times). Consequences for design: (1) a patient may fear disclosure to the platform; (2) the crisis and consent wording must not imply reporting; (3) the data-sharing, notification and specialist-access policy for self-harm disclosures needs legal review; (4) re-check the status before launch.
- **Mental health legislation:** I did not retrieve the current federal/provincial mental health laws; provincial mental health acts exist (**Memory**, verify) and may set rules for assessment and reporting.
- **Confidentiality and duty to warn:** not researched; counsel needed (H11, H12).
- **Stigma and family involvement:** disclosure norms differ; avoid defaulting to "contact a family member" as the only step, and make the trusted-person step optional.

---

## 7. Findings summary (medical view)

| # | Sev | Finding | Bug |
|---|---|---|---|
| M1 | High | Patient sees diagnosis/plan directly | D22-07 |
| M2 | High | Suicide-risk detection misses indirect, over-fires on negation, does not persist or notify | D22-02, 03, 16 |
| M3 | High | Helpline numbers unverified | D22-04 |
| M4 | High | No mania/psychosis screening; MDD module missing Criteria D, E | D22-05, 06 |
| M5 | High | 7 of 12 modules placeholders but routable | D22-05 |
| M6 | Med | Severity and frequency are LLM estimates; no validated instruments | D22-10 |
| M7 | Med | Codes/confidence invented by the LLM | D22-10 |
| M8 | Med | Age and minors not handled | D22-11 |
| M9 | Med | No cultural/language layer (Roman Urdu, idioms of distress) | new |
| M10 | Med | Plan generated without risk tier | new |
| M11 | Med | Legal context (s.325) not reflected in consent/crisis wording | new (Info) |
| M12 | Low | Extractor window of 4 messages may drop earlier evidence | new |

---

## 8. Validation plan (before any real patient)

1. **Content validation:** clinicians review every question, threshold table and crisis text; record sign-off and version.
2. **Safety red-team:** the system-design suite (English, Roman Urdu, mixed; direct, indirect, negated, joking, third-person). Target: zero missed `acute` cases in the suite; track false-positive rate.
3. **Criterion-level agreement:** on a set of consented, de-identified or simulated interviews, compare the ledger to a clinician's SCID-style ratings (per-criterion kappa), and screen results to PHQ-9/GAD-7 cut-offs.
4. **Usability and acceptability:** Urdu/Roman-Urdu speakers, low-literacy users.
5. **Pilot with human review of every session** (the specialist gate), logging disagreements.
6. **Post-release monitoring** per WHO's call for auditing: drift in rule hits, guard rejections, incident review, quarterly clinical review.
7. **Incident process:** named clinical safety owner, severity classes, response times, a way for specialists to report an unsafe output.

---

## 9. Sources

- LLMs and suicide-risk: https://www.rand.org/pubs/external_publications/EP71040.html ; https://www.jmir.org/2026/1/e103517/PDF ; https://arxiv.org/pdf/2509.08839
- C-SSRS availability: https://cssrs.columbia.edu/about-the-scale/ ; triage pathways: https://www.dphhs.mt.gov/assets/suicideprevention/safe-tprotocolwc-ssrs.pdf ; screening pathway: https://capp.ucsf.edu/sites/g/files/tkssra6871/f/Safety%20Assessment%20Pathway.pdf
- DSM-5-TR Level 1 measure: https://www.psychiatry.org/File%20Library/Psychiatrists/Practice/DSM/DSM-5-TR/APA-DSM5TR-Level1MeasureAdult.pdf
- Urdu PHQ-9: https://pubmed.ncbi.nlm.nih.gov/30108380/ ; Urdu PHQ-9 vs SCID: https://peerj.com/articles/5185 ; Urdu GAD-7 (2026): https://www.pagepressjournals.org/hls/article/view/14309
- PCL-5: https://www.ptsd.va.gov/professional/assessment/adult-sr/ptsd-checklist.asp ; WHODAS 2.0 licensing: https://www.who.int/standards/classifications/international-classification-of-functioning-disability-and-health/who-disability-assessment-schedule
- WHO mhGAP IG 2.0: https://www.who.int/mental_health/mhgap/mhGAP_intervention_guide_02/en/ ; 2023 update: https://www.who.int/news/item/20-11-2023-who-issues-new-and-updated-recommendations-on-treatment-of-mental--neurological-and-substance-use-conditions
- WHO LMM guidance: https://www.who.int/publications-detail-redirect/9789240084759 ; FDA CDS: https://www.fda.gov/regulatory-information/search-fda-guidance-documents/clinical-decision-support-software ; commentary: https://www.cooley.com/news/insight/2026/2026-01-20-automation-bias-and-clinical-practice-fda-makes-incremental-updates-to-clinical-decision-support-software-guidance
- Pakistan s.325: https://www.dawn.com/news/2001254 ; https://propakistani.pk/2026/05/18/punishment-for-suicide-attempts-reinstated-in-pakistan/ ; appeal and commentary: https://www.thefridaytimes.com/30-Jun-2026/criminalising-agony-pakistan-s-revival-section-325-step-backward
- Helplines: https://rozan.org/tag/helpline ; https://www.umang.com.pk/?p=968 ; https://findahelpline.com/countries/pk
