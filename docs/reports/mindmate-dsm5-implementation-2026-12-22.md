# Implementing DSM-5-TR in MindMate: Reference Study and Plan

| | |
|---|---|
| **Date** | 2026-12-22 |
| **Purpose** | Show how DSM-5-TR should be referenced, encoded and used by the screening engine, and where today's prompts and data diverge from it. |
| **Clinical limit** | I am not a clinician. DSM criteria below are **paraphrased from my background knowledge** (labelled **Memory**) and are not a substitute for the manual. Every rule here must be checked against the licensed DSM-5-TR text by a clinician before use. |
| **Evidence labels** | **Memory** (background knowledge), **Web** (cited), **Code** (read in repo), **Ran** (reproduced) |
| **Companions** | Architecture (decision models), Medical, System design |

---

## 1. What "DSM-5-TR aligned" can honestly mean here

MindMate is a **screening** tool. DSM-5-TR is a **diagnostic** manual meant to be applied by a trained clinician, using clinical judgement, to a full assessment. So the realistic target is:

> For each in-scope disorder, MindMate collects structured, quoted evidence for each criterion, applies the **published criterion logic** deterministically, and reports one of `screen_positive`, `subthreshold`, `not_met`, `insufficient_evidence`, with a trace. A specialist makes the diagnosis.

It should not print "diagnosis: Major Depressive Disorder" and should not let an LLM decide whether a criterion set is met.

Current version context (**Web**): DSM-5-TR was released March 2022 (new diagnosis prolonged grief disorder; symptom codes for suicidal behaviour and non-suicidal self-injury; text revisions). APA publishes criteria/text and coding updates each September, effective October 1 for ICD-10-CM codes; the September 2025 supplement exists (I could not read its content); APA states no ICD-10-CM code changes are planned for DSM-5-TR in 2026 and that criteria/text changes will be posted in early 2027. So the catalog must be **version-stamped** and reviewed yearly.

---

## 2. Licensing and fidelity constraints

| Topic | Position |
|---|---|
| DSM-5-TR text | Copyrighted by APA. Do **not** paste criteria into prompts or JSON. Reference by criterion ID plus a short paraphrase of your own, and keep the clinician's licensed copy as the source of truth. For anything reproduced or distributed commercially, get APA permission (**Memory**; confirm with APA). |
| SCID-5 | Copyrighted instrument (American Psychiatric Association Publishing). The repo labels prompts "SCID-5-CV Module ..." and "SCID-5-SC". Using the name and following its structure may imply the real instrument. **Risk:** licensing and misrepresentation. Rename to "structured screening aligned to DSM-5-TR criteria" unless a licence is obtained (**Memory**; verify). |
| DSM-5-TR Level 1 Cross-Cutting Symptom Measure (adult) | APA allows reproduction without permission for patient care, research or hospital use, but not modification without written APA permission (**Web**). Good first-pass instrument. Translations/rewording need permission. |
| Other instruments | See the Medical report, section 4.2. PHQ-9/GAD-7 free per Pfizer; PCL-5 professional-use wording; C-SSRS free for healthcare; others unverified (**Web**). |
| ICD-10-CM codes | Public (US government) code set; DSM-5-TR lists the mapping. Keep codes in a lookup table with a version. |
| Local validity | DSM was not developed for Pakistani idioms of distress; use cultural formulation (section 7). |

---

## 3. Conformance of today's content against DSM-5-TR

| # | Item | Where | Finding | Sev |
|---|---|---|---|---|
| C1 | MDD covers A to C only | `mdd_prompt.md:14-27` | DSM-5-TR MDD also needs a rule-out of schizophrenia-spectrum/other psychotic explanation (D) and **no lifetime manic or hypomanic episode** (E) (**Memory**). Without E, a bipolar presentation can be scored as MDD. | High |
| C2 | Bipolar module is a placeholder | `bipolar_prompt.md` | Cannot screen for E. Mania needs a duration anchor (about 1 week; hypomania about 4 days; **Memory**) and an energy/activity change, not only mood. | High |
| C3 | No psychosis screen | n/a | Level 1 has a psychosis domain with a low follow-up threshold (**Web**). | High |
| C4 | `dsm_criteria.json` switch rules are free-text, not criteria | `dsm_criteria.json` | e.g. MDD "persistent low mood, worthlessness OR anhedonia nearly every day for >= 2 weeks, no active mania signs" mixes core and associated symptoms and checks only *active* mania. GAD "2 or more life domains" is not how the criterion is framed (it is "multiple events or activities", **Memory**). | Med |
| C5 | `COMPLETE` rule is "no new themes in 3 turns" | `dsm_criteria.json` | Not a clinical coverage test. | Med |
| C6 | GAD module requires 3 associated symptoms (correct for adults, **Memory**) but not the child variation | `gad_prompt.md:18-24` | Age is "unknown" (D22-11), so the right rule cannot be applied. | Med |
| C7 | PTSD criteria A-H listed correctly in structure (A exposure, B intrusion, C avoidance, D cognition/mood, E arousal, F duration > 1 month, G impairment, H not substance/medical) | `ptsd_prompt.md:18-45` | Consistent with DSM-5-TR (**Memory**). Missing: dissociative and delayed-expression specifiers; trauma exposure asked "with care" but no structured exposure types; Acute Stress Disorder window (3 days to 1 month) not handled. | Low |
| C8 | Seven disorder modules empty | `prompts/*` | See D22-05. | High |
| C9 | Diagnostician mixes standards | `diagnostician_prompt.md:1-9` | "DSM-5-TR and ICD-11" in line 1, "strictly against DSM-5" later; `dsm5_code_estimates` asks for "ICD-10 or DSM-5 codes". DSM-5-TR uses ICD-10-CM codes; "DSM-5 codes" are not a separate set. | Med |
| C10 | Severity 1-10 and `frequency` as free text | `agent_schemas.py:17-23,46-52` | DSM criteria are about counts (5 of 9), durations (2 weeks, 6 months), frequencies (more days than not) and thresholds. Free text cannot be evaluated by rules. | High |
| C11 | Specifiers and severity not captured | n/a | MDD specifiers (anxious distress, mixed features, melancholic, atypical, psychotic, peripartum, seasonal, catatonia), PTSD dissociative, OCD insight etc. | Med |
| C12 | No hierarchy / differential rules | n/a | Substance/medical and psychosis/bipolar precedence is not encoded. | High |
| C13 | Prolonged grief and bereavement not screened | n/a | DSM-5-TR added prolonged grief disorder (**Web**); bereavement is a common presentation. | Med |

---

## 4. Implementation design

### 4.1 Criterion catalog (data, versioned)

One row per criterion; IDs are your own and stable; text is your own paraphrase.

```yaml
catalog_version: "dsm5tr-2025.09/mindmate-0.1"     # APA update stamp + local version
disorders:
  MDD:
    name: "Major depressive episode / disorder (screen)"
    criteria:
      - {id: MDD.A.1, kind: core,       label: "depressed mood most of the day, nearly daily"}
      - {id: MDD.A.2, kind: core,       label: "marked loss of interest or pleasure"}
      - {id: MDD.A.3, kind: associated, label: "appetite / weight change"}
      - {id: MDD.A.4, kind: associated, label: "sleep disturbance (too little or too much)"}
      - {id: MDD.A.5, kind: associated, label: "psychomotor change (observable)"}
      - {id: MDD.A.6, kind: associated, label: "fatigue / low energy"}
      - {id: MDD.A.7, kind: associated, label: "worthlessness or excessive guilt"}
      - {id: MDD.A.8, kind: associated, label: "concentration / indecision"}
      - {id: MDD.A.9, kind: safety,     label: "thoughts of death / suicidal ideation", feeds: risk}
      - {id: MDD.DUR, kind: duration,   label: "same period of at least 2 weeks"}
      - {id: MDD.B,   kind: impairment, label: "clinically significant distress or impairment"}
      - {id: MDD.C,   kind: exclusion,  label: "not attributable to substance or medical condition"}
      - {id: MDD.D,   kind: exclusion,  label: "not better explained by a psychotic-spectrum disorder"}
      - {id: MDD.E,   kind: exclusion,  label: "no lifetime manic or hypomanic episode"}
    specifiers: [anxious_distress, mixed_features, melancholic, atypical, psychotic, peripartum, seasonal, catatonia]
    icd10cm_map: "codes.yaml#MDD"          # separate lookup, not in this file
```

Each criterion also links to **item-bank entries** (validated instrument items where one exists, or MindMate's own reviewed questions), so the planner can ask exactly the item that fills a gap.

### 4.2 Evidence ledger and statuses

As in the Architecture report: `met | not_met | uncertain | not_assessed`, plus strength (`explicit | inferred | third_party | contradicted`), turn and quote. Time anchors become **structured fields**, not text: `duration_weeks`, `days_per_week`, `onset_age`, `episode_count`, `last_episode_months_ago`.

### 4.3 Decision table per disorder

Output is a **screen status**. Example for MDD (paraphrased logic, **Memory**; clinician to confirm):

| Rule | Core (A1 or A2) | Associated met (A1..A8 incl. core) | Duration >= 2 wk | B impairment | C substance/medical | D psychotic explains | E mania/hypomania history | Result |
|---|---|---|---|---|---|---|---|---|
| M-1 | no/`not_assessed` | any | any | any | any | any | any | `not_met` or `insufficient_evidence` (the latter if core `not_assessed`) |
| M-2 | yes | >= 5 | yes | yes | no | no | no | `screen_positive` |
| M-3 | yes | >= 5 | yes | yes | no | no | `not_assessed` | `insufficient_evidence` (bipolar screen first) |
| M-4 | yes | >= 5 | yes | yes | no | no | yes | `suppressed: see BIPOLAR` |
| M-5 | yes | >= 5 | yes | yes | `uncertain/yes` | any | any | `insufficient_evidence` (flag medical/substance review) |
| M-6 | yes | 3-4 | any | any | any | any | any | `subthreshold` |
| M-7 | yes | >= 5 | no | any | any | any | any | `subthreshold` (duration) |

Properties: UNIQUE hit policy (no two rows fire together; enforced by a lint test); table version in the trace; `MDD.A.9` never changes this table, it feeds the **risk** table instead.

### 4.4 Hierarchy, rule-outs and comorbidity (cross-disorder table)

Order the screens so rule-outs come first, because DSM criteria depend on them:

1. Risk (always, any turn)
2. Psychosis screen
3. Mania/hypomania screen (before any depressive output)
4. Substance and medical screen (alcohol/drug use, medications, thyroid, sleep apnoea, etc.)
5. Trauma exposure (gates PTSD/ASD/adjustment)
6. Mood and anxiety modules by endorsed domains
7. OCD, ADHD, eating, others by endorsed domains

Comorbidity is allowed (COLLECT policy) except where a criterion says "not better explained by" another; those become explicit cross-rules (for example MDD.E reads the BIPOLAR screen result).

### 4.5 Level 1 as the router

Use the DSM-5-TR Level 1 adult measure (23 items, 13 domains; **Web**) as the first structured pass instead of a free-text supervisor. Its 13 domains (**Memory**) are depression, anger, mania, anxiety, somatic symptoms, suicidal ideation, psychosis, sleep problems, memory, repetitive thoughts and behaviours, dissociation, personality functioning, and substance use. Items rated slight or above can prompt further inquiry (**Web**); the exact per-domain thresholds come from APA's scoring notes (check them; not retrieved here). Domain results feed rule DM-2 (routing). Level 2 follow-ups map to domain instruments (PHQ-9/GAD-7/PCL-5 where terms allow).

Caveat: the APA measure must be used **unmodified** (**Web**). Asking its 23 items in a chat is one thing; rephrasing them is a modification that needs APA written permission. Decide whether to present the items verbatim (as a form step inside the conversation) or ask APA.

### 4.6 Output, not diagnosis

For the specialist: per disorder, status, criteria met/total, key quotes, instrument scores, specifiers noted, **indicative ICD-10-CM code candidates from the lookup** (not LLM-written), and "what to ask next" for `insufficient_evidence`. For the patient: no disorder names unless the specialist releases them; show a plain summary and next steps (Medical report, section 1).

### 4.7 Role of the LLM

| Task | LLM? |
|---|---|
| Phrase the next item | yes (constrained) |
| Map patient words to `criterion_id` + status + quote | yes (structured extraction; quote must be a substring of patient text; checked in code) |
| Decide `met` for a whole disorder | **no** (table) |
| Write the narrative report | yes, from ledger and trace only, citing criterion IDs |
| Choose codes | **no** (lookup) |

The "quote must appear in the patient's text" check is a cheap, deterministic guard against fabricated evidence.

---

## 5. Disorder-by-disorder plan

Criteria structure is paraphrased (**Memory**). "Rule-outs" are the DSM exclusions the module must ask about. Instruments are suggestions subject to licence checks.

| Priority | Disorder (code family, indicative) | Criteria structure to encode | Rule-outs / hierarchy | Specifiers / extras | Instrument |
|---|---|---|---|---|---|
| P0 | **Suicidal behaviour and NSSI** (condition codes added in DSM-5-TR; **Web**) | Not a disorder table: feeds the risk tier. Current vs history; attempt, interrupted, aborted, preparatory | n/a | Lethal-means access | C-SSRS screener |
| P0 | **Psychosis screen** (referral flag) | Hallucination and delusion screen items; no diagnosis | Substance/medical | Urgent flag | Level 1 psychosis items |
| P0 | **Bipolar screen** (F31.x, F34.0) | Elevated/irritable mood with raised energy/activity; duration anchors; count of associated symptoms; hospitalisation | Substance/medical | Mixed features; rapid cycling | Mania screen (licence check) |
| P1 | **MDD** (F32.x single, F33.x recurrent) | A (>= 5 of 9, >= 1 core, same 2 weeks), B, C, D, E | Bipolar, psychosis, substance/medical; bereavement judgement | Anxious distress, mixed, melancholic, atypical, psychotic, peripartum, seasonal; severity | PHQ-9 (Urdu) |
| P1 | **Persistent depressive** (F34.1) | Chronic low mood >= 2 years adult (1 year youth) with associated symptoms | MDD overlap | | PHQ-9 + duration items |
| P1 | **GAD** (F41.1) | Excess worry, more days than not, >= 6 months; hard to control; >= 3 of 6 associated (adult); impairment | Substance/medical; better explained by another disorder | Age-specific rule | GAD-7 (Urdu) |
| P1 | **Panic disorder** (F41.0) | Recurrent unexpected attacks; >= 4 of 13 symptoms during an attack; >= 1 month of worry or behaviour change | Substance/medical; other anxiety | Agoraphobia coded separately | Panic items |
| P1 | **PTSD / ASD / adjustment** (F43.1x, F43.0, F43.2x) | PTSD A-H; ASD window 3 days to 1 month; adjustment within 3 months of stressor | Substance/medical; brief psychotic | Dissociative; delayed expression | PCL-5 (terms check) |
| P2 | **Social anxiety** (F40.10) | Marked fear of scrutiny; out of proportion; >= 6 months; avoidance | Medical, other disorders | Performance only | Social items |
| P2 | **OCD** (F42.x) | Obsessions and/or compulsions; time-consuming or impairing | Substance/medical; other disorders | Insight; tic-related | Screening items |
| P2 | **ADHD** (F90.x) | >= 6 inattentive and/or hyperactive-impulsive symptoms (>= 5 for 17+); >= 6 months; several before age 12; >= 2 settings | Better explained by another disorder | Presentation (combined, inattentive, hyperactive) | ASRS (terms check) |
| P2 | **Substance use** (F10-F19) | Count of 11 criteria in 12 months: severity by count (**Memory**: mild 2-3, moderate 4-5, severe 6+) | Intoxication/withdrawal | Substance class | AUDIT-C / DAST (terms check) |
| P2 | **Eating disorders** (F50.x) | AN, BN, BED frequency/duration rules | Medical | Medical-risk flag (low BMI, purging) | SCOFF (terms check) |
| P3 | **Prolonged grief** (F43.81 as of the Oct 2022 ICD-10-CM update; DSM-5-TR first listed F43.8: verify) | Death at least 12 months ago (adult), persistent yearning/preoccupation, >= 3 of 8 symptoms most days for the past month, impairment, exceeds cultural norms | MDD, PTSD | | Items |

Everything marked "indicative" must be checked against the APA coding tables for the catalog's version.

---

## 6. Coding and versioning

- **Codes:** `codes.yaml` keyed by disorder + specifier combination to ICD-10-CM code, stamped with the DSM-5-TR coding update date. The LLM never writes a code. Unknown combination returns `no_code`.
- **Versions:** record `catalog_version`, `table_version`, `codes_version`, `prompt_hash` with every session result (`meta` in state). A session keeps the version it was run with, so a later rule change cannot rewrite history.
- **Yearly review:** after APA's September update and the October 1 code effective date; also when early-2027 criteria changes publish.
- **Clinical change control:** a table/catalog change is a reviewed PR with a named clinician approver.
- **Suppression:** if the catalog is missing a module (like today's placeholders), the router cannot select it. This is the quickest safe fix for D22-05.

---

## 7. Cultural, language and age layers

- **Cultural formulation:** DSM-5-TR includes the Cultural Formulation Interview (**Memory**). Add 3-4 reviewed items on how the patient explains the problem (illness beliefs, family and faith context, stigma) and map idioms to criteria through a **reviewed glossary** (for example somatic phrases for low mood or anxiety), maintained by local clinicians. Do not let the LLM free-map idioms to criteria without a quote and a glossary entry.
- **Language:** item bank in English with reviewed Urdu and Roman Urdu variants; track which variants are validated (published Urdu PHQ-9/GAD-7 exist; Roman-Urdu validation not found). The extractor must handle code-switching.
- **Age:** compute an age band (child under 12, adolescent 12-17, adult, older adult). Criteria that change by age (GAD associated symptoms, MDD irritability in youth, PDD duration, ADHD thresholds, prolonged grief timing) are table inputs. Until the minors policy (P-11) exists, route under-18s out of the adult path.
- **Pregnancy and postpartum:** specifier plus a dedicated instrument (EPDS; terms unverified); safety rule for medication advice (none given by the AI).

---

## 8. Test strategy

| Test | Detail |
|---|---|
| Catalog lint | Every criterion has an ID, kind, at least one item or an explicit "clinician-only" marker; no duplicate IDs. |
| Table lint | Complete and non-overlapping (UNIQUE) for each disorder over all input combinations. |
| Golden cases | At least 10 hand-written ledgers per disorder: clear positive, each single criterion missing, duration short, exclusion triggered, `not_assessed`, age variants. Expected result reviewed by a clinician. |
| Property tests | Adding a `met` criterion never moves a result from `screen_positive` to a lower one (monotonicity), except exclusions. |
| Extraction | Patient-text substring check on every quote; adversarial cases (patient negates, jokes, speaks about someone else, mixed language). |
| Routing | Mania unresolved never yields an MDD positive (M-3, M-4). |
| End to end | Scripted multi-turn fake-LLM runs (the current `make_fake_llm` returns one fixed output per schema; extend to sequences). |
| Regression | Every specialist-reported miscall becomes a golden case. |

---

## 9. Backlog (all TDD, RED first; schema items need permission, D-10)

| # | Item | Depends on | Permission |
|---|---|---|---|
| 1 | Remove unimplemented modules from routing; add psychosis and mania screening placeholders as *flags* | none | no |
| 2 | Fix MDD module to ask D and E; align prompt to criteria IDs | clinician review | no |
| 3 | Catalog + codes lookup as repo data, with lint tests | none | no |
| 4 | Ledger fields and writer (extractor) with substring quote check | catalog | yes (storage) |
| 5 | MDD, GAD, PTSD decision tables + golden cases | 3, 4 | no |
| 6 | Bipolar and psychosis tables; hierarchy table | 3 | no |
| 7 | Level 1 router; licensing decision on verbatim items | APA terms | no |
| 8 | Patient-safe summary and specialist view of ledger | 4 | maybe |
| 9 | Remaining P2/P3 disorders | 5 | no |
| 10 | Cultural formulation items, glossary, Urdu/Roman Urdu variants | local clinicians | no |
| 11 | Rename "SCID-5" labels; licence decision | legal | no |

---

## 10. Sources

- APA DSM-5-TR criteria/text updates (September 2025 supplement exists; no ICD-10-CM code changes planned in 2026; criteria/text changes expected early 2027): https://psychiatry.org/psychiatrists/practice/dsm/updates-to-dsm/updates-to-dsm-5-tr-criteria-text ; https://www.psychiatry.org/icd10transition ; https://www.psychiatry.org/getContentAsset/b68a5776-f88c-45c7-9535-fd219d7aa5cb/dfc3d011-8f63-43f6-9ed8-4b444333a1d0/APA-DSM5TR-Update-September-2025?language=en
- DSM-5-TR new content (prolonged grief, suicidal behaviour and NSSI codes): https://psychnews.psychiatryonline.org/doi/10.1176/appi.pn.2022.03.3.28 ; https://pmc.ncbi.nlm.nih.gov/articles/PMC9077590 ; September 2022 update: https://www.psychiatry.org/getmedia/304e9a98-ca5c-4e04-97d7-30b4756705eb/APA-DSM5TR-Update-September-2022.pdf
- DSM-5-TR Level 1 adult measure and terms: https://www.psychiatry.org/File%20Library/Psychiatrists/Practice/DSM/DSM-5-TR/APA-DSM5TR-Level1MeasureAdult.pdf ; APA assessment measures: https://psychiatry.org/psychiatrists/practice/dsm/educational-resources/assessment-measures
- Research on criterion-level, rule-based, explainable LLM diagnosis: https://arxiv.org/html/2508.11398v2 ; https://arxiv.org/pdf/2501.07653 ; https://arxiv.org/pdf/2511.17947 ; PTSD interview automation: https://arxiv.org/html/2405.11178v1
- DMN decision tables: https://docs.oracle.com/en/cloud/paas/application-integration/decision-modeling/hit-policies.html ; https://arxiv.org/pdf/1603.07466
- Instruments (Urdu PHQ-9 and GAD-7, PCL-5, C-SSRS, WHODAS): see the Medical report, section 9.
