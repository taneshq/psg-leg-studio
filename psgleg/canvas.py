"""The multi-channel trace view."""
from __future__ import annotations
import numpy as np
from scipy import signal
from .qt import QtCore, QtGui, QtWidgets, Signal, Qt
from .events import Event, TYPES, RESP
from .rules import RESP_AFTER, RESP_BEFORE
from .epochs import EPOCH, tag

COL = {"EEG": "#24476b", "EOG": "#4d6f39", "Chin EMG": "#7b4a2d", "Leg L": "#a3283a", "Leg R": "#a3283a",
       "Leg L+R": "#a3283a", "Arm EMG": "#8a5a44", "ECG": "#b03060", "Airflow": "#1c6e8c", "Nasal pressure": "#1c6e8c",
       "Snore": "#5d6d7e", "Thorax": "#27766b", "Abdomen": "#27766b", "SpO2": "#1f7a4d", "Pulse": "#8a2c6b"}
FILT = {"EEG": (.3, 35), "EOG": (.3, 35), "Chin EMG": (10, 100), "Leg L": (10, 100), "Leg R": (10, 100),
        "Leg L+R": (10, 100), "Arm EMG": (10, 100), "ECG": (.3, 70), "Airflow": (.03, 5), "Thorax": (.03, 5),
        "Abdomen": (.03, 5), "Snore": (10, 100)}
RANGE = {"EEG": 200, "EOG": 300, "Chin EMG": 60, "Leg L": 200, "Leg R": 200, "Leg L+R": 200, "Arm EMG": 100}
DC = {"SpO2", "Pulse", "Position"}
GUTTER, RULER = 138, 50      # ruler: numbered epoch strip on top, clock below
STAGE_BACK = {"W": "#fbe3b5", "N1": "#d9ecf7", "N2": "#b7d6ee", "N3": "#8db8de", "R": "#f3c5c5", "?": "#dfe4ea"}
STAGE_WORD = {"W": "Wake", "R": "REM", "?": "not staged"}
WAVE = {"alpha": ("α", "#b7791f"), "spindle": ("spindle", "#2f7d5b"), "k": ("K", "#a3283a"), "slow": ("slow", "#24476b"), "rem": ("eyes", "#7a4fa3")}
MIN_WIN = .5


def display_filter(x, fs, role, raw, notch):
    if raw or role not in FILT or len(x) < 30:
        return x
    lo, hi = FILT[role]
    if hi < .45 * fs:
        sos = signal.butter(2, [lo, hi], "band", fs=fs, output="sos")
    elif lo < .45 * fs:
        sos = signal.butter(2, lo, "high", fs=fs, output="sos")
    else:
        return x
    x = signal.sosfiltfilt(sos, x, padlen=min(len(x) - 1, int(3 * fs)))
    if notch and notch < .45 * fs:
        b, a = signal.iirnotch(notch, 30, fs)
        x = signal.filtfilt(b, a, x, padlen=min(len(x) - 1, int(fs)))
    return x


class Canvas(QtWidgets.QAbstractScrollArea):
    selected = Signal(object)       # Event or None
    moved = Signal()                # view time changed
    message = Signal(str)
    picked = Signal(str)            # signal the doctor clicked on
    menu = Signal(object, object)   # Event, global position
    zoomed = Signal()               # page length changed by zooming
    focused = Signal()              # one signal enlarged, or back to all

    def __init__(self):
        super().__init__()
        self.s = None
        self.t0, self.win, self.lane = 0.0, 30.0, 34
        self.visible, self.ranges, self.gain = [], {}, {}
        self.raw, self.notch, self.links, self.waves = False, 0, True, True
        self.zoom_tool, self._before = False, None      # _before: signals and height before one was enlarged
        self.tool, self.sel, self.channel = "LM", None, None
        self._cache, self._drag = {}, None
        self.setMinimumSize(520, 300)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setMouseTracking(True)

    # --- state ---------------------------------------------------------------
    def set_session(self, s):
        self.s, self.t0, self.sel, self.channel, self._before = s, 0.0, None, None, None
        self.ranges, self.gain, self._cache = {}, {}, {}
        self.visible = [c.label for c in s.rec.channels]
        s.changed.connect(self._changed)
        self._bars()

    def _changed(self):
        if self.sel and self.sel.id in self.s.events:
            self.sel = self.s.events[self.sel.id]
        elif self.sel:
            self.sel = None
            self.selected.emit(None)
        self.viewport().update()

    def set_visible(self, labels):
        self.visible, self._before = labels, None
        self._bars()

    def fit(self):
        if self.visible:
            self.lane = max(9, (self.viewport().height() - RULER) // len(self.visible))
            self.verticalScrollBar().setValue(0)
            self.refresh()

    def set_lane(self, h):
        self.lane = max(9, min(220, int(h)))
        self.refresh()

    def refresh(self):
        self._cache.clear()
        self._bars()

    def _bars(self):
        page = max(1, self.viewport().height() - RULER)
        b = self.verticalScrollBar()
        b.setRange(0, max(0, len(self.visible) * self.lane - page))
        b.setPageStep(page)
        b.setSingleStep(self.lane)
        self.viewport().update()

    def goto(self, t):
        t = max(0.0, min(float(t), max(0.0, self.s.rec.duration - self.win)))
        if t != self.t0:
            self.t0 = t
            self._cache.clear()
            self.viewport().update()
            self.moved.emit()

    def set_window(self, w):
        if self.s:
            mid = self.sel.start if self.sel and self.t0 <= self.sel.start < self.t0 + self.win else None
            self.win = min(float(w), self.s.rec.duration)
            self._cache.clear()
            t = mid - self.win * .4 if mid is not None else self.t0
            if self.win >= 30 and mid is None:
                t = t // 30 * 30
            self.t0 = -1
            self.goto(t)

    def zoom(self, factor, t=None):
        """Factor over 1 shows less time. The moment t stays where it is on screen; without t, the chosen event or the middle."""
        if not self.s:
            return
        if t is None:
            on = self.sel and self.t0 <= self.sel.start < self.t0 + self.win
            t = (self.sel.start + self.sel.end) / 2 if on else self.t0 + self.win / 2
        w = max(MIN_WIN, min(self.s.rec.duration, 3600.0, self.win / factor))
        self.show_window(t - (t - self.t0) * w / self.win, w)

    def show_window(self, t0, w):
        self.win = w
        self._cache.clear()
        t0 = max(0.0, min(float(t0), max(0.0, self.s.rec.duration - w)))
        self.t0 = t0
        self.viewport().update()
        self.moved.emit(); self.zoomed.emit()

    def show_span(self, a, b, label=None):
        """Zooms to [a, b] and scrolls to the signal."""
        a, b = max(0.0, a), min(self.s.rec.duration, b)
        self.show_window(a, max(MIN_WIN, b - a))
        if label and label not in self.visible:
            self.visible = [c.label for c in self.s.rec.channels if c.label in self.visible or c.label == label]
            self._before = None
            self._bars(); self.focused.emit()
        if label:
            b, page = self.verticalScrollBar(), self.viewport().height() - RULER
            y = self.visible.index(label) * self.lane
            if not b.value() <= y <= b.value() + page - self.lane:
                b.setValue(y - page // 3)

    def focus(self, label=None):
        """Enlarges one signal to the whole view, or goes back to all of them."""
        if self._before:
            self.visible, self.lane, pos = self._before
            self._before = None
            self.refresh(); self.verticalScrollBar().setValue(pos)
        elif label:
            self._before = (self.visible, self.lane, self.verticalScrollBar().value())
            self.visible, self.channel = [label], label
            self.lane = max(9, self.viewport().height() - RULER)
            self.refresh()
        self.focused.emit()

    def select(self, e, show=False):
        self.sel = e
        if e:
            self.channel = e.channel or self.channel
            if show:
                if not (self.t0 <= e.start and e.end <= self.t0 + self.win):
                    t = e.start - self.win * .4
                    self.goto(t // 30 * 30 if self.win >= 30 and (e.start % 30) + e.duration < self.win else t)
                if e.channel in self.visible:
                    y = self.visible.index(e.channel) * self.lane
                    b, page = self.verticalScrollBar(), self.viewport().height() - RULER
                    if not b.value() <= y <= b.value() + page - self.lane:
                        b.setValue(y - page // 3)
        self.selected.emit(e)
        self.viewport().update()

    def scale_channel(self, f, all_=False):
        for l in (self.visible if all_ or not self.channel else [self.channel]):
            self.gain[l] = max(.02, min(50, self.gain.get(l, 1) * f))
        self.refresh()

    # --- geometry --------------------------------------------------------------
    def plot_w(self): return max(1, self.viewport().width() - GUTTER)
    def x_of(self, t): return GUTTER + (t - self.t0) / self.win * self.plot_w()
    def t_of(self, x): return max(0.0, min(self.s.rec.duration, self.t0 + (x - GUTTER) / self.plot_w() * self.win))

    def lane_at(self, y):
        i = (y - RULER + self.verticalScrollBar().value()) // self.lane
        return self.visible[int(i)] if y >= RULER and 0 <= i < len(self.visible) else None

    # --- data --------------------------------------------------------------------
    def rng(self, c):
        """(low, high) shown across one lane."""
        if c.label not in self.ranges:
            if c.role in RANGE and c.unit == "µV":
                r = (-RANGE[c.role] / 2, RANGE[c.role] / 2)
            elif c.role == "SpO2":
                r = (75.0, 101.0)
            else:
                D, parts = self.s.rec.duration, []
                for f in np.linspace(.05, .9, 8):
                    _, x = self.s.rec.read(c.label, f * D, f * D + 30)
                    parts.append(x if c.role in DC else display_filter(x, c.fs, c.role, False, 0))
                x = np.concatenate(parts)
                lo, hi = np.percentile(x, [.5, 99.5]) if len(x) else (0, 1)
                pad = max((hi - lo) * .1, 1e-6 if hi > lo else 1.0)
                r = (float(lo - pad), float(hi + pad))
            self.ranges[c.label] = r
        lo, hi = self.ranges[c.label]
        m, h = (lo + hi) / 2, (hi - lo) / 2 / self.gain.get(c.label, 1)
        return m - h, m + h

    def path(self, label):
        key = (label, self.raw, self.notch)
        if key in self._cache:
            return self._cache[key]
        c, w = self.s.rec.by_label[label], self.plot_w()
        pad = 3.0
        ts, x = self.s.rec.read(label, self.t0 - pad, self.t0 + self.win + pad)
        if c.role not in DC:
            x = display_filter(x, c.fs, c.role, self.raw, self.notch)
        lo, hi = self.rng(c)
        if self.raw and c.role not in DC and len(x):      # raw data can carry an offset
            m = float(np.median(x)); lo, hi = m - (hi - lo) / 2, m + (hi - lo) / 2
        a = max(0, int((self.t0 - ts) * c.fs) - 1)
        b = min(len(x), int((self.t0 + self.win - ts) * c.fs) + 2)
        x, ts = x[a:b], ts + a / c.fs
        xs = (ts + np.arange(len(x)) / c.fs - self.t0) / self.win * w
        if len(x) > 3 * w:                                # keep every peak: min and max per pixel
            idx = np.flatnonzero(np.diff(xs.astype(int), prepend=-9))
            mn, mx = np.minimum.reduceat(x, idx), np.maximum.reduceat(x, idx)
            xs, x = np.repeat(xs[idx], 2), np.column_stack([mn, mx]).ravel()
        y = (hi - x) / (hi - lo) * self.lane
        y = np.clip(y, -.35 * self.lane, 1.35 * self.lane)
        poly = QtGui.QPolygonF([QtCore.QPointF(float(p), float(q)) for p, q in zip(xs, y)])
        self._cache[key] = poly
        return poly

    # --- painting -----------------------------------------------------------------
    def paintEvent(self, _):
        p = QtGui.QPainter(self.viewport())
        W, H = self.viewport().width(), self.viewport().height()
        p.fillRect(0, 0, W, H, QtGui.QColor("#ffffff"))
        if not self.s:
            p.setPen(QtGui.QColor("#5f6b7a"))
            p.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter,
                       "Open an EDF recording, or try the demo from the File menu.")
            return
        f = p.font(); f.setPointSizeF(max(7, min(10, self.lane * .42))); small = QtGui.QFont(f)
        top = self.verticalScrollBar().value()
        t1 = self.t0 + self.win
        p.save()
        p.setClipRect(GUTTER, RULER, W - GUTTER, H - RULER)
        step = next(s for s in (.1, .2, .5, 1, 2, 5, 10, 30, 60, 300, 600) if self.win / s <= 32)
        ep = int(self.t0 // EPOCH)
        while ep * EPOCH < t1:                      # every second epoch is tinted, so neighbours stand apart
            if ep % 2:
                p.fillRect(QtCore.QRectF(self.x_of(ep * EPOCH), RULER, self.x_of((ep + 1) * EPOCH) - self.x_of(ep * EPOCH), H), QtGui.QColor("#f5f7fa"))
            ep += 1
        p.setPen(QtGui.QPen(QtGui.QColor("#e6eaef"), 1))
        for k in np.arange(np.ceil(self.t0 / step), t1 / step + 1e-6):
            p.drawLine(int(self.x_of(k * step)), RULER, int(self.x_of(k * step)), H)
        live = [e for e in self.s.events.values() if e.end > self.t0 and e.start < t1]
        if self.links:
            for e in live:
                if e.status != "rejected" and e is not self.sel and e.type != "NOTE":
                    c = QtGui.QColor(TYPES[e.type][2]); c.setAlpha(20)
                    p.fillRect(QtCore.QRectF(self.x_of(e.start), RULER, self.x_of(e.end) - self.x_of(e.start), H), c)
        if self.sel and self.sel.type in RESP:
            c = QtGui.QColor("#d1495b"); c.setAlpha(26)
            a, b = self.x_of(self.sel.end - RESP_BEFORE), self.x_of(self.sel.end + RESP_AFTER)
            p.fillRect(QtCore.QRectF(a, RULER, b - a, H), c)
        labels = {}
        for m in self.s.result().moves:
            for q in m.parts:
                labels[q.id] = m.label()
        numbers = self.s.event_numbers()
        first, last = top // self.lane, min(len(self.visible), (top + H) // self.lane + 1)
        p.setFont(small)
        for i in range(first, last):
            lab, y = self.visible[i], RULER + i * self.lane - top
            c = self.s.rec.by_label[lab]
            if lab == self.channel:
                p.fillRect(GUTTER, y, W, self.lane, QtGui.QColor(36, 71, 107, 12))
            if c.role.startswith("Leg") and c.unit == "µV" and self.lane >= 28:
                lo, hi = self.rng(c)
                p.setPen(QtGui.QPen(QtGui.QColor("#e3a5ad"), 1, Qt.PenStyle.DotLine))
                for v in (8, -8):
                    yy = int(y + (hi - v) / (hi - lo) * self.lane)
                    p.drawLine(GUTTER, yy, W, yy)
            p.save()
            p.translate(GUTTER, y)
            p.setPen(QtGui.QPen(QtGui.QColor(COL.get(c.role, "#4b5563")), 1))
            p.drawPolyline(self.path(lab))
            p.restore()
            for e in live:
                if e.channel == lab:
                    self.draw_event(p, e, y, labels.get(e.id), numbers.get(e.id))
        self.draw_loose(p, sorted((e for e in live if e.channel not in self.s.rec.by_label), key=lambda e: e.start), numbers)
        if self.waves:
            self.draw_waves(p, first, last, top, t1)
        self.draw_borders(p, H, t1)
        if self._drag and self._drag["kind"] == "zoom":
            a, b = sorted((self.x_of(self._drag["a"]), self.x_of(self._drag["b"])))
            p.fillRect(QtCore.QRectF(a, RULER, b - a, H), QtGui.QColor(36, 71, 107, 40))
            p.setPen(QtGui.QColor("#1d2733"))
            p.drawText(QtCore.QPointF(a + 4, RULER + 14), f"zoom to {abs(self._drag['b'] - self._drag['a']):.1f} s")
        if self._drag and self._drag["kind"] == "new" and abs(self._drag["b"] - self._drag["a"]) > 0:
            d = self._drag
            a, b = sorted((self.x_of(d["a"]), self.x_of(d["b"])))
            c = QtGui.QColor(TYPES[self.tool][2]); c.setAlpha(70)
            y = RULER + self.visible.index(d["channel"]) * self.lane - top
            p.fillRect(QtCore.QRectF(a, y, b - a, self.lane), c)
            c.setAlpha(24); p.fillRect(QtCore.QRectF(a, RULER, b - a, H), c)
            p.setPen(QtGui.QColor("#1d2733"))
            p.drawText(QtCore.QPointF(b + 4, y + self.lane / 2 + 4), f"{abs(d['b'] - d['a']):.2f} s")
        if self.sel and self.sel.id in self.s.events:
            c = QtGui.QColor(TYPES[self.sel.type][2])
            p.setPen(QtGui.QPen(c, 1.4, Qt.PenStyle.DashLine))
            for t in self.edges(self.sel):
                p.drawLine(QtCore.QPointF(self.x_of(t), RULER), QtCore.QPointF(self.x_of(t), H))
        p.restore()
        self.draw_frame(p, W, H, first, last, top, small, t1, step)

    def draw_loose(self, p, events, numbers):
        """Names of events that belong to no recorded signal (imported, or markers), along the top, up to three rows."""
        ends, fm = [0.0] * 3, p.fontMetrics()
        for e in events:
            t = (e.note or "Note") if e.type == "NOTE" else f"{e.type} {numbers.get(e.id, '')}"
            x = max(GUTTER + 2.0, self.x_of(e.start))
            w = fm.horizontalAdvance(t) + 6
            row = next((i for i, z in enumerate(ends) if x >= z), None)
            if row is None:
                continue
            ends[row] = x + w + 4
            box = QtCore.QRectF(x, RULER + 2 + row * 15, w, 14)
            p.fillRect(box, QtGui.QColor(255, 255, 255, 225))
            p.setPen(QtGui.QColor(TYPES[e.type][2]))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, t)

    def draw_borders(self, p, H, t1):
        """A strong line where one epoch ends and the next begins."""
        if self.win > 1800:
            return
        p.setPen(QtGui.QPen(QtGui.QColor("#5b6b7d"), 1.6 if self.win <= 600 else .8))
        for k in range(int(np.ceil(self.t0 / EPOCH)), int(t1 // EPOCH) + 1):
            x = self.x_of(k * EPOCH)
            p.drawLine(QtCore.QPointF(x, RULER), QtCore.QPointF(x, H))

    def draw_waves(self, p, first, last, top, t1):
        """Brackets over the waves the AASM stager found, on the signal it found them on."""
        st = self.s.algo_staging()
        if not st or not st.marks or self.win > 65 or self.lane < 12:
            return
        rows = {self.visible[i]: RULER + i * self.lane - top for i in range(first, last)}
        fm = p.fontMetrics()
        for kind, a, b in st.marks:
            y = rows.get(st.leads.get(kind))
            if y is None or b <= self.t0 or a >= t1:
                continue
            word, col = WAVE[kind]
            xa, xb, yy = self.x_of(a), self.x_of(b), y + self.lane - (4 if self.lane >= 24 else 1.5)
            c = QtGui.QColor(col)
            p.setPen(QtGui.QPen(c, 2.2))
            p.drawLine(QtCore.QPointF(xa, yy), QtCore.QPointF(xb, yy))
            if self.lane >= 24 and (fm.horizontalAdvance(word) <= xb - xa + 6 or kind != "slow"):
                p.drawText(QtCore.QPointF(xa, yy - 3), word)

    def edges(self, e):
        d = self._drag
        return (d["a"], d["b"]) if d and d["kind"] == "edge" and d["event"].id == e.id else (e.start, e.end)

    def draw_event(self, p, e, y, cls, number=None):
        a, b = (self.x_of(t) for t in self.edges(e))
        c = QtGui.QColor(TYPES[e.type][2])
        r = QtCore.QRectF(a, y + 1, max(2.0, b - a), self.lane - 2)
        fill = QtGui.QColor(c); fill.setAlpha(0 if e.status == "rejected" else 52)
        p.setBrush(fill)
        style = Qt.PenStyle.SolidLine if e.status in ("accepted", "manual") else Qt.PenStyle.DashLine
        if e.status == "rejected":
            c = QtGui.QColor("#9aa4b0"); style = Qt.PenStyle.DotLine
        p.setPen(QtGui.QPen(c, 2.4 if self.sel and e.id == self.sel.id else 1.2, style))
        p.drawRect(r)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.lane >= 20 and e.status != "rejected":
            t = f"{e.type} {number}" + (f" · {cls}" if cls else "") if number else cls or e.type
            w = p.fontMetrics().horizontalAdvance(t) + 6
            tag = QtCore.QRectF(b + 2, y + 2, w, p.fontMetrics().height())
            p.fillRect(tag, QtGui.QColor(255, 255, 255, 215))
            p.setPen(c.darker(125))
            p.drawText(tag, Qt.AlignmentFlag.AlignCenter, t)

    def draw_frame(self, p, W, H, first, last, top, small, t1, step):
        p.save()
        p.setClipRect(0, RULER, GUTTER, H)
        p.fillRect(0, RULER, GUTTER, H, QtGui.QColor("#f6f7f9"))
        fm = p.fontMetrics()
        for i in range(first, last):
            lab, y = self.visible[i], RULER + i * self.lane - top
            c = self.s.rec.by_label[lab]
            if lab == self.channel:
                p.fillRect(0, y, GUTTER, self.lane, QtGui.QColor("#dde6f0"))
            p.fillRect(0, y, 4, self.lane - 1, QtGui.QColor(COL.get(c.role, "#4b5563")))
            p.setPen(QtGui.QColor("#1d2733"))
            two = self.lane >= 34
            r = QtCore.QRect(9, y, GUTTER - 12, self.lane // 2 + 2 if two else self.lane)
            p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(lab, Qt.TextElideMode.ElideRight, GUTTER - 14))
            if two:
                lo, hi = self.rng(c)
                p.setPen(QtGui.QColor("#5f6b7a"))
                txt = f"{lo:.0f} to {hi:.0f} {c.unit}" if c.role in DC else f"{hi - lo:.3g} {c.unit}"
                p.drawText(QtCore.QRect(9, y + self.lane // 2 - 1, GUTTER - 12, self.lane // 2),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
        p.restore()
        f = p.font(); f.setPointSizeF(9); p.setFont(f)
        p.fillRect(0, 0, W, RULER, QtGui.QColor("#e9edf2"))
        self.draw_epochs(p, W, t1)
        p.setPen(QtGui.QColor("#1d2733"))
        big = next(s for s in (.1, .2, .5, 1, 2, 5, 10, 30, 60, 300, 600, 1800) if s >= step and self.win / s <= 8)
        for n in range(int(np.ceil(self.t0 / big - 1e-6)), int(t1 / big) + 1):
            k = n * big
            x = int(self.x_of(k))
            p.drawLine(x, RULER - 5, x, RULER)
            if x < W - 58:
                p.drawText(x + 3, RULER - 8, self.s.rec.clock(k + 1e-6) + (f".{int(round(k * 10)) % 10}" if big < 1 else ""))
        p.setPen(QtGui.QColor("#5f6b7a"))
        p.drawText(QtCore.QRectF(8, RULER - 21, GUTTER - 10, 16), Qt.AlignmentFlag.AlignVCenter,
                   f"{self.win:.1f} s on screen" if self.win < 60 and self.win % 1 else f"{self.win:.0f} s on screen" if self.win < 120 else f"{self.win / 60:.0f} min on screen")

    def draw_epochs(self, p, W, t1):
        """Epoch strip in the ruler: a box per epoch with its number and stage colour, the algorithm's stage when it
        differs, labels, and a mark for a note."""
        st = self.s.algo_staging()
        first = int(self.t0 // EPOCH)
        ep = first
        while ep * EPOCH < t1 and ep < len(self.s.stages):
            a = max(GUTTER, self.x_of(ep * EPOCH))
            b = min(W, self.x_of((ep + 1) * EPOCH))
            doc = self.s.stages[ep]
            alg = st.stages[ep] if st and ep < len(st.stages) else None
            odd = alg and doc != "?" and alg != doc
            box = QtCore.QRectF(a + 1, 2, max(1.0, b - a - 2), 24)
            p.fillRect(box, QtGui.QColor(STAGE_BACK.get(doc, "#dfe4ea")))
            if odd:
                p.fillRect(QtCore.QRectF(a + 1, 2, b - a - 2, 3), QtGui.QColor("#d97706"))
            text = f"{ep + 1}   {STAGE_WORD.get(doc, doc)}" + ("" if alg is None or alg == doc else f" · rules {STAGE_WORD.get(alg, alg)}")
            tags = " ".join(tag(l) for l in self.s.epoch_labels.get(ep, []))
            if tags:
                text += f"  [{tags}]"
            if self.s.epoch_notes.get(ep):
                text += "  ✎"
            old = p.font(); bold = QtGui.QFont(old); bold.setBold(True); bold.setPointSizeF(11)
            p.setFont(bold); fm = p.fontMetrics()
            p.setPen(QtGui.QColor("#1d2733"))
            if ep == first:
                p.drawText(QtCore.QRectF(8, 4, GUTTER - 10, 20), Qt.AlignmentFlag.AlignVCenter, f"Epoch {ep + 1}")
            if b - a > 22 and (b - a > 60 or fm.horizontalAdvance(str(ep + 1)) < b - a - 4):
                t = text if b - a > 60 else str(ep + 1)
                p.drawText(QtCore.QRectF(a + 6 if b - a > 60 else a, 5, b - a - 8 if b - a > 60 else b - a, 20),
                           (Qt.AlignmentFlag.AlignLeft if b - a > 60 else Qt.AlignmentFlag.AlignHCenter) | Qt.AlignmentFlag.AlignVCenter,
                           fm.elidedText(t, Qt.TextElideMode.ElideRight, int(b - a - 8)) if b - a > 60 else t)
            p.setFont(old)
            ep += 1

    # --- mouse ---------------------------------------------------------------------
    def hit(self, x, y):
        lab, best = self.lane_at(y), None
        for e in self.s.events.values():
            if e.channel != lab:
                continue
            a, b = self.x_of(e.start), self.x_of(e.end)
            if a - 5 <= x <= b + 5:
                edge = "a" if abs(x - a) <= 5 else "b" if abs(x - b) <= 5 else None
                score = (e.id == getattr(self.sel, "id", None), -(b - a))
                if best is None or score > best[0]:
                    best = (score, e, edge)
        return (best[1], best[2]) if best else (None, None)

    def mousePressEvent(self, ev):
        if not self.s:
            return
        x, y = ev.position().x(), ev.position().y()
        lab = self.lane_at(y)
        if not lab:
            return
        self.channel = lab
        self.picked.emit(lab)
        if x < GUTTER:
            self.viewport().update()
            return
        if self.zoom_tool and ev.button() == Qt.MouseButton.LeftButton:
            t = self.t_of(x)
            self._drag = dict(kind="zoom", channel=lab, a=t, b=t)
            return
        e, edge = self.hit(x, y)
        if ev.button() == Qt.MouseButton.RightButton:
            if e:
                self.select(e)
                self.menu.emit(e, ev.globalPosition().toPoint())
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        if e and edge:
            self.select(e)
            self._drag = dict(kind="edge", event=e, edge=edge, a=e.start, b=e.end)
        elif e:
            self.select(e)
        else:
            t = self.t_of(x)
            self._drag = dict(kind="new", channel=lab, a=t, b=t)
            if self.sel:
                self.select(None)

    def mouseMoveEvent(self, ev):
        if not self.s:
            return
        x, y = ev.position().x(), ev.position().y()
        d = self._drag
        if d:
            t = self.t_of(max(x, GUTTER))
            if d["kind"] in ("new", "zoom"):
                d["b"] = t
            elif d["edge"] == "a":
                d["a"] = min(t, d["b"] - .05)
            else:
                d["b"] = max(t, d["a"] + .05)
            self.viewport().update()
        else:
            edge = x >= GUTTER and self.hit(x, y)[1]
            self.viewport().setCursor(Qt.CursorShape.SizeHorCursor if edge else
                                      Qt.CursorShape.CrossCursor if x >= GUTTER else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, ev):
        d, self._drag = self._drag, None
        if not d:
            return
        if d["kind"] == "zoom":
            a, b = sorted((d["a"], d["b"]))
            if (b - a) / self.win * self.plot_w() >= 4:
                self.show_span(a, b)
        elif d["kind"] == "edge":
            e = d["event"]
            if (d["a"], d["b"]) != (e.start, e.end):
                n = e.edit(start=d["a"], end=d["b"])
                if self.s.clash(n):
                    self.message.emit("That would overlap another event of the same kind, so the edge was not moved.")
                else:
                    self.s.edit(e, "Move edge", start=d["a"], end=d["b"])
        elif abs(d["b"] - d["a"]) / self.win * self.plot_w() >= 4:
            self.create(d["channel"], *sorted((d["a"], d["b"])))
        self.viewport().update()

    def create(self, channel, a, b):
        side = ""
        if self.tool == "LM":
            side = {"Leg L": "L", "Leg R": "R", "Leg L+R": "B"}.get(self.s.rec.by_label[channel].role)
            if not side:
                self.message.emit("Draw leg movements on a leg channel. You can set a signal's role in the Signals panel.")
                return
            if b - a < .5 - 1e-6:
                self.message.emit(f"That mark is {b - a:.2f} s. A leg movement must last at least 0.5 s.")
                return
        e = Event(self.tool, a, b, channel, side)
        if self.s.clash(e):
            self.message.emit("There is already an event of this kind here. Move its edges, or delete it first.")
            return
        self.s.add(e)
        self.select(e)

    def mouseDoubleClickEvent(self, ev):
        """On a signal: enlarge it, and back. On an event: zoom to it."""
        lab = self.lane_at(ev.position().y()) if self.s else None
        self._drag = None
        if not lab:
            return
        e = self.hit(ev.position().x(), ev.position().y())[0] if ev.position().x() >= GUTTER else None
        if e:
            self.show_span(e.start - max(2, e.duration), e.end + max(2, e.duration), lab)
        else:
            self.focus(lab)

    def viewportEvent(self, ev):
        """Pinch on the trackpad zooms in time around the pointer."""
        if ev.type() == QtCore.QEvent.Type.NativeGesture and self.s and ev.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            self.zoom(max(.5, min(2.0, 1 + ev.value() * 1.5)), self.t_of(max(GUTTER, ev.position().x())))
            return True
        return super().viewportEvent(ev)

    def wheelEvent(self, ev):
        d = ev.angleDelta()
        if not self.s:
            return
        lab, turn = self.lane_at(ev.position().y()), d.y() or d.x()
        if ev.modifiers() & Qt.KeyboardModifier.AltModifier:          # Option: height of the signal under the pointer
            if lab and turn:
                self.channel = lab
                self.scale_channel(1.0015 ** turn)
            return
        if abs(d.x()) > abs(d.y()) or ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.goto(self.t0 - (d.x() or d.y()) / 1200 * self.win)
        elif ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.002 ** max(-240, min(240, d.y())), self.t_of(max(GUTTER, ev.position().x())))
        else:
            super().wheelEvent(ev)

    def scrollContentsBy(self, dx, dy):
        self.viewport().update()

    def resizeEvent(self, ev):
        self.refresh()


class Overview(QtWidgets.QWidget):
    """Hypnogram and event marks for the whole night. Click to go there."""
    jump = Signal(float)
    ROWS = [("Leg", {"leg"}), ("Arousal", {"arousal"}), ("Breathing", {"resp"}), ("SpO2", {"spo2"})]

    def __init__(self, canvas):
        super().__init__()
        self.c = canvas
        self.setFixedHeight(134)
        canvas.moved.connect(self.update)

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        W, H = self.width(), self.height()
        p.fillRect(0, 0, W, H, QtGui.QColor("#f6f7f9"))
        s = self.c.s
        if not s:
            return
        f = p.font(); f.setPointSizeF(8.5); p.setFont(f)
        w, D = W - GUTTER - 8, s.rec.duration
        X = lambda t: GUTTER + t / D * w
        lv = {"W": 6, "R": 17, "N1": 28, "N2": 39, "N3": 50}
        p.setPen(QtGui.QColor("#5f6b7a"))
        for k, y in lv.items():
            p.drawText(QtCore.QRect(0, y - 6, GUTTER - 6, 12), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, k)
        prev = None
        for i, st in enumerate(s.stages):
            if st not in lv:
                prev = None
                continue
            a, b, y = X(i * 30), X(min(D, (i + 1) * 30)), lv[st]
            p.setPen(QtGui.QPen(QtGui.QColor("#a3283a" if st == "R" else "#24476b"), 2))
            p.drawLine(QtCore.QPointF(a, y), QtCore.QPointF(b, y))
            if prev is not None and prev != y:
                p.setPen(QtGui.QPen(QtGui.QColor("#24476b"), 1))
                p.drawLine(QtCore.QPointF(a, prev), QtCore.QPointF(a, y))
            prev = y
        st = s.algo_staging()
        if st:      # the algorithm's hypnogram, thin and offset, and where it disagrees
            p.setPen(QtGui.QPen(QtGui.QColor(224, 160, 48, 200), 1))
            for i, a in enumerate(st.stages):
                if a in lv:
                    p.drawLine(QtCore.QPointF(X(i * 30), lv[a] + 3), QtCore.QPointF(X(min(D, (i + 1) * 30)), lv[a] + 3))
                if a in lv and s.stages[i] in lv and a != s.stages[i]:
                    p.fillRect(QtCore.QRectF(X(i * 30), 0, max(1.2, X(30) - GUTTER), 3), QtGui.QColor("#e0a030"))
        for r, (name, grp) in enumerate(self.ROWS):
            y = 62 + r * 13
            p.setPen(QtGui.QColor("#5f6b7a"))
            p.drawText(QtCore.QRect(0, y - 1, GUTTER - 6, 12), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, name)
            for e in s.events.values():
                if TYPES[e.type][1] in grp and e.status != "rejected":
                    p.fillRect(QtCore.QRectF(X(e.start), y, max(1.2, X(e.end) - X(e.start)), 10), QtGui.QColor(TYPES[e.type][2]))
        p.setPen(QtGui.QColor("#5f6b7a"))                           # epoch numbers along the night
        p.drawText(QtCore.QRect(0, H - 16, GUTTER - 6, 13), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "Epoch")
        gap = next(g for g in (5, 10, 20, 50, 100, 200, 500, 1000, 5000) if g * EPOCH / D * w >= 44)
        for k in range(gap, len(s.stages) + 1, gap):
            x = X((k - 1) * EPOCH)
            p.drawLine(QtCore.QPointF(x, H - 18), QtCore.QPointF(x, H - 15))
            p.drawText(QtCore.QRectF(x - 20, H - 15, 40, 12), Qt.AlignmentFlag.AlignCenter, str(k))
        p.setPen(QtGui.QPen(QtGui.QColor("#1d2733"), 1.2))
        p.setBrush(QtGui.QColor(29, 39, 51, 28))
        p.drawRect(QtCore.QRectF(X(self.c.t0), 1, max(3, X(self.c.win) - GUTTER), H - 3))

    def mousePressEvent(self, ev):
        if self.c.s and ev.position().x() >= GUTTER:
            t = (ev.position().x() - GUTTER) / (self.width() - GUTTER - 8) * self.c.s.rec.duration
            t -= self.c.win / 2
            self.jump.emit(t // 30 * 30 if self.c.win >= 30 else t)

    mouseMoveEvent = mousePressEvent
