# PSG Leg Studio

A Mac app for doctors to review polysomnography the way they read it: every signal in parallel on one time axis,
epoch by epoch. Stage and label epochs, write notes, mark events, then compare your scoring with transparent
algorithms that give a reason for every epoch. A local AI model explains and drafts, and named versions keep every
stage of the review. Python and PyQt6.

Research and evaluation use. It is not a medical device, and its algorithms have only been tested on synthetic data.

Product requirements: [docs/PRD.md](docs/PRD.md). Changes: [docs/CHANGELOG.md](docs/CHANGELOG.md).

## Get the Mac app

**With GitHub (no Mac needed to build).** Put this folder in a repository, open Actions > Mac app > Run workflow,
then download the .dmg for Apple silicon or Intel.

**On a Mac.** Install Python 3.11 or newer, then run `bash packaging/build_mac.sh`. The .dmg appears in `dist`.

Without an Apple Developer ID the app is unsigned, so macOS blocks it the first time. Open it once, then go to
System Settings > Privacy & Security and choose Open Anyway. To give it to doctors, sign and notarise it:
set `CODESIGN_IDENTITY` and `NOTARY_PROFILE` before the build script.

**Run without packaging (Mac):** double-click `Start PSG Leg Studio.command`. `Build Mac app.command` makes the app and .dmg.

**On any system:** `pip install -r requirements.txt` then `python run.py`.

## Scoring

1. Open an EDF or EDF+ file, or File > Open demo recording (64 synthetic signals).
2. Check signal roles in the left panel. Leg channels need the role Leg L and Leg R.
3. Score or import sleep stages. Indices per hour need them.
4. Label the epoch and write a note in the Epoch tab.
5. Choose a mark type and drag on a signal, or run an algorithm and review its marks.
6. Run the sleep stager and open the Compare tab to see where you and the algorithm differ, and why.
7. Save a version when a stage of the review is done (first pass, second read, signed off).

| Do this | How |
| --- | --- |
| Mark an event | Drag on a signal |
| Change its length | Drag an edge |
| Accept / reject / delete | Return / X / Delete |
| Undo / redo | Cmd+Z / Shift+Cmd+Z, without limit in a session |
| Next event to review | N |
| Mark type | L leg, S RLS, A arousal, O C M apneas, H hypopnea, D desaturation |
| Sleep stage | W, 1, 2, 3, R |
| Note for this epoch | Ctrl+Shift+N |
| Next / previous disagreement with the algorithm | G / Shift+G |
| Ask the AI about this epoch | Ctrl+I |
| Save a version | Ctrl+Alt+S |
| Save the case | Ctrl+Shift+K |
| Maths of the chosen signal | Ctrl+M |
| Page | Left and right arrows |

Dashed outline: algorithm mark waiting for review. Solid: drawn or accepted by a doctor. Dotted grey: rejected.
Scoring saves next to the recording as `name.psgleg.json`, with a history of each change. It holds no patient name
unless the file name does.

## Human vs algorithm

The sleep stager (`psgleg/staging.py`) writes a stage, a confidence and a reason for every epoch, for example
"Slow waves over 75 µV in 38% of the epoch (N3 needs 20%)". Its stages are kept apart from yours and never
change them. The Compare tab shows agreement, Cohen's kappa, the confusion matrix and every epoch that differs.
"Fill unscored epochs" copies its stages only into epochs you have not staged. The stager is a transparent
baseline, not a validated scorer; its limits can be tuned in the Algorithms tab.

## RLS-type or OSA-type leg movement?

Both look the same on the leg signal. The **Leg cause** tab lines each movement up with airflow, effort, oxygen and EEG,
lists the evidence for each side, and names the pattern by the fixed rules in `psgleg/legcause.py`. You then judge it
yourself. RLS is diagnosed from the patient's history: the tab shows patterns, not a diagnosis. Without an airflow signal
it marks the result as unknown.

## Signal maths

The **Maths** tab (Ctrl+M) works on the signal you click: filter, size, spectrum, frequency over time, repeat interval, and
timing against another signal. Each view says how it is calculated, and the numbers can go into the epoch note.

## Save case

File > Save case (Ctrl+Shift+K) keeps your conclusion and saves a version next to the recording. If the recording may be
used for it, it also makes a zip for improving the algorithms, without file name, patient fields, date or your name. The
app does not send it. `python -m psgleg.casefile FOLDER` compares algorithms and doctors over a folder of such cases.

## Versions

Save scoring writes the current state (and saves on its own every few seconds). Save version keeps a named copy in
`name.psgleg.versions/`, with your name, the time and a SHA-256 hash that links it to the version before. The
Versions tab compares any version with the scoring now and restores it; Edit > Undo takes a restore back. If a
version file is edited outside the app, the chain shows as broken from that version on.

## AI

The AI tab and menu use a model running on this Mac through [Ollama](https://ollama.com) (default `gpt-oss:20b`).
It explains the current epoch, lists the evidence on each side when you and the algorithm disagree, and drafts the
report summary. The model receives measurements, labels and notes, never signals or the file name. Its text is a
draft: check it against the trace, then add it to an epoch note or use it in the report. Without Ollama the rest
of the app works as usual.

## Rules used

`psgleg/rules.py` follows the 2026 IRLSSG/EURLSSG/WSS standards (Fulda et al., doi 10.1016/j.sleep.2026.109429).
It was written from page proofs marked "not final", so compare it with the published version.

- The app reports PLMS indices with respiratory-related movements both excluded and included.
- RLS is a clinical diagnosis. The "RLS-related" mark is a doctor's label and never enters the PLM counts.
- The paper leaves open how unusable EMG affects sequences. Here it does not interrupt them or change the hours, and the report says so.
- The paper does not define an automatic method. Smoothing and baseline tracking in the detectors are design choices.

## Algorithms

Leg: smoothed envelope, peak amplitude, adaptive energy. Breathing: airflow drop. Also oxygen desaturation and EEG arousal.
Sleep stages: explainable rules (see above). Running an event algorithm replaces its unreviewed marks and keeps
everything a doctor reviewed.

**Add your own:** Algorithms > Open algorithms folder, copy `_example.py` to a new name, edit, then Reload algorithms.
The packaged app includes numpy and scipy only. For a PyTorch or ONNX model, add it to `requirements.txt` and rebuild.

## CSV import

Columns `start`, `duration` (or `end`), `type`, `channel`, in seconds from the start of the recording. Types can be the codes
in `psgleg/events.py` or common names such as "Obstructive Apnea", "Limb Movement (Left)" or "Stage N2".

## Limits

- Reads continuous EDF and EDF+. Not BDF, EDF+D or vendor formats: export those to EDF first.
- No video.
- The sleep stager has no AASM context rules (for example, N2 continuing until a K-complex-free arousal) yet.

## Licences

PyQt6 is GPL v3 or commercial. To ship a closed-source product, buy a PyQt licence, or install PySide6 (LGPL) instead of PyQt6:
the app uses whichever is present, though only PyQt6 has been tested.
