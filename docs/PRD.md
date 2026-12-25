# PSG Leg Studio: product requirements

| | |
| --- | --- |
| Product | PSG Leg Studio, a Mac app for reviewing and annotating polysomnography (PSG) recordings |
| Version of this document | 2.3, 25 Dec 2026, written for app 0.5.0 |
| Owner | SomnaLab founder |
| Status | Working draft. The status column in section 7 is updated with every release, as the CHANGELOG is. |

## 1. Summary

A sleep doctor opens a night's recording and reads it the way they were trained to: every signal stacked on one
shared time axis, a 30-second epoch at a time. They stage the epochs, label what they see, write notes, and mark
events. Next to that, transparent algorithms score the same night. The app keeps the two apart, puts them side by
side, and shows where and why they disagree. A local AI model explains, summarises and drafts, but never scores
on its own and never sends patient data off the Mac. Every change is recorded, and the doctor can save named
versions of the scoring, compare them and go back to any of them.

## 2. Problem

- PSG review software is built for the technologist's throughput, not for the doctor's judgement. Doctors who
  want to check a score have to trust a black box or re-score from scratch.
- Automatic scorers report a number (accuracy, kappa) for a dataset, never a reason for an epoch. A doctor cannot
  tell whether the machine was right for the right reason.
- Scoring changes hands (technologist, doctor, second reader, algorithm) without a clear record of who changed
  what, so a report cannot be traced back to the decisions behind it.

## 3. Users

| User | What they need |
| --- | --- |
| **Sleep physician (primary)** | Read raw signals in parallel, stage and label epochs, write notes, sign off a report, see why an algorithm disagrees |
| Sleep technologist | Fast first-pass scoring with keyboard shortcuts, then hand-over to the doctor |
| Researcher / algorithm developer | Run their own detector on real nights, measure it against the doctor, read the disagreements |
| Second reader / trainee | Score blind, then compare with the first reader |

## 4. Product principles

1. **The doctor decides.** Algorithms and AI propose. Nothing they produce counts in a report until a person
   accepts it, and the app always shows which marks are still waiting for review.
2. **Human and machine stay separate.** Algorithm staging is stored in its own layer and never overwrites the
   doctor's. Comparison is only meaningful if the two are independent.
3. **Every algorithm explains itself, per epoch.** A stage comes with the measurements and the rule that
   produced it ("delta 38 % of the epoch, at least 20 %: N3").
4. **Local first.** Recordings, scoring and AI stay on the Mac. The AI runs through a local model (Ollama).
   Nothing is uploaded. The update check and feedback forms carry only the app and macOS version.
5. **Nothing is lost.** Unlimited undo in a session, a change log written into the scoring file, and named
   versions that form a hash chain, so a later edit to an old version can be detected.
6. **Plain files.** EDF in, JSON and CSV out. The doctor can open the scoring without this app.

## 5. Core workflow

1. Open an EDF/EDF+ file (or the demo). Signal roles are recognised from the labels and can be corrected.
2. Read the night: stacked signals, page lengths from 5 s to 10 min, per-signal gain, view filters, hypnogram
   overview at the bottom.
3. Stage epochs with one key (W, 1, 2, 3, R). Add epoch labels (for example "artefact", "uncertain", "teaching
   case") and a free-text note for the epoch.
4. Mark events by dragging on a signal (leg movement, arousal, apnea, hypopnea, desaturation, and others).
5. Run the algorithms: event detectors and the explainable sleep stager. Their output is kept apart.
6. Open **Compare**: epoch-by-epoch agreement, Cohen's kappa, confusion matrix, and a list of every disagreement
   with the algorithm's reason and the doctor's note. Click a row to go to the epoch.
7. Open **Leg cause** to see what each leg movement goes with (breathing, a periodic series, both, neither) and judge it.
   Open **Maths** to check any signal: filter, spectrum, repeat interval, timing against another signal.
8. Ask the AI to explain an epoch or a disagreement, or to draft the report summary. Edit, then accept.
9. Save a version ("first pass", "after second read", "signed off"). Compare versions and restore one if needed.
10. Save the case with a conclusion and, if permitted, a de-identified copy for improving the algorithms.
11. Export the report (PDF) and the events (CSV).

## 6. AI in the product

| Where | What the AI does | Guard rails |
| --- | --- | --- |
| Epoch explainer | Explains in plain clinical language what the measurements and rules of the epoch show, and what the doctor might look at | Gets measurements, rules, events and notes, never raw signal or the patient's name |
| Disagreement reviewer | For an epoch where doctor and algorithm differ, lists the evidence for each side | Does not pick a winner. The doctor's stage is never changed |
| Report drafter | Writes a draft narrative from the computed indices and the doctor's notes | Marked as a draft. Numbers come from the app, not from the model |
| Future: second reader | A trained staging model (ONNX) as a further algorithm in the same comparison | Same review rules as any algorithm |

The model is chosen in AI settings (default `gpt-oss:20b` through Ollama at `localhost:11434`). If no local model
is running, the app works fully without AI and says so.

## 7. Requirements and status

Status: **Done** (in the app and tested), **Partial**, **Planned**.

### Viewing

| ID | Requirement | Status |
| --- | --- | --- |
| V1 | Open continuous EDF and EDF+ files of a full night with 60+ signals quickly (memory-mapped) | Done |
| V2 | Signals stacked on one time axis, with clock time and epoch grid | Done |
| V3 | Page lengths 5 s to 10 min, keyboard paging, overview hypnogram that jumps on click | Done |
| V4 | Per-signal gain, lane height, display filters, mains notch, raw view | Done |
| V5 | Signal presets (all, legs, breathing, sleep and arousal) and per-signal roles | Done |
| V6 | Overview shows doctor and algorithm hypnograms together | Done |
| V9 | **Free zoom in time** to 0.5 s: pinch, Cmd and scroll, buttons, keys, drag to zoom, double-click an event | Done |
| V10 | Enlarge one signal to the whole view and back; height per signal by scrolling | Done |
| V11 | **Every epoch numbered and separated** in the ruler, on the signals and along the night | Done |
| V7 | BDF, EDF+D and vendor formats | Planned |
| V8 | Synchronised video | Planned |

### Annotation

| ID | Requirement | Status |
| --- | --- | --- |
| A1 | Stage epochs with single keys | Done |
| A2 | Mark, resize, retype, accept, reject and delete events | Done |
| A3 | Notes on events | Done |
| A4 | **Epoch labels** from a list (artefact, uncertain, arousal-rich, teaching case, REM without atonia, and more) and custom labels | Done |
| A5 | **Epoch notes** in free text, shown in the epoch ruler and the compare table | Done |
| A7 | **Events numbered** by type through the night, and grouped by epoch in the list and the CSV | Done |
| A8 | **Import a SOMNOmedics DOMINO text export**: stages, events, markers, with a preview. Tried on one real export | Done |
| A6 | Import scoring from EDF+ annotations and CSV; export CSV | Done |

### Algorithms and comparison

| ID | Requirement | Status |
| --- | --- | --- |
| G1 | Leg, breathing, oxygen and arousal detectors, tunable, results waiting for review | Done |
| G2 | **Explainable sleep stager** with a reason for every epoch | Done |
| G3 | Algorithm stages stored separately from the doctor's | Done |
| G4 | **Human vs algorithm staging**: agreement, Cohen's kappa, confusion matrix, per-stage agreement | Done |
| G5 | Disagreement list with the algorithm's reason and the doctor's note, click to go there | Done |
| G6 | Human vs algorithm events for every event type (sensitivity, precision, F1) | Done |
| G7 | Copy algorithm stages into unscored epochs only, as one undoable step | Done |
| G8 | Add own algorithms from a folder | Done |
| G10 | **Why this stage**: every AASM rule for Wake, N1, N2, N3 and REM per epoch, measured value, met or not, why not the others | Done |
| G11 | Waves behind a stage (alpha, spindles, K-complexes, slow waves, eye movements) marked on the signals | Done |
| G12 | Stager measured against human scoring (Sleep-EDF, healthy people): kappa 0.58 on 10 unseen nights. Three patients (CAP): kappa 0.29 to 0.39, N3 mostly missed | Partial |
| G9 | Validated staging model (trained on Sleep-EDF / SomnaScore data) | Planned |

### Leg movement cause

| ID | Requirement | Status |
| --- | --- | --- |
| L1 | Evidence around every leg movement: breathing, oxygen, arousal, rhythm, on one time axis | Done |
| L2 | Pattern by fixed, stated rules: breathing, periodic, both, isolated | Done |
| L3 | Finds airflow drops that nobody scored; says so when breathing was not recorded | Done |
| L4 | Doctor's judgement per movement, stored apart from the rules, undoable | Done |
| L5 | Rules checked on real nights with airflow, oxygen and both legs, against doctors | Planned |

### Signal maths

| ID | Requirement | Status |
| --- | --- | --- |
| M1 | Adjustable filter; raw, filtered and size of any signal | Done |
| M2 | Spectrum with band powers, and frequency over time | Done |
| M3 | Repeat interval, and timing against another signal | Done |
| M4 | Every view states its method; results can go into the epoch note | Done |

### Cases for improving the algorithms

| ID | Requirement | Status |
| --- | --- | --- |
| D1 | Save case: conclusion, confidence, reasoning, saved as a version | Done |
| D2 | De-identified zip, only after permission is confirmed; notes left out by default; never sent by the app | Done |
| D3 | Records what the doctor changed in each algorithm's marks, and the algorithm's settings | Done |
| D4 | Compare algorithms with doctors over a folder of cases (`python -m psgleg.casefile`) | Done |
| D5 | Agreed way for doctors to hand cases over | Planned |

### Feedback and updates

| ID | Requirement | Status |
| --- | --- | --- |
| U1 | Feedback from the Help menu, on public forms that warn against patient data | Done |
| U2 | Check for a new version on request, or at start if switched on | Done |
| U3 | Every version tag is tested, built for both Mac types and released automatically | Done |
| U4 | App signed and notarised by Apple, so it opens without a warning | Planned |
| U5 | Feedback without a GitHub account | Planned |

### AI

| ID | Requirement | Status |
| --- | --- | --- |
| I1 | Local model connection and model choice | Done |
| I2 | Explain the current epoch | Done |
| I3 | Draft report summary | Done |
| I4 | AI output saved with the scoring, marked as AI draft, with model name and time | Done |

### Version control and audit

| ID | Requirement | Status |
| --- | --- | --- |
| C1 | Unlimited undo and redo in a session | Done |
| C2 | Change log in the scoring file with reviewer and time | Done |
| C3 | **Named versions** with message, author and time | Done |
| C4 | Versions linked by SHA-256 hash chain; broken chain is reported | Done |
| C5 | Compare a version with the current scoring (stages, events, labels changed) | Done |
| C6 | Restore a version as one undoable step | Done |
| C7 | Sign-off: lock a version as the reported one | Planned |

### Report

| ID | Requirement | Status |
| --- | --- | --- |
| R1 | Leg movement indices by the 2026 IRLSSG/EURLSSG/WSS standards | Done |
| R2 | Sleep architecture (TST, efficiency, stage percentages) | Done |
| R3 | Human vs algorithm agreement in the report | Done |
| R4 | Doctor-approved AI summary in the report | Done |

## 8. How we measure it

- Time to review one night, first pass and doctor review, against the current workflow.
- Epoch agreement and kappa between doctor and stager, per stage, on the pilot nights.
- Share of algorithm events the doctor accepts unchanged (precision in use).
- How often the AI explanation is rated useful (thumbs in a later version).
- Zero patient data leaving the Mac (checked in the network log during the pilot).

## 9. Non-goals for now

- Not a medical device and not a diagnosis. Research and evaluation use.
- No cloud sync and no multi-user editing.
- The AI does not score epochs or events.

## 10. Architecture

```
psgleg/
  edf.py         EDF reader (memory-mapped) and writer
  events.py      Event model and types
  epochs.py      Epoch labels and notes
  session.py     One recording and its scoring: undo, log, save, import, export
  versions.py    Named versions, hash chain, diff, restore
  algorithms.py  Event detectors and agreement
  aasm.py        Wave detectors, AASM rules in order, and the reasons for and against each stage
  domino.py      Import of DOMINO text exports
  staging.py     Older band power stager
  compare.py     Human vs algorithm statistics
  rules.py       Leg movement rules (2026 standards)
  ai.py          Local model client and prompts
  linked.py      How other signals behave around an event
  report.py      Report and PDF
  maths.py       Filters, spectrum, repeats, lag
  legcause.py    What each leg movement goes with
  casefile.py    De-identified case zip, and comparison over many cases
  plots.py       Stacked plots with a shared axis
  maths_panel.py, legs_panel.py, case_dialog.py   Maths tab, Leg cause tab, Save case
  canvas.py      Trace view and overview hypnogram
  panels.py      Side panels: Epoch, Compare, Versions, AI
  main.py        Main window, menus, background jobs
```

Scoring file `name.psgleg.json` (format version 3): roles, doctor stages, epoch labels and notes, events,
algorithm stages with reasons, leg causes, case conclusion, algorithm settings, AI notes, change log. Versions live next to it in `name.psgleg.versions/`.

## 11. Risks

| Risk | Mitigation |
| --- | --- |
| The rule-based stager is mistaken for a validated scorer | Labelled "not validated" everywhere; its reasons are visible; measured agreement is stated (G12), and it is weak for N1, N3 and REM |
| Leg cause patterns are read as a diagnosis, or are wrong on real nights | The tab says RLS is diagnosed from the history; evidence is shown; only tried on synthetic breathing so far (L5) |
| A shared case identifies a patient | Header, date and annotations removed, notes opt-in, permission required. Signals themselves stay sensitive: store them securely |
| AI states something wrong with confidence | Gets only measured facts, output is a draft, the doctor edits and accepts |
| PyQt6 licence (GPL) | Commercial licence or PySide6 before sale |
| Leg rules written from page proofs | Recheck against the published paper |

## 12. Open questions

1. ~~Rename the app now that it reviews the whole PSG?~~ Decided 23 Dec 2026: keep the name PSG Leg Studio.
2. Which pilot nights and which doctors for the first human vs algorithm study?
3. Should a signed-off version lock editing, or only mark the report as final?
