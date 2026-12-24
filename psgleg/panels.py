"""Side panels for epoch review, human vs algorithm comparison, versions and AI.

Each panel gets the main window, reads the open session from it (`main.s`) and redraws in
refresh(). They change the scoring only through Session methods, so every change is undoable
and written into the change log.
"""
from __future__ import annotations
from .qt import QtCore, QtGui, QtWidgets, Qt
from . import ai, compare, versions
from .epochs import EPOCH, LABELS
from .events import TYPES

STAGE_NAMES = {"W": "Wake", "N1": "N1", "N2": "N2", "N3": "N3", "R": "REM", "?": "not scored"}


def table(heads, stretch=True):
    t = QtWidgets.QTableWidget(0, len(heads))
    t.setHorizontalHeaderLabels(heads)
    t.verticalHeader().hide()
    t.verticalHeader().setDefaultSectionSize(22)
    t.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
    t.horizontalHeader().setStretchLastSection(stretch)
    t.setShowGrid(False)
    return t


def fill(t, rows, data=None):
    """rows: lists of cell texts. data: optional value stored on each row's first cell."""
    t.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            it = QtWidgets.QTableWidgetItem(str(v))
            if j == 0 and data is not None:
                it.setData(Qt.ItemDataRole.UserRole, data[i])
            t.setItem(i, j, it)


def label(text=""):
    l = QtWidgets.QLabel(text)
    l.setWordWrap(True)
    l.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return l


def pct(v):
    return "-" if v is None else f"{v * 100:.0f}%"


class Panel(QtWidgets.QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.lay = QtWidgets.QVBoxLayout(self)

    @property
    def s(self):
        return self.main.s

    def epoch(self):
        return int(self.main.canvas.t0 // EPOCH)

    def refresh(self):
        pass


class EpochPanel(Panel):
    """The epoch on screen: both stages, the algorithm's reason, the doctor's labels and note."""

    def __init__(self, main):
        super().__init__(main)
        self.head, self.reason, self.facts, self.inside = label(), label(), label(), label()
        self.facts.setStyleSheet("color: #5f6b7a")
        box = QtWidgets.QGroupBox("Labels")
        g = QtWidgets.QGridLayout(box)
        self.checks = {}
        for i, name in enumerate(LABELS):
            c = QtWidgets.QCheckBox(name)
            c.toggled.connect(self.labels_changed)
            g.addWidget(c, i // 2, i % 2)
            self.checks[name] = c
        self.custom = QtWidgets.QLineEdit(placeholderText="Other labels, separated by commas")
        self.custom.editingFinished.connect(self.labels_changed)
        g.addWidget(self.custom, len(LABELS) // 2 + 1, 0, 1, 2)
        self.note = QtWidgets.QPlainTextEdit(placeholderText="Note for this epoch: what you see and why you staged it so.")
        self.note.setMaximumHeight(110)
        save = QtWidgets.QPushButton("Save note"); save.clicked.connect(self.save_note)
        prev = QtWidgets.QPushButton("◀ Disagreement"); prev.clicked.connect(lambda: self.main.step_disagreement(-1))
        nxt = QtWidgets.QPushButton("Disagreement ▶"); nxt.clicked.connect(lambda: self.main.step_disagreement(1))
        why = QtWidgets.QPushButton("Why this stage? All AASM rules"); why.clicked.connect(lambda: self.main.show_tab(self.main.stage_panel))
        ask = QtWidgets.QPushButton("Ask AI about this epoch"); ask.clicked.connect(lambda: self.main.ai_panel.explain_epoch())
        r1 = QtWidgets.QHBoxLayout(); r1.addWidget(save); r1.addStretch(1)
        r2 = QtWidgets.QHBoxLayout(); r2.addWidget(prev); r2.addWidget(nxt)
        for w in (self.head, self.reason, self.facts, self.inside, box, QtWidgets.QLabel("<b>Note</b>"), self.note):
            self.lay.addWidget(w)
        self.lay.addLayout(r1); self.lay.addLayout(r2); self.lay.addWidget(why); self.lay.addWidget(ask); self.lay.addStretch(1)
        self.shown = None        # epoch whose note is in the editor

    def refresh(self):
        if not self.s:
            return
        i = self.epoch()
        if self.shown is not None and self.shown != i:
            self.save_note(self.shown)          # moving on keeps what was typed
        s, st = self.s, self.s.algo_staging()
        doc = s.stages[i]
        alg = st.stages[i] if st and i < len(st.stages) else None
        mark = "" if not alg or doc == "?" else " ✓ agree" if alg == doc else " ✗ disagree"
        self.head.setText(f"<b>Epoch {i + 1}</b> of {len(s.stages)}, {s.rec.clock(i * EPOCH)}<br>"
                          f"Doctor: <b>{STAGE_NAMES[doc]}</b> &nbsp; Algorithm: <b>{STAGE_NAMES.get(alg, '-') if alg else 'not run'}</b>{mark}")
        if alg:
            self.reason.setText(f"<i>Algorithm's reason</i> (confidence {st.confidence[i]:.2f}): {st.reasons[i]}")
            f = st.features[i]
            parts = [f"{k} {f[k] * 100:.0f}%" for k in ("delta", "theta", "alpha", "sigma", "beta")]
            parts.append(f"slow waves {f['slow_waves'] * 100:.0f}%")
            if "n2_signs" in f:
                parts += [f"alpha rhythm {f['alpha_rhythm'] * 100:.0f}%", f"spindles {sum(f['spindles'])}", f"K-complexes {sum(f['k'])}"]
                parts += [f"eye movements {f['rem']}"] if f["rem"] is not None else []
                parts += [f"chin {f['chin']:.1f}x relaxed"] if f["low_tone"] is not None else ["chin not usable"]
            else:
                parts += [f"{n} {f[k]:.1f}x median" for k, n in (("chin", "chin"), ("eog", "eyes")) if f.get(k) is not None]
            self.facts.setText(" · ".join(parts))
        else:
            self.reason.setText("Run the sleep stager (Compare tab) to see the algorithm's stage and reason.")
            self.facts.setText("")
        num = s.event_numbers()
        here = [f"{e.type} {num[e.id]} ({e.start - i * EPOCH:.0f} to {e.end - i * EPOCH:.0f} s)" for e in s.sorted()
                if e.id in num and e.end > i * EPOCH and e.start < (i + 1) * EPOCH]
        self.inside.setText("<b>Events in this epoch:</b> " + (", ".join(here) or "none"))
        have = s.epoch_labels.get(i, [])
        for name, c in self.checks.items():
            c.blockSignals(True); c.setChecked(name in have); c.blockSignals(False)
        self.custom.setText(", ".join(l for l in have if l not in LABELS))
        if self.shown != i or not self.note.hasFocus():
            self.note.setPlainText(s.epoch_notes.get(i, ""))
        self.shown = i

    def labels_changed(self, *_):
        if self.s and self.shown is not None:
            chosen = [n for n, c in self.checks.items() if c.isChecked()] + self.custom.text().split(",")
            self.s.set_epoch_labels(self.shown, chosen)

    def save_note(self, i=None):
        if self.s and self.shown is not None:
            self.s.set_epoch_note(self.shown if i is None or i is False else i, self.note.toPlainText())


class ComparePanel(Panel):
    """Doctor vs algorithm: stages epoch by epoch, then events detector by detector."""

    def __init__(self, main):
        super().__init__(main)
        self.run_btn = QtWidgets.QPushButton("Run sleep stager"); self.run_btn.clicked.connect(main.run_stager)
        self.copy_btn = QtWidgets.QPushButton("Fill unscored epochs"); self.copy_btn.clicked.connect(main.copy_stages)
        self.copy_btn.setToolTip("Copies the algorithm's stage into epochs you have not staged. Your stages stay. Undoable.")
        r = QtWidgets.QHBoxLayout(); r.addWidget(self.run_btn); r.addWidget(self.copy_btn)
        self.summary = label("Run the sleep stager, then stage epochs yourself, to compare.")
        self.confusion = table(["Doctor \\ Algo", "W", "N1", "N2", "N3", "R", "Total"], stretch=False)
        self.confusion.setMaximumHeight(170)
        self.diffs = table(["Epoch", "Time", "Doctor", "Algo", "Conf", "Reason", "Note"])
        self.diffs.cellClicked.connect(self.go)
        self.events_btn = QtWidgets.QPushButton("Compare event detectors with the doctor")
        self.events_btn.clicked.connect(main.compare)
        self.events = table(["Detector", "Doctor", "Found", "Matched", "Sensitivity", "Precision", "F1"])
        self.events.setMaximumHeight(190)
        self.rates = label()
        self.rates.setStyleSheet("color: #5f6b7a")
        self.lay.addLayout(r)
        for w in (self.summary, self.confusion, QtWidgets.QLabel("<b>Epochs where doctor and algorithm differ</b>"),
                  self.diffs):
            self.lay.addWidget(w)
        self.lay.setStretchFactor(self.diffs, 1)
        for w in (self.events_btn, self.events, self.rates):
            self.lay.addWidget(w)

    def refresh(self):
        if not self.s:
            return
        st = self.s.algo_staging()
        self.copy_btn.setEnabled(st is not None)
        self.rates.setText(self.rate_text())
        if not st:
            self.summary.setText("Run the sleep stager, then stage epochs yourself, to compare.")
            self.confusion.setRowCount(0); self.diffs.setRowCount(0)
            return
        g = compare.stage_agreement(self.s.stages, st.stages)
        k = "-" if g.kappa is None else f"{g.kappa:.2f}"
        per = ", ".join(f"{s} {pct(v['recall'])}" for s, v in g.per_stage.items() if v["doctor"])
        self.summary.setText(f"<b>{st.name}</b><br>{g.epochs} epochs staged by both. Agreement <b>{pct(g.accuracy)}</b>, "
                             f"Cohen's kappa <b>{k}</b>. Algorithm agrees with the doctor's: {per or '-'}.")
        rows = []
        for a in compare.SCORED:
            row = [g.confusion[a, b] for b in compare.SCORED]
            rows.append([STAGE_NAMES[a]] + row + [sum(row)])
        fill(self.confusion, rows)
        for i, a in enumerate(compare.SCORED):
            it = self.confusion.item(i, i + 1)
            it.setBackground(QtGui.QColor("#dcefe2"))
        self.confusion.resizeColumnsToContents()
        s = self.s
        fill(self.diffs, [[i + 1, s.rec.clock(i * EPOCH), s.stages[i], st.stages[i], f"{st.confidence[i]:.2f}",
                           st.reasons[i], s.epoch_notes.get(i, "")] for i in g.disagreements], g.disagreements)
        for j, w in enumerate((46, 60, 46, 40, 40, 260)):
            self.diffs.setColumnWidth(j, w)
        for i in range(self.diffs.rowCount()):
            self.diffs.item(i, 5).setToolTip(self.diffs.item(i, 5).text())

    def rate_text(self):
        r = compare.review_rates(self.s.events.values(), set(self.main.algos))
        if not r:
            return ""
        parts = [f"{self.main.algos[k].name.split(': ')[-1]}: {v['accepted']} accepted, {v['rejected']} rejected, "
                 f"{v['waiting']} waiting" for k, v in r.items()]
        return "How you reviewed algorithm marks: " + "; ".join(parts) + "."

    def go(self, row, _):
        i = self.diffs.item(row, 0).data(Qt.ItemDataRole.UserRole)
        self.main.goto_epoch(i)

    def show_events(self, res, truth_note):
        fill(self.events, [[n, str(r["truth"]), str(r["found"]), str(r["matched"]), pct(r["sensitivity"]),
                            pct(r["precision"]), pct(r["f1"])] for n, r in res])
        self.events.resizeColumnsToContents()
        self.main.statusBar().showMessage(truth_note, 15000)


class VersionsPanel(Panel):
    """Named versions of the scoring: save, compare with now, restore."""

    def __init__(self, main):
        super().__init__(main)
        self.msg = QtWidgets.QLineEdit(placeholderText="What this version is, e.g. 'first pass' or 'after second read'")
        self.msg.returnPressed.connect(self.commit)
        self.save_btn = QtWidgets.QPushButton("Save version"); self.save_btn.clicked.connect(self.commit)
        r = QtWidgets.QHBoxLayout(); r.addWidget(self.msg, 1); r.addWidget(self.save_btn)
        self.list = table(["#", "Time (UTC)", "By", "Message", "Check"])
        self.list.itemSelectionChanged.connect(self.show_diff)
        self.diff = label("Select a version to see how it differs from the scoring now.")
        self.restore_btn = QtWidgets.QPushButton("Restore selected version"); self.restore_btn.clicked.connect(self.restore)
        self.chain = label(); self.chain.setStyleSheet("color: #5f6b7a")
        self.lay.addLayout(r)
        for w in (self.list, self.diff, self.restore_btn, self.chain):
            self.lay.addWidget(w)
        self.lay.setStretchFactor(self.list, 1)
        self.cache = []

    def refresh(self):
        if not self.s:
            return
        self.cache = self.s.versions()
        fill(self.list, [[v.n, v.time.replace("T", " ")[:16], v.author, v.message, "ok" if v.ok else "CHANGED"]
                         for v in reversed(self.cache)], [v.n for v in reversed(self.cache)])
        for j, w in enumerate((30, 110, 70, 150)):
            self.list.setColumnWidth(j, w)
        bad = [v.n for v in self.cache if not v.ok]
        self.chain.setText(("Chain broken at version " + ", ".join(map(str, bad)) + ": a file was edited or removed outside the app."
                            if bad else f"{len(self.cache)} versions, hash chain intact.") + f"\nStored in {self.s.versions_dir.name}")
        self.show_diff()

    def selected(self):
        r = self.list.selectionModel().selectedRows()
        if not r:
            return None
        n = self.list.item(r[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        return next((v for v in self.cache if v.n == n), None)

    def show_diff(self):
        v = self.selected()
        self.restore_btn.setEnabled(v is not None)
        if v and self.s:
            self.diff.setText(f"<b>Version {v.n} to now:</b> " + versions.describe(versions.diff(v.state, self.s.snapshot())))
        else:
            self.diff.setText("Select a version to see how it differs from the scoring now.")

    def commit(self):
        if not self.s:
            return
        try:
            v = self.s.commit(self.msg.text())
        except OSError as e:
            return self.main.error("Could not save the version", str(e))
        self.msg.clear()
        self.main.save()
        self.main.statusBar().showMessage(f"Saved version {v.n} ({v.hash[:12]}).", 6000)
        self.refresh()

    def restore(self):
        v = self.selected()
        if v:
            if not v.ok and QtWidgets.QMessageBox.question(
                    self, "Version changed", "This version's file was changed outside the app. Restore it anyway?") \
                    != QtWidgets.QMessageBox.StandardButton.Yes:
                return
            self.s.restore(v)
            self.main.statusBar().showMessage(f"Restored version {v.n}. Edit > Undo takes it back.", 8000)


class AiPanel(Panel):
    """Local model: explains an epoch, drafts the report summary. The doctor edits and approves."""

    def __init__(self, main):
        super().__init__(main)
        self.model = QtWidgets.QComboBox(); self.model.setEditable(True)
        self.model.currentTextChanged.connect(lambda t: main.settings.setValue("ai_model", t))
        find = QtWidgets.QPushButton("Find models"); find.clicked.connect(self.find_models)
        r = QtWidgets.QHBoxLayout(); r.addWidget(QtWidgets.QLabel("Model")); r.addWidget(self.model, 1); r.addWidget(find)
        self.state = label("Runs on this Mac through Ollama. The model sees measurements and notes, not signals or names.")
        self.state.setStyleSheet("color: #5f6b7a")
        self.explain_btn = QtWidgets.QPushButton("Explain current epoch"); self.explain_btn.clicked.connect(self.explain_epoch)
        self.report_btn = QtWidgets.QPushButton("Draft report summary"); self.report_btn.clicked.connect(self.draft_report)
        r2 = QtWidgets.QHBoxLayout(); r2.addWidget(self.explain_btn); r2.addWidget(self.report_btn)
        self.out = QtWidgets.QPlainTextEdit(placeholderText="AI drafts appear here. Edit them before you use them.")
        self.to_note = QtWidgets.QPushButton("Add to epoch note"); self.to_note.clicked.connect(self.add_to_note)
        self.to_report = QtWidgets.QPushButton("Use in report"); self.to_report.clicked.connect(self.use_in_report)
        r3 = QtWidgets.QHBoxLayout(); r3.addWidget(self.to_note); r3.addWidget(self.to_report)
        self.history = QtWidgets.QListWidget(); self.history.setMaximumHeight(120)
        self.history.currentRowChanged.connect(self.show_old)
        self.lay.addLayout(r)
        for w in (self.state,):
            self.lay.addWidget(w)
        self.lay.addLayout(r2); self.lay.addWidget(self.out, 1); self.lay.addLayout(r3)
        self.lay.addWidget(QtWidgets.QLabel("Earlier drafts")); self.lay.addWidget(self.history)
        self.model.addItem(main.settings.value("ai_model", ai.DEFAULT_MODEL))
        self.last = None        # (kind, epoch) of the draft in the editor

    def refresh(self):
        if not self.s:
            return
        self.history.blockSignals(True)
        self.history.clear()
        for n in reversed(self.s.ai_notes):
            where = f"epoch {n['epoch'] + 1}" if n.get("epoch") is not None else "report"
            self.history.addItem(f"{n['time'][:16].replace('T', ' ')}  {n['kind']} · {where} · {n['model']}")
        self.history.blockSignals(False)

    def show_old(self, row):
        if 0 <= row < len(self.s.ai_notes):
            n = self.s.ai_notes[-1 - row]
            self.out.setPlainText(n["text"])
            self.last = (n["kind"], n.get("epoch"))

    def find_models(self):
        try:
            names = ai.models()
        except ai.AiError as e:
            return self.state.setText(str(e))
        cur = self.model.currentText()
        self.model.clear(); self.model.addItems(names or [cur])
        if cur in names:
            self.model.setCurrentText(cur)
        self.state.setText(f"{len(names)} local models found.")

    def epoch_facts(self, i):
        s, st = self.s, self.s.algo_staging()
        a, b = i * EPOCH, (i + 1) * EPOCH
        ev = [f"{TYPES[e.type][0]} {e.start - a:.0f}-{e.end - a:.0f} s" for e in s.sorted()
              if e.status != "rejected" and e.end > a and e.start < b][:12]
        facts = dict(epoch=i + 1, clock=s.rec.clock(a), doctor=s.stages[i] if s.stages[i] != "?" else None,
                     labels=s.epoch_labels.get(i, []), note=s.epoch_notes.get(i, ""), events=ev,
                     neighbours=" ".join(s.stages[max(0, i - 3):i + 4]))
        if st and i < len(st.stages):
            facts.update(algorithm=st.stages[i], reason=st.reasons[i], confidence=st.confidence[i], features=st.features[i])
        return facts

    def run(self, prompt, kind, epoch):
        model = self.model.currentText().strip() or ai.DEFAULT_MODEL
        s = self.s
        self.state.setText(f"Asking {model}. A local model can take a minute.")

        def done(text):
            s.add_ai_note(kind, model, text, epoch)
            self.out.setPlainText(text)
            self.last = (kind, epoch)
            self.state.setText(f"Draft from {model}. Check it against the trace before you use it.")
            self.refresh()
        self.main.start(lambda pr: ai.ask(prompt, model), done, f"Asking {model}")

    def explain_epoch(self):
        if not self.s:
            return
        self.main.show_tab(self)
        self.main.epoch_panel.save_note()
        i = self.epoch()
        self.run(ai.epoch_prompt(self.epoch_facts(i)), "epoch explanation", i)

    def draft_report(self):
        if not self.s:
            return
        s = self.s
        r, a = s.result().summary, compare.architecture(s.stages)
        facts = {"Total sleep time (min)": round(a["TST_min"], 1), "Sleep efficiency": pct(a["SE"]),
                 "Sleep latency (min)": a["latency_min"], "REM latency (min)": a["REM_latency_min"],
                 **{f"{k} share of sleep": pct(a[k + "_pct"]) for k in ("N1", "N2", "N3", "R")},
                 "AHI (/h)": None if r["AHI"] is None else round(r["AHI"], 1),
                 "PLMS index, resp-related excluded (/h)": None if r["PLMSI-rr"] is None else round(r["PLMSI-rr"], 1),
                 "Arousals": r["arousals"], "Respiratory events": r["respiratory events"]}
        notes = [f"Epoch {i + 1}: {t}" for i, t in sorted(s.epoch_notes.items())][:30]
        notes += [f"{s.rec.clock(e.start)} {TYPES[e.type][0]}: {e.note}" for e in s.sorted() if e.note][:20]
        self.run(ai.report_prompt(facts, notes), "report summary", None)

    def add_to_note(self):
        text = self.out.toPlainText().strip()
        if self.s and text:
            i = self.last[1] if self.last and self.last[1] is not None else self.epoch()
            old = self.s.epoch_notes.get(i, "")
            self.s.set_epoch_note(i, (old + "\n\n" if old else "") + "[AI draft, reviewed] " + text)
            self.main.statusBar().showMessage(f"Added to the note of epoch {i + 1}.", 5000)

    def use_in_report(self):
        text = self.out.toPlainText().strip()
        if self.s and text:
            self.s.set_report_summary(text)
            self.main.statusBar().showMessage("The report now uses this summary. It is shown as approved by you.", 6000)
