# PSG Leg Studio

A free Mac app for doctors to view, annotate and analyse sleep studies (polysomnography, EDF files). Every signal runs in
parallel on one time axis, epoch by epoch. Stage and label epochs, mark events, write notes, look into the maths of any
signal, and compare your scoring with algorithms that give a reason for every epoch. Everything stays on your Mac.

**[Download the newest version](https://github.com/taneshq/psg-leg-studio/releases/latest)** ·
[Send feedback](https://github.com/taneshq/psg-leg-studio/issues/new/choose) ·
[Changes](docs/CHANGELOG.md) · [Requirements](docs/PRD.md)

![Leg movement after an obstructive apnea, with airflow, effort, oxygen and EEG on one time axis (synthetic demo data)](docs/screenshot.png)

> Research and evaluation use. **Not a medical device and not a diagnosis.** The algorithms are not clinically validated:
> they have mainly been tested on synthetic data, and the sleep stager on 39 nights of healthy people. The doctor decides.

## Install

1. Open the [newest release](https://github.com/taneshq/psg-leg-studio/releases/latest) and download the file for your Mac:
   `arm64` for M1 or later, `x86_64` for Intel. Needs macOS 14.4 or newer.
2. Open the .dmg and drag PSG Leg Studio to Applications.
3. The app is not signed by Apple yet, so macOS blocks the first start. Open it once, then go to System Settings >
   Privacy & Security and choose **Open Anyway**.
4. Try it with File > Open demo recording, then open your own EDF file.

To update, choose Help > Check for updates, download the new version and replace the old app. Your scoring files stay.

## Feedback

Use the app's **Help** menu, or the [feedback forms](https://github.com/taneshq/psg-leg-studio/issues/new/choose): something
does not work, an algorithm scored something wrongly, or an idea. You need a free GitHub account.

**The forms are public.** Never post patient names, dates, IDs, recordings, case files or screenshots of real patients. Describe
the signals in words instead.

## How the app is developed (SDLC)

Doctors' feedback drives each version. The same steps are followed every time:

```mermaid
flowchart LR
  A[1 Feedback] --> B[2 Triage] --> C[3 Requirement] --> D[4 Design and build] --> E[5 Test] --> F[6 Review] --> G[7 Release] --> H[8 Doctors update] --> A
```

| Step | What happens | Where it is recorded |
| --- | --- | --- |
| 1. Feedback | A doctor reports a problem, a wrong score or an idea | [Issues](https://github.com/taneshq/psg-leg-studio/issues) |
| 2. Triage | Wrong or lost scoring and privacy problems first, then crashes, then ideas. Posts with patient data are removed | Issue labels: `bug`, `scoring`, `enhancement` |
| 3. Requirement | The need gets an ID and a status: Planned, Partial or Done | [docs/PRD.md](docs/PRD.md) |
| 4. Design and build | Change on its own branch. A scoring rule states its source, and never overwrites the doctor's scoring | Branch and pull request |
| 5. Test | Automatic tests on every pull request. A fixed bug gets a test that would have caught it | [tests](tests), [Actions](https://github.com/taneshq/psg-leg-studio/actions) |
| 6. Review | Checklist: tests, changelog, requirement status, no patient data. Changes to scoring rules should be read by a sleep doctor | Pull request |
| 7. Release | A version tag tests and builds the app for both Mac types, starts each built app to check it, and publishes it | [Releases](https://github.com/taneshq/psg-leg-studio/releases), [docs/CHANGELOG.md](docs/CHANGELOG.md) |
| 8. Update | The app's update check points doctors to the new version, and the issue is closed | Help > Check for updates |

**Version numbers:** 0.3.**1** fixes something, 0.**4**.0 adds something, **1**.0.0 will be the first version checked against doctors
on real nights. **Older scoring files keep opening** in newer versions.

**To release:** set the number in `psgleg/__init__.py`, update the changelog and PRD, merge to `main`, then
`git tag -a v0.3.1 -m "PSG Leg Studio 0.3.1"` and `git push origin v0.3.1`. GitHub does the rest.

## Build it yourself

Install Python 3.11 or newer, then `pip install -r requirements.txt` and `python run.py`. On a Mac, double-click
`Start PSG Leg Studio.command` to run it, or `Build Mac app.command` to make the app and .dmg in `dist`. Tests:
`pip install pytest pyedflib`, then `QT_QPA_PLATFORM=offscreen python -m pytest -q tests`.

To sign and notarise, set `CODESIGN_IDENTITY` and `NOTARY_PROFILE` before `packaging/build_mac.sh`.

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
| Zoom in time | Pinch, or Cmd and scroll, or Cmd + and Cmd -. Cmd 0 goes back to one epoch |
| Zoom to a stretch | Z, then drag. Z again to go back to marking |
| Zoom to an event | Double-click it |
| Enlarge one signal, and back | Double-click the signal, or E |
| Height of one signal | Option and scroll on it, or Up and Down |
| Why this stage | Cmd+Y |

Dashed outline: algorithm mark waiting for review. Solid: drawn or accepted by a doctor. Dotted grey: rejected.
Scoring saves next to the recording as `name.psgleg.json`, with a history of each change. It holds no patient name
unless the file name does.

## Why Wake, N1, N2, N3 or REM?

The **Why stage** tab lists the AASM rules for all five stages in the current epoch, each with what was measured and whether it
is met, says which rule decided, and why the other stages were not chosen. The waves behind it (alpha rhythm, spindles, K-complexes,
slow waves, eye movements) are marked on the signals; click one in the list to zoom in. Set your own stage with the buttons below.

The rules follow the AASM manual, but how a wave is detected is a design choice (`psgleg/aasm.py`). On 10 Sleep-EDF nights not used
for setting the limits it agreed with the human scorer in 69 % of epochs (kappa 0.58). It misses about half of N1, N3 and REM, so
use it as a second look, not as the answer.

## Human vs algorithm

The sleep stager (`psgleg/aasm.py`) writes a stage, a confidence and a reason for every epoch, for example
"Slow waves over 75 µV fill 38% of the epoch (N3: at least 20%)". Its stages are kept apart from yours and never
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

## Import from SOMNOmedics DOMINO

File > Import scoring from a DOMINO text export, then choose the folder with the exported .txt files. It reads the sleep profile,
all scored events and the user markers (as notes), and shows what it found before anything changes. It matches by clock time, and
warns if the export and the recording have different dates. Curves and body position are not read. Tried on one real export.

## CSV import

Columns `start`, `duration` (or `end`), `type`, `channel`, in seconds from the start of the recording. Types can be the codes
in `psgleg/events.py` or common names such as "Obstructive Apnea", "Limb Movement (Left)" or "Stage N2".

## Limits

- Reads continuous EDF and EDF+. Not BDF, EDF+D or vendor formats: export those to EDF first.
- No video.

## Licence

[GNU General Public License v3](LICENSE), without any warranty. PyQt6 is used under the same licence. If you pass on a changed
version of the app, you must share its source code too.
