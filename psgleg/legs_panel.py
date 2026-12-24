"""Leg cause tab: every leg movement with the breathing, oxygen and rhythm around it, for the doctor to judge."""
from __future__ import annotations
import numpy as np
from .qt import QtGui, QtWidgets, Qt
from . import legcause, maths
from .canvas import COL, FILT
from .events import TYPES
from .legcause import CAUSES, PATTERNS
from .panels import Panel, fill, label, table
from .plots import Lane, PlotStack
from .staging import pick_eeg

AROUND = 60.0
DOT = {"breathing": "#1c6e8c", "periodic": "#a3283a", "neutral": "#8a949f", "missing": "#b7791f"}
WORD = {"breathing": "for breathing", "periodic": "for periodic", "neutral": "neutral", "missing": "missing"}
SHORT = {"breathing": "Breathing", "periodic": "Periodic", "both": "Both", "isolated": "Isolated", "other": "Other", "unsure": "Cannot tell"}


class LegsPanel(Panel):
    def __init__(self, main):
        super().__init__(main)
        self.top = label()
        self.filter = QtWidgets.QComboBox()
        self.filter.addItems(["All leg movements", "Not judged by you yet", "You and the rules differ"] + list(PATTERNS.values()))
        self.filter.currentIndexChanged.connect(lambda _: self.fill())
        self.list = table(["Time", "Leg", "Stage", "Rules say", "Interval", "Breath", "SpO2", "You say"])
        self.list.horizontalHeaderItem(5).setToolTip("Seconds from the end of the breathing event to the movement")
        self.list.setMinimumHeight(130)
        self.list.itemSelectionChanged.connect(self.on_row)
        self.plot = PlotStack(300)
        self.plot.clicked.connect(lambda x: self.main.canvas.goto(self.at + x - self.main.canvas.win / 2) if self.cur else None)
        self.why = label()
        g = QtWidgets.QGridLayout(); self.btns = {}
        for i, (k, t) in enumerate(CAUSES.items()):
            b = QtWidgets.QPushButton(t); b.setCheckable(True); b.clicked.connect(lambda _=False, k=k: self.judge(k))
            g.addWidget(b, i // 3, i % 3); self.btns[k] = b
        show = QtWidgets.QPushButton("Show on the traces"); show.clicked.connect(self.show_traces)
        show.setToolTip("Legs, breathing, oxygen, pulse and two EEG signals on a 2 minute page around this movement.")
        g.addWidget(show, 1, 2)
        self.lay.addWidget(self.top); self.lay.addWidget(self.filter); self.lay.addWidget(self.list, 2)
        self.lay.addWidget(self.plot, 3); self.lay.addWidget(self.why)
        self.lay.addWidget(QtWidgets.QLabel("<b>Your judgement of this movement</b>")); self.lay.addLayout(g)
        self.night, self.key, self.failed = None, None, None
        self.evs, self.cur, self.at = [], None, 0.0

    def night_key(self):
        rec = self.s.rec
        return (id(rec), *(c.label for c in rec.roles("Airflow", "Nasal pressure", "SpO2")))

    def refresh(self):
        if not self.s:
            return
        key = self.night_key()
        if key != self.key:
            self.top.setText("Reading breathing and oxygen of the whole recording…")
            if self.main.job:                       # try again when the running task ends
                return self.main.after_job(self.refresh)
            rec = self.s.rec

            def done(n):
                self.night, self.key = n, key
                self.refresh()
            return self.main.start(lambda pr: legcause.night(rec, pr), done, "Reading breathing and oxygen")
        self.evs = legcause.analyse(self.night, self.s.result().moves, list(self.s.events.values()))
        sel = self.main.canvas.sel
        if sel and any(p.id == sel.id for e in self.evs for p in e.move.parts):
            self.cur = sel.id
        self.fill()

    def current(self):
        return next((e for e in self.evs if any(p.id == self.cur for p in e.move.parts)), None)

    def fill(self):
        if not self.s or self.night is None:
            return
        n = legcause.summary(self.evs)
        if not self.evs:
            self.top.setText("No leg movements yet. Run a leg movement algorithm, or mark them on a leg signal.")
        else:
            head = (f"{n['sleep']} leg movements in sleep" if n["sleep"] else f"{len(self.evs)} leg movements, sleep not staged yet")
            t = (f"<b>{head}</b>: {n['breathing']} with breathing, {n['periodic']} periodic, "
                 f"{n['both']} both, {n['isolated']} isolated."
                 + (f" {n['wake']} more in wake." if n["wake"] else "")
                 + (f" {n['unstaged']} more in epochs without a stage." if n["sleep"] and n["unstaged"] else ""))
            if not n["judged"]:
                t += ("<br><b>Breathing was not recorded or scored</b>, so none of these can be called free of a breathing cause. "
                      "If there is an airflow signal, set its role in the Signals panel.")
            if n["unscored_drops"]:
                t += f"<br>{n['unscored_drops']} follow an airflow drop that is not scored as a breathing event."
            if n["both_judged"]:
                t += f"<br>You agree with the rules on {n['agree']} of {n['both_judged']} you judged."
            self.top.setText(t + "<br><span style='color:#5f6b7a'>RLS itself is diagnosed from the patient's history. "
                                 "These are patterns, not a diagnosis.</span>")
        k = self.filter.currentIndex()
        want = [lambda e: True, lambda e: not e.cause, lambda e: e.cause and e.cause != e.pattern,
                *(lambda e, p=p: e.pattern == p for p in PATTERNS)][k]
        self.rows = [e for e in self.evs if want(e)]
        num = lambda v, u="": "" if v is None else f"{v:.1f}{u}"
        self.list.blockSignals(True)
        fill(self.list, [[self.s.rec.clock(e.move.start), "+".join(sorted({p.side or "?" for p in e.move.parts})), e.move.stage,
                          SHORT[e.pattern] + ("" if e.judged else " ?"), num(e.interval, " s"), num(e.after, " s"),
                          "" if e.sat_drop is None else f"{-round(e.sat_drop) or 0}%", SHORT.get(e.cause, "")] for e in self.rows],
             [e.move.parts[0].id for e in self.rows])
        for j, w in enumerate((68, 34, 40, 74, 54, 48, 42)):
            self.list.setColumnWidth(j, w)
        cur = self.current()
        if cur in self.rows:
            self.list.selectRow(self.rows.index(cur))
        self.list.blockSignals(False)
        self.detail()

    def on_row(self):
        r = self.list.selectionModel().selectedRows()
        if r:
            e = self.rows[r[0].row()]
            self.cur = e.move.parts[0].id
            self.main.canvas.select(self.s.events[self.cur], show=True)
            self.detail()

    def detail(self):
        e = self.current()
        for k, b in self.btns.items():
            b.setEnabled(e is not None); b.setChecked(bool(e) and e.cause == k)
        if not e:
            self.why.setText("")
            return self.plot.clear("Choose a leg movement to see the other signals around it.")
        self.why.setText(f"<b>Rules say: {PATTERNS[e.pattern]}</b>" + ("" if e.judged else " (breathing unknown)") + "".join(
            f"<br><span style='color:{DOT[k]}'>●</span> {t} <span style='color:#5f6b7a'>[{WORD[k]}]</span>" for k, t in legcause.explain(e)))
        self.draw(e)

    def draw(self, e):
        rec, self.at = self.s.rec, e.move.start
        a, b = max(0.0, self.at - AROUND), min(rec.duration, self.at + AROUND)
        lanes = []
        first = lambda *r: next(iter(rec.roles(*r)), None)
        flow, eeg = first("Airflow") or first("Nasal pressure"), next(iter(pick_eeg(rec, 1)), None)
        chans = rec.roles("Leg L", "Leg R", "Leg L+R")[:2] + [c for c in (flow, first("Thorax"), first("Abdomen"), first("SpO2"), eeg) if c]
        for c in chans:
            fast = c is eeg
            lo, hi = (8, 30) if fast else FILT.get(c.role, (0, 0))
            t0, _, y = maths.stretch(rec, c.label, a, b, lo, hi)
            if not len(y):
                continue
            x, title, unit, kw = t0 - self.at + np.arange(len(y)) / c.fs, c.label, c.unit, {}
            if c.role.startswith("Leg"):
                y, title = maths.envelope(y, c.fs)[0], f"{c.label}: size"; kw = dict(lo=0)
            elif fast:
                x, y = maths.size_series(y, c.fs, c.role); x = x + t0 - self.at
                title, kw = f"{c.label}: fast activity, 8 to 30 Hz", dict(lo=0)
            elif c.role == "SpO2":
                y = np.where((y < 40) | (y > 101), np.nan, y)
            lanes.append(Lane(title, x, y, COL.get(c.role, "#24476b"), unit, **kw))
        bands = [(v.start - self.at, v.end - self.at, TYPES[v.type][2], "") for v in self.s.events.values()
                 if v.status != "rejected" and TYPES[v.type][1] == "resp" and v.end > a and v.start < b]
        if e.drop:
            bands.append((e.drop[0] - self.at, e.drop[1] - self.at, "#b7791f", ""))
        self.plot.show_lanes(lanes, -AROUND, AROUND, "Seconds from the start of the movement. Blue: breathing event."
                             + (" Amber: unscored airflow drop." if e.drop else ""), lambda v: f"{v:.0f}", bands, [(0, "")])

    def judge(self, cause):
        e = self.current()
        if not e:
            return
        i = self.rows.index(e) if e in self.rows else -1
        nxt = self.rows[i + 1].move.parts[0].id if 0 <= i < len(self.rows) - 1 else None
        new = "" if e.cause == cause else cause
        self.s.set_leg_cause([self.s.events[p.id] for p in e.move.parts], new)
        if new and nxt:                                  # move on, as staging does
            self.cur = nxt
            self.main.canvas.select(self.s.events[nxt], show=True)
        self.refresh()

    def show_traces(self):
        e = self.current()
        if e:
            self.main.show_leg_context(e.move.start)
