# Changelog

Every change to the app gets an entry here, and the PRD status column is updated with it.

## 0.2.0 (23 Dec 2026): PSG review for doctors

From a leg movement tool to a review app for the whole PSG. PRD requirement IDs in brackets.

### Added
- **Epoch labels and notes** [A4, A5]. Epoch tab: ten standard labels (artefact, uncertain, spindles, K-complexes,
  REM without atonia, teaching case and others), custom labels, and a free-text note. Shown in the epoch strip of
  the ruler. Undoable and in the change log. Epoch > Note for this epoch (Ctrl+Shift+N).
- **Explainable sleep stager** [G2, G3] (`staging.py`). Stages every epoch from EEG band power, AASM slow waves
  (0.5-2 Hz, over 75 µV, 20 % of the epoch), eye movements and chin tone, and writes the reason and a confidence.
  Stored apart from the doctor's stages. Tunable in the Algorithms tab. Not validated.
- **Compare tab** [G4-G7] (`compare.py`). Agreement, Cohen's kappa, confusion matrix, per-stage agreement, and every
  epoch where doctor and algorithm differ with the algorithm's reason and the doctor's note; click to go there.
  G / Shift+G jump to the next or previous disagreement. "Fill unscored epochs" copies algorithm stages only where
  the doctor has not staged. Event comparison now covers every detector (legs, breathing, oxygen, arousal), and the
  tab shows how many marks of each algorithm the doctor accepted or rejected.
- **Versions** [C3-C6] (`versions.py`). Save a named version (File > Save version, Ctrl+Alt+S, or the Versions tab).
  Versions form a SHA-256 hash chain in `name.psgleg.versions/`; an edited or missing file is reported. Compare any
  version with the scoring now, and restore it as one undoable step.
- **Local AI** [I1-I4] (`ai.py`, AI tab and menu). Explain the current epoch (Ctrl+I), with the evidence for each
  side when doctor and algorithm differ, and draft the report summary. Runs through Ollama on this Mac; the model
  gets measurements and notes, never signals or the file name. Drafts are kept with model and time; the doctor
  adds them to an epoch note or approves them for the report.
- **Report** [R2-R4]: sleep architecture (TST, efficiency, latencies, stage shares), doctor vs algorithm agreement,
  and the approved summary.
- File > Export epochs as CSV: doctor and algorithm stage, agreement, confidence, reason, labels and note per epoch.
- Overview hypnogram shows the algorithm's stages as a thin orange line and marks disagreements on top [V6].
- Demo version 2: eye movements in REM and wake, chin tone that drops in REM. An older demo is remade, and its
  scoring is kept as "Demo 64 channels (old demo).psgleg.json".
- Docs: `docs/PRD.md`, this changelog.

### Changed
- Scoring file format 2 (adds epoch labels and notes, algorithm stages, AI drafts, report summary). Format 1 files
  still open.
- The ruler is taller: epoch strip on top (doctor stage, algorithm stage where it differs, label tags, ✎ for a note),
  clock below.
- Side panel tabs: Epoch, Events, Compare, Algorithms, Linked, Average, Versions, AI, Report. Panels are found by
  name, not tab position.
- Typing in any text field keeps every key, so a note cannot stage an epoch or page the view by accident.
- Algorithms > Run all now runs the sleep stager too.

### Tests
- 44 tests, 7 of them new: stager on the demo, kappa and sleep architecture, epoch labels and notes, version chain and
  tampering, restore and undo, format 2 save and load, epoch CSV, AI panel with a stand-in model and with no model.

## 0.1.0 (22 Dec 2026)
- First version: EDF viewer with 64 signals, leg movement scoring by the 2026 IRLSSG/EURLSSG/WSS standards,
  leg, breathing, oxygen and arousal detectors, linked signals, average response, PDF report, Mac app packaging.
