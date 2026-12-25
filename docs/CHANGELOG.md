# Changelog

Every change to the app gets an entry here, and the PRD status column is updated with it.

## 0.5.0 (25 Dec 2026): import from SOMNOmedics DOMINO

### Added
- **Import scoring from a DOMINO text export** (File menu, `domino.py`): sleep profile, all scored events and user markers from a
  folder of .txt files. Shows what it found, and what would be replaced, before anything changes. Handles midnight and warns
  when the dates differ. Undo takes it back, and importing twice adds nothing twice.
- Events that belong to no recorded signal, and markers, are named along the top of the signals. The Events tab shows a marker's text.
- Imported breathing events, arousals and desaturations go on the airflow, EEG or SpO2 signal when one was recorded.
- Channel names of two open PhysioNet databases are recognised: CAP Sleep Database (Italian: Flusso, TORACE, ADDDOME, TIB Sx, TIB Dx)
  and St Vincent's (Lefteye, RightEye, EMG, C3A2, ribcage).

### Changed
- Slow waves, K-complexes and spindles are measured on a lead against the ear or mastoid (C4-A1) when there is one, as AASM asks.
  Between two scalp leads (Fp2-F4) slow waves look too small.
- The report warns when no leg movements are marked: leg indices of 0 mean nothing if the legs were not recorded or scored.

### Fixed
- Leg channels recorded with a low-pass filter under 30 Hz (it is in the EDF header) are refused with the reason. Before, slow
  artefact on such a channel gave thousands of false leg movements.
- Signals whose voltage scale was lost in the export are shown without a unit, and are not staged or scored for leg movements.
  Before, every epoch of such a file was called N1.
- Imported stages whose epochs start exactly half an epoch off were rounded unevenly, which left out some epochs and doubled others.
  This affected every import (EDF+, CSV). Now each stage moves the same way.

### Tests
- 108 tests, 41 of them new, with made-up files. Also tried on one real DOMINO export: event counts match the files.
- First try on patients, CAP Sleep Database, one night each, stages against the experts: sdb1 kappa 0.39, sdb3 0.29, plm8 0.39. N3 is
  mostly missed (0 %, 23 %, 8 % found): these nights have no frontal lead against the ear.
- St Vincent's ucddb003, breathing events: 186 of the experts' 305 found, and 192 of the app's 226 confirmed.

## 0.4.0 (25 Dec 2026): zoom, explained AASM stages, numbered epochs and events

### Added
- **Zoom in time**, down to half a second: pinch on the trackpad, Cmd and scroll (both around the pointer), Zoom buttons,
  Cmd +, Cmd -, Cmd 0 for one epoch, or drag across a stretch (Z). Double-click an event to zoom to it.
- **Enlarge one signal** by double-clicking it (or E), and double-click again for all signals. Option and scroll changes the
  height of the signal under the pointer.
- **Why stage tab** (`aasm.py`, `stage_panel.py`, Cmd+Y). For every epoch: each AASM rule for Wake, N1, N2, N3 and REM with
  the measured value, met or not, which rule decided, and what speaks against the other stages. A missing signal is shown as "?".
- **New stager "AASM rules, explained"**. Finds alpha rhythm, spindles, K-complexes, slow waves, rapid eye movements and
  chin tone, marks them on the signals, and applies the rules in order, including N2 and REM continuing from the epoch
  before. It is now the default; the older band power stager stays in the Algorithms tab.
- **Numbers.** Every epoch in the ruler is a coloured box with its number and stage, with a strong line between epochs and
  every second one tinted. Epoch numbers run along the night overview. Events are numbered by type through the night, on the
  signal and in the Events tab, where they are grouped under their epoch. The event CSV has new last columns `number` and `epoch`.

### Changed
- Cmd + and Cmd - now zoom in time (before: signal height, now Cmd+Option + and -). Redo is Shift+Cmd+Z only.

### Fixed
- Zooming was limited to fixed page lengths of 5 seconds or more.
- Both stagers now work when the chin channel is stored as a slow level (1 Hz); before, the stager stopped with an error.
- A chin channel that hardly changes all night is recognised as unusable instead of being read as relaxed.

### Tests
- 67 tests, 10 of them new.
- Stager against human scoring, Sleep-EDF (39 nights, 20 healthy people, 42,307 epochs from 30 minutes before to 30 minutes
  after sleep). Limits were set on 29 nights. On the 10 nights not used for that: 69 % agreement, kappa 0.58 (per night 0.44
  to 0.76), against 42 % and 0.16 for the older stager. Right share per stage: Wake 73 %, N1 45 %, N2 85 %, N3 52 %, REM 51 %.
  This is below what is usual between two human scorers. Two EEG leads and no patients with sleep disorders: not a clinical validation.

## 0.3.0 (25 Dec 2026): signal maths, leg movement cause, shared cases

### Added
- **Leg cause tab** (`legcause.py`, `legs_panel.py`). Every leg movement with the breathing, oxygen, arousal and rhythm
  around it, and a pattern by fixed rules: breathing (OSA-type), periodic (PLM/RLS-type), both, or isolated. Uses scored
  breathing events, or falls in airflow (30 % or more, 10 s or longer) where none is scored. Says so when breathing was not
  recorded. The doctor judges each movement; the judgement is stored apart from the rules, and is undoable.
  These rules are design choices on top of the 2026 standard's time window, and are not validated. They do not diagnose RLS.
- **Maths tab** (`maths.py`, `maths_panel.py`, `plots.py`). For any signal and stretch of time, with an adjustable
  filter: raw, filtered and size; spectrum and band powers; frequency over time; repeat interval (autocorrelation);
  timing against another signal (cross-correlation). Each view states its method. Results can go into the epoch note.
- **Save case** (File menu, toolbar, Ctrl+Shift+K; `casefile.py`, `case_dialog.py`). The doctor's conclusion,
  confidence and reasoning, saved as a version. Optional zip for improving the algorithms, only after confirming
  permission: stages, events, what the doctor changed in each algorithm's marks, leg movement evidence and
  judgements, algorithm settings, and the signals as a de-identified EDF. Notes are left out unless included on purpose.
- `python -m psgleg.casefile FOLDER` compares the algorithms with the doctors over a folder of cases.
- **Feedback and updates** (Help menu, `online.py`). Three feedback forms on GitHub (problem, wrong scoring, idea) and a
  check for new versions. Only the app and macOS version go along, never a recording, scoring or note. The check at start is
  off until switched on.
- First public release: GPL v3 licence, issue forms, and automatic builds for Apple silicon and Intel on every version tag.
- View "Leg movement cause": legs, breathing, oxygen, pulse and two EEG signals.
- Recognises DX1-DX2, SX1-SX2 and EMG1-EMG2 (CAP Sleep Database) as right leg, left leg and chin.
- The report shows the doctor's conclusion and judgements. The event CSV has a new last column, `doctor_cause`.

### Changed
- Scoring file format 3 (leg causes, case, settings of each algorithm run). Formats 1 and 2 still open.

### Fixed
- The arousal detector could take the square root of a tiny negative number on real EEG and lose those samples.

### Tests
- 57 tests, 13 of them new. Also tried on one real recording (CAP Sleep Database brux1: legs and EEG, no airflow).
  The breathing rules have so far only been tried on synthetic data.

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
