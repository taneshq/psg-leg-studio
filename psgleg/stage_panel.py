"""Why stage tab: every AASM rule for every stage of the epoch on screen, met or not, with the waves that decided it."""
from __future__ import annotations
from .qt import QtWidgets, Qt
from . import aasm
from .epochs import EPOCH
from .panels import Panel, fill, label, table

FULL = {"W": "Wake", "N1": "N1", "N2": "N2", "N3": "N3", "R": "REM"}
SIGN = {True: ("✓", "#1f7a4d"), False: ("✗", "#a3283a"), None: ("?", "#8a6d1f")}


class StagePanel(Panel):
    def __init__(self, main):
        super().__init__(main)
        self.head = label()
        self.run_btn = QtWidgets.QPushButton("Run the AASM stager"); self.run_btn.clicked.connect(main.run_stager)
        nav = QtWidgets.QHBoxLayout()
        for t, d in (("◀ Epoch", -1), ("Epoch ▶", 1)):
            b = QtWidgets.QPushButton(t); b.clicked.connect(lambda _=False, d=d: main.goto_epoch(max(0, min(len(self.s.stages) - 1, self.epoch() + d))))
            nav.addWidget(b)
        self.number = QtWidgets.QSpinBox(); self.number.setPrefix("Go to epoch "); self.number.setMinimum(1); self.number.setKeyboardTracking(False)
        self.number.valueChanged.connect(lambda v: main.goto_epoch(v - 1))
        nav.addWidget(self.number)
        self.text = QtWidgets.QTextBrowser(); self.text.setStyleSheet("background: white; color: #1d2733;")
        self.found = table(["Wave", "From", "Length", "Signal"]); self.found.setMaximumHeight(170)
        self.found.cellClicked.connect(self.zoom)
        self.stage_btns = QtWidgets.QHBoxLayout()
        for s, t in FULL.items():
            b = QtWidgets.QPushButton(t); b.setToolTip("Set your own stage for this epoch"); b.clicked.connect(lambda _=False, s=s: self.set(s))
            self.stage_btns.addWidget(b)
        self.lay.addLayout(nav); self.lay.addWidget(self.head); self.lay.addWidget(self.run_btn); self.lay.addWidget(self.text, 1)
        self.lay.addWidget(QtWidgets.QLabel("<b>Waves found in this epoch</b> (click to zoom in)")); self.lay.addWidget(self.found)
        self.lay.addWidget(QtWidgets.QLabel("<b>Your stage</b>")); self.lay.addLayout(self.stage_btns)

    def staging(self):
        return self.s.algo_stages.get(aasm.AasmStager.id) if self.s else None

    def set(self, s):
        self.s.set_stages({self.epoch(): s})

    def refresh(self):
        if not self.s:
            return
        i, st = self.epoch(), self.staging()
        n = len(self.s.stages)
        self.number.blockSignals(True); self.number.setMaximum(n); self.number.setValue(i + 1); self.number.blockSignals(False)
        self.run_btn.setVisible(st is None)
        doc = self.s.stages[i]
        if not st:
            self.head.setText(f"<b>Epoch {i + 1}</b> of {n}. Your stage: <b>{FULL.get(doc, 'not staged')}</b>.")
            self.text.setHtml("<p>Run the AASM stager to see why this epoch is Wake, N1, N2, N3 or REM.</p>")
            return self.found.setRowCount(0)
        got = st.stages[i]
        same = "" if doc == "?" else " You agree." if doc == got else " <b>You differ.</b>"
        self.head.setText(f"<b>Epoch {i + 1}</b> of {n}, {self.s.rec.clock(i * EPOCH)}. Rules: <b>{FULL[got]}</b>. "
                          f"Yours: <b>{FULL.get(doc, 'not staged')}</b>.{same}")
        self.text.setHtml(self.html(st, i, got))
        rows = aasm.marks_in(st, i * EPOCH, (i + 1) * EPOCH)
        fill(self.found, [[aasm.NAMES[k], f"{a - i * EPOCH:.1f} s", f"{b - a:.1f} s", c] for k, a, b, c in rows], [(a, b, c) for _, a, b, c in rows])
        for j, w in enumerate((140, 60, 60)):
            self.found.setColumnWidth(j, w)

    def html(self, st, i, got):
        crit = aasm.criteria(st.features, i, st.stages, st.params)
        h = [f"<p style='font-size:14px'><b>Why {FULL[got]}:</b> {st.reasons[i]}</p>"]
        for s in [got] + [x for x in aasm.STAGES if x != got]:
            back = "#e4efe8" if s == got else "#f3f5f8"
            title = f"{FULL[s]}: chosen" if s == got else f"Why not {FULL[s]}?"
            h.append(f"<table width='100%' cellpadding='4' cellspacing='0'><tr><td colspan='3' bgcolor='{back}'><b>{title}</b>"
                     + ("" if s == got else f"<br><span style='color:#5f6b7a'>{aasm.why_not(crit, s)}</span>") + "</td></tr>")
            for ok, rule, seen in crit[s]:
                m, c = SIGN[ok]
                h.append(f"<tr><td width='16' style='color:{c}'><b>{m}</b></td><td>{rule}<br><span style='color:#5f6b7a'>{seen}</span></td></tr>")
            h.append("</table>")
        h.append("<p style='color:#5f6b7a'>Rules are tried in this order: alpha rhythm, waking eyes, slow waves, K-complex or spindle, REM signs, "
                 "then what continues from the epoch before. ? means the signal is missing. The rules follow the AASM manual; how each wave "
                 "is detected is a design choice, tunable in the Algorithms tab. Not a validated scorer.</p>")
        return "".join(h)

    def zoom(self, row, _):
        a, b, lab = self.found.item(row, 0).data(Qt.ItemDataRole.UserRole)
        self.main.canvas.channel = lab
        self.main.canvas.show_span(a - 2, b + 2, lab)
