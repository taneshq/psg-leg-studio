"""Maths tab: the doctor picks a signal, a stretch of time and a filter, and sees the numbers behind the trace."""
from __future__ import annotations
import numpy as np
from .qt import QtWidgets
from . import maths
from .canvas import COL, FILT
from .epochs import EPOCH
from .panels import Panel, fill, label, table
from .plots import Lane, PlotStack

VIEWS = ["Trace, filter and size", "Frequency content", "Frequency over time", "Does it repeat?", "Against another signal"]
HOW = {
    0: "Filter: 2nd-order Butterworth, run forwards and backwards, so nothing shifts in time. Size: the filtered signal "
       "without its sign, averaged over 0.15 s. Baseline: 25th percentile of the size over 30 s, as the leg detector uses.",
    1: "Welch's method: 4 s windows (30 s for signals under 40 Hz), half overlapping. The curve is in dB, so 10 dB is ten "
       "times the power. The table gives each band's share of the power from 0.5 to 45 Hz, after your filter.",
    2: "Power in 2 s windows every 0.25 s, dark is strong. Colours run from the weakest 5% to the strongest of this stretch.",
    3: "Autocorrelation of the signal's size: the size is compared with itself, shifted by each interval. 1 is a perfect "
       "repeat, 0 is none. Periodic leg movements repeat every 10 to 90 s, but so can apneas: check the airflow the same way.",
    4: "Cross-correlation: how well the two match when one is shifted against the other. For breathing, oxygen and pulse it "
       "uses the moments they rise or fall. A steady rhythm matches again every cycle, so the match closest to 0 s is given. "
       "A shared rhythm is not proof of cause, and breathing times are good to about 2 s."}
RANGES = ["This page", "This epoch", "Selected event, 15 s each side", "5 minutes around", "10 minutes around"]


def num(v):
    return f"{v:.0f}" if abs(v) >= 1000 else f"{v:.3g}"


class MathsPanel(Panel):
    def __init__(self, main):
        super().__init__(main)
        self.sig, self.other = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        self.what = QtWidgets.QComboBox(); self.what.addItems(VIEWS)
        self.range = QtWidgets.QComboBox(); self.range.addItems(RANGES)
        self.lo, self.hi, self.notch = QtWidgets.QDoubleSpinBox(), QtWidgets.QDoubleSpinBox(), QtWidgets.QComboBox()
        for b, top in ((self.lo, 200), (self.hi, 500)):
            b.setRange(0, top); b.setDecimals(2); b.setSuffix(" Hz"); b.setSpecialValueText("off"); b.setKeyboardTracking(False)
            b.valueChanged.connect(self.draw)
        for t, v in (("no mains filter", 0), ("50 Hz filter", 50), ("60 Hz filter", 60)):
            self.notch.addItem(t, v)
        form = QtWidgets.QFormLayout(); form.setContentsMargins(0, 0, 0, 0)
        form.addRow("Signal", self.sig); form.addRow("Show", self.what); form.addRow("Compare with", self.other)
        form.addRow("Time", self.range)
        r = QtWidgets.QHBoxLayout()
        for w in (QtWidgets.QLabel("from"), self.lo, QtWidgets.QLabel("to"), self.hi, self.notch):
            r.addWidget(w)
        form.addRow("Filter", r)
        self.form = form
        self.plot, self.plot2 = PlotStack(230), PlotStack(150)
        self.found, self.how = label(), label()
        self.how.setStyleSheet("color: #5f6b7a")
        self.bands = table(["Band", "Range", "Power", "Share"]); self.bands.setMaximumHeight(165)
        self.keep = QtWidgets.QPushButton("Add these numbers to the epoch note"); self.keep.clicked.connect(self.to_note)
        self.lay.addLayout(form); self.lay.addWidget(self.plot, 3); self.lay.addWidget(self.plot2, 2)
        for w in (self.found, self.bands, self.how, self.keep):
            self.lay.addWidget(w)
        self.sig.currentTextChanged.connect(self.new_signal)
        for w in (self.other, self.what, self.range, self.notch):
            w.currentIndexChanged.connect(self.draw)
        self.plot.clicked.connect(self.jump)
        self.rec, self.text = None, ""

    # --- choosing ----------------------------------------------------------------
    def fill_signals(self):
        rec = self.s.rec
        self.rec = rec
        labs = [c.label for c in rec.channels]
        leg = next((c.label for c in rec.roles("Leg L", "Leg R", "Leg L+R")), labs[0])
        flow = next((c.label for r in ("Airflow", "Nasal pressure", "Thorax", "Abdomen", "SpO2", "Leg R", "Leg L", "EEG")
                     for c in rec.roles(r) if c.label != leg), labs[-1])
        for box, first in ((self.sig, self.main.canvas.channel or leg), (self.other, flow)):
            box.blockSignals(True); box.clear(); box.addItems(labs); box.setCurrentText(first); box.blockSignals(False)
        self.new_signal(draw=False)

    def set_signal(self, lab):
        if self.s and self.rec is self.s.rec:
            self.sig.setCurrentText(lab)

    def new_signal(self, *_, draw=True):
        if not self.s:
            return
        c = self.s.rec.by_label.get(self.sig.currentText())
        lo, hi = FILT.get(c.role, (0, 0)) if c else (0, 0)
        for b, v in ((self.lo, lo), (self.hi, hi if c and hi < .45 * c.fs else 0)):
            b.blockSignals(True); b.setValue(v); b.blockSignals(False)
        if draw:
            self.draw()

    def span(self):
        c, D = self.main.canvas, self.s.rec.duration
        a, b = c.t0, c.t0 + c.win
        k = self.range.currentIndex()
        if k == 1:
            a, b = self.epoch() * EPOCH, (self.epoch() + 1) * EPOCH
        elif k == 2 and c.sel:
            a, b = c.sel.start - 15, c.sel.end + 15
        elif k >= 3:
            m, half = (c.sel.start if c.sel else (a + b) / 2), 150 if k == 3 else 300
            a, b = m - half, m + half
        return max(0.0, a), min(D, b)

    def jump(self, x):
        if self.what.currentIndex() in (0, 2, 4):
            self.main.canvas.goto(x - self.main.canvas.win / 2)

    def refresh(self):
        if not self.s:
            return
        if self.rec is not self.s.rec:
            self.fill_signals()
        self.draw()

    # --- drawing -------------------------------------------------------------------
    def draw(self, *_):
        if not self.s or self.rec is not self.s.rec or not self.isVisible():
            return
        k = self.what.currentIndex()
        self.plot2.setVisible(k == 4); self.bands.setVisible(k == 1); self.how.setText(HOW[k])
        self.form.setRowVisible(self.other, k == 4)
        self.text = ""
        try:
            self.text = self.compute(k)
        except ValueError as e:
            self.plot.clear(str(e)); self.plot2.clear()
            self.found.setText("")
        else:
            self.found.setText(self.text)
        self.keep.setEnabled(bool(self.text))

    def compute(self, k):
        rec, (a, b) = self.s.rec, self.span()
        c = rec.by_label[self.sig.currentText()]
        lo, hi, notch = self.lo.value(), self.hi.value(), self.notch.currentData()
        t0, raw, y = maths.stretch(rec, c.label, a, b, lo, hi, notch)
        if len(y) < max(8, 2 * c.fs):
            raise ValueError("This stretch is too short for a calculation. Choose a longer time.")
        col, unit, x = COL.get(c.role, "#24476b"), c.unit, t0 + np.arange(len(y)) / c.fs
        win = 4.0 if c.fs >= 40 else 30.0
        m = maths.measure(y, c.fs, win)
        sel = self.main.canvas.sel
        bands = [(sel.start, sel.end, "#5f6b7a", "")] if sel else []
        clock = rec.clock
        flt = f"{lo:g} to {hi:g} Hz" if lo and hi else f"above {lo:g} Hz" if lo else f"below {hi:g} Hz" if hi else "off"
        base = f"<b>{c.label}</b>, {clock(a)} to {clock(b)}, filter {flt}{f', {notch} Hz removed' if notch else ''}: "
        if k == 0:
            lanes = [Lane("Raw", x, raw, "#7a8794", unit), Lane("Filtered", x, y, col, unit)]
            extra = ""
            if c.role not in maths.LEVEL and c.role not in maths.BREATH:
                e, bl = maths.envelope(y, c.fs)
                marks = []
                if c.role.startswith("Leg") and unit == "µV":
                    r = float(np.median(bl))
                    marks = [(r + 8, "leg movement starts: baseline + 8 µV"), (r + 2, "")]
                    extra = f", size at most {num(e.max())} {unit}, resting baseline {num(r)} {unit}"
                lanes.append(Lane("Size", x, e, col, unit, lo=0, marks=marks, also=(bl, "resting baseline")))
            self.plot.show_lanes(lanes, a, b, "Clock time", clock, bands)
            return (base + (f"median {num(m['median'])} {unit}, lowest {num(m['low'])}, highest {num(m['high'])}" if c.role in maths.LEVEL else
                            f"RMS {num(m['rms'])} {unit}, highest minus lowest {num(m['p2p'])} {unit}")
                    + (f", strongest at {m['peak_hz']:.2g} Hz" if "peak_hz" in m and c.role not in maths.LEVEL else "") + extra + ".")
        if k == 1:
            f, p = maths.spectrum(y, c.fs, win)
            top = min(f[-1], hi * 1.5 if hi else 60 if c.fs >= 100 else f[-1])
            ok = (f > 0) & (f <= top)
            if not p[ok].max() > 0:
                raise ValueError("The signal is flat here, so it has no frequency content.")
            db = 10 * np.log10(np.maximum(p[ok], p[ok].max() * 1e-8))
            pw = maths.band_powers(f, p)
            self.plot.show_lanes([Lane("Power density", f[ok], db, col, f"dB of {unit or 'unit'}²/Hz")], 0, top, "Frequency (Hz)",
                                 lambda v: f"{v:.1f}", lines=[(m["peak_hz"], f"strongest {m['peak_hz']:.2g} Hz")])
            fill(self.bands, [[n, f"{l:g}-{h:g} Hz", f"{v:.3g} {unit}²", f"{s * 100:.0f}%"] for n, l, h, v, s in pw])
            return base + f"strongest at {m['peak_hz']:.2g} Hz. " + ", ".join(f"{n.lower()} {s * 100:.0f}%" for n, *_, s in pw) + "."
        if k == 2:
            if c.fs < 20:
                raise ValueError("This signal is sampled too slowly for this view. Use Frequency content.")
            f, t, db = maths.spectrogram(y, c.fs)
            ok = f <= (hi if hi else min(60, f[-1]))
            self.plot.show_lanes([Lane("Frequency (Hz), dark is strong", t0 + t, db[ok], rows=f[ok])], a, b, "Clock time", clock, bands)
            return base + f"strongest at {m['peak_hz']:.2g} Hz over the whole stretch."
        at, v = maths.size_series(y, c.fs, c.role)
        if b - a < 120:
            raise ValueError("This needs at least 2 minutes of signal. Set Time to 5 minutes around.")
        if k == 3:
            lags, r, best, rb = maths.repeats(v)
            if not len(lags):
                raise ValueError("The signal's size does not change here, so nothing can repeat.")
            self.plot.show_lanes([Lane("Repeat strength", lags, r, col, lo=min(-.5, float(r.min())), hi=1.0, marks=[(0, "")])],
                                 0, lags[-1], "Interval (s)", lambda q: f"{q:.0f}", bands=[(10, 90, "#1c6e8c", "")],
                                 lines=[(best, f"every {best:.0f} s, r = {rb:.2f}")] if best else ())
            if best is None or rb < .1:
                return base + "no repeat between 10 and 90 s stands out."
            word = "clear" if rb >= .4 else "weak"
            return base + f"a {word} repeat every <b>{best:.0f} s</b> (r = {rb:.2f})."
        o = rec.by_label[self.other.currentText()]
        if o is c:
            raise ValueError("Choose a different signal to compare with.")
        olo, ohi = FILT.get(o.role, (0, 0))
        ot, _, oy = maths.stretch(rec, o.label, a, b, olo, ohi, notch)
        oat, ov = maths.size_series(oy, o.fs, o.role)
        slow = lambda q: q.role in maths.BREATH | maths.LEVEL
        lags, r, best, rb = maths.lag(maths.change(v) if slow(c) else v, maths.change(ov) if slow(o) else ov)
        ocol = COL.get(o.role, "#24476b")
        name = lambda q: "Level of " if q.role in maths.LEVEL else "Size of "
        self.plot.show_lanes([Lane(name(c) + c.label, t0 + at, v, col, unit), Lane(name(o) + o.label, ot + oat, ov, ocol, o.unit)],
                             a, b, "Clock time", clock, bands)
        if best is None:
            self.plot2.clear("One of the two signals does not change here.")
            return ""
        self.plot2.show_lanes([Lane("Relation", lags, r, "#24476b", lo=-1, hi=1, marks=[(0, "")])], lags[0], lags[-1],
                              f"{o.label} later than {c.label} by (s)", lambda q: f"{q:.0f}", lines=[(best, f"{best:+.1f} s, r = {rb:.2f}")])
        if abs(rb) < .2:
            return base + f"no clear relation with {o.label} (strongest r = {rb:.2f})."
        when = "at the same time" if abs(best) < .5 else f"about <b>{abs(best):.1f} s {'later' if best > 0 else 'earlier'}</b>"
        return base + f"where it grows, {o.label} {'grows' if rb > 0 else 'shrinks'} {when} (r = {rb:.2f})."

    def to_note(self):
        import re
        t = re.sub(r"<[^>]+>", "", self.text)
        if self.s and t:
            a, b = self.span()
            i = self.epoch() if self.range.currentIndex() < 2 else int((a + b) / 2 // EPOCH)
            old = self.s.epoch_notes.get(i, "")
            self.s.set_epoch_note(i, (old + "\n" if old else "") + "[Measured] " + t)
            self.main.statusBar().showMessage(f"Added to the note of epoch {i + 1}.", 5000)
