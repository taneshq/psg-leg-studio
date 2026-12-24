"""Stacked plots that share one horizontal axis, with a crosshair that reads out every lane."""
from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np
from .qt import QtCore, QtGui, QtWidgets, Qt

INK, SOFT, GRID = "#1d2733", "#5f6b7a", "#e3e8ee"
LEFT, TITLE, AXIS = 46, 16, 30


@dataclass
class Lane:
    title: str
    x: np.ndarray
    y: np.ndarray                       # or the image (rows from low to high) when rows is set
    color: str = "#1c6e8c"
    unit: str = ""
    lo: float | None = None
    hi: float | None = None
    marks: list = field(default_factory=list)       # (value, text): horizontal reference lines
    also: tuple | None = None                        # (y, name): a second, grey line in the same unit
    rows: np.ndarray | None = None                   # row values of an image
    height: float = 1.0


def ramp(v):
    """One hue, light to dark."""
    a, b = np.array([246, 249, 252.]), np.array([18, 52, 92.])
    return (a + (b - a) * np.clip(v, 0, 1)[..., None]).astype(np.uint8)


class PlotStack(QtWidgets.QWidget):
    clicked = QtCore.pyqtSignal(float) if hasattr(QtCore, "pyqtSignal") else QtCore.Signal(float)

    def __init__(self, height=260):
        super().__init__()
        self.lanes, self.bands, self.lines, self.note = [], [], [], ""
        self.x0, self.x1, self.label, self.fmt = 0.0, 1.0, "", lambda v: f"{v:g}"
        self.mouse = None
        self.setMinimumHeight(height)
        self.setMouseTracking(True)

    def show_lanes(self, lanes, x0, x1, label, fmt=None, bands=(), lines=(), note=""):
        """bands: (from, to, colour, text). lines: (x, text)."""
        self.lanes, self.x0, self.x1, self.label = lanes, x0, max(x1, x0 + 1e-9), label
        self.fmt = fmt or (lambda v: f"{v:g}")
        self.bands, self.lines, self.note = list(bands), list(lines), note
        self.update()

    def clear(self, note=""):
        self.show_lanes([], 0, 1, "", note=note)

    def px(self, x):
        return LEFT + (x - self.x0) / (self.x1 - self.x0) * (self.width() - LEFT - 8)

    def limits(self, l):
        if l.lo is not None and l.hi is not None:
            return l.lo, l.hi
        vals = [np.asarray(l.y)] + ([np.asarray(l.also[0])] if l.also else [])
        v = np.concatenate([a[np.isfinite(a)] for a in vals])
        lo, hi = (float(v.min()), float(v.max())) if len(v) else (0.0, 1.0)
        for m, _ in l.marks:
            lo, hi = min(lo, m), max(hi, m)
        pad = (hi - lo) * .06 or max(abs(hi) * .1, 1e-6)
        return l.lo if l.lo is not None else lo - pad, l.hi if l.hi is not None else hi + pad

    def line(self, p, x, y, lo, hi, top, h, color, width):
        ok = np.isfinite(y) & (x >= self.x0) & (x <= self.x1)
        x, y = x[ok], y[ok]
        if len(x) < 2:
            return
        xs = self.px(x)
        if len(x) > 3 * self.width():                    # keep every peak: min and max per pixel
            i = np.flatnonzero(np.diff(xs.astype(int), prepend=-9))
            xs, y = np.repeat(xs[i], 2), np.column_stack([np.minimum.reduceat(y, i), np.maximum.reduceat(y, i)]).ravel()
        ys = np.clip(top + (hi - y) / (hi - lo) * h, top, top + h)
        p.setPen(QtGui.QPen(QtGui.QColor(color), width))
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(float(a), float(b)) for a, b in zip(xs, ys)]))

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        W, H = self.width(), self.height()
        p.fillRect(self.rect(), QtGui.QColor("white"))
        f = p.font(); f.setPointSizeF(10); p.setFont(f)
        A = Qt.AlignmentFlag
        if not self.lanes:
            p.setPen(QtGui.QColor(SOFT))
            p.drawText(self.rect().adjusted(12, 12, -12, -12), A.AlignCenter | Qt.TextFlag.TextWordWrap, self.note)
            return
        total = sum(l.height for l in self.lanes)
        room = H - AXIS - TITLE * len(self.lanes)
        bottom = H - AXIS
        for a, b, col, _t in self.bands:
            c = QtGui.QColor(col); c.setAlpha(34)
            a, b = max(a, self.x0), min(b, self.x1)
            if b > a:
                p.fillRect(QtCore.QRectF(self.px(a), 0, self.px(b) - self.px(a), bottom), c)
        top = 0.0
        for l in self.lanes:
            h = room * l.height / total
            y0 = top + TITLE
            if l.rows is not None:
                lo, hi = float(l.rows[0]), float(l.rows[-1])
                good = np.asarray(l.y)
                a, b = np.percentile(good, [5, 99.5])
                rgb = np.ascontiguousarray(ramp((good[::-1] - a) / max(b - a, 1e-9)))
                img = QtGui.QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.shape[1] * 3, QtGui.QImage.Format.Format_RGB888)
                p.drawImage(QtCore.QRectF(self.px(l.x[0]), y0, self.px(l.x[-1]) - self.px(l.x[0]), h - 3), img)
            else:
                lo, hi = self.limits(l)
            h -= 3
            p.setPen(QtGui.QColor(GRID)); p.drawLine(QtCore.QPointF(LEFT, y0 + h), QtCore.QPointF(W - 8, y0 + h))
            for v, t in l.marks:
                y = y0 + (hi - v) / (hi - lo) * h
                p.setPen(QtGui.QPen(QtGui.QColor(SOFT), 1, Qt.PenStyle.DashLine))
                p.drawLine(QtCore.QPointF(LEFT, y), QtCore.QPointF(W - 8, y))
                p.drawText(QtCore.QRectF(LEFT, y - 14, W - LEFT - 12, 13), A.AlignRight, t)
            if l.rows is None:
                if l.also:
                    self.line(p, l.x, l.also[0], lo, hi, y0, h, "#9aa5b1", 1)
                self.line(p, l.x, np.asarray(l.y), lo, hi, y0, h, l.color, 1.3)
            p.setPen(QtGui.QColor(SOFT))
            if h > 26:
                p.drawText(QtCore.QRectF(0, y0 - 2, LEFT - 4, 13), A.AlignRight, f"{hi:.3g}")
                p.drawText(QtCore.QRectF(0, y0 + h - 12, LEFT - 4, 13), A.AlignRight, f"{lo:.3g}")
            text = l.title + (f" ({l.unit})" if l.unit else "") + (f"; grey: {l.also[1]}" if l.also else "")
            if self.mouse is not None and l.rows is None and len(l.x):
                v = np.asarray(l.y)[int(np.argmin(np.abs(l.x - self.mouse)))]
                text += f"  =  {v:.3g}" if np.isfinite(v) else "  =  no value"
            p.setPen(QtGui.QColor(INK)); p.drawText(QtCore.QRectF(LEFT, top, W - LEFT, TITLE), A.AlignLeft, text)
            top += h + 3 + TITLE
        for x, t in self.lines:
            if self.x0 <= x <= self.x1:
                p.setPen(QtGui.QPen(QtGui.QColor(INK), 1, Qt.PenStyle.DashLine))
                p.drawLine(QtCore.QPointF(self.px(x), TITLE), QtCore.QPointF(self.px(x), bottom))
                if t:
                    right = self.px(x) > W * .65
                    p.drawText(QtCore.QRectF(self.px(x) - (204 if right else -4), bottom - 15, 200, 13),
                               A.AlignRight if right else A.AlignLeft, t)
        p.setPen(QtGui.QColor(SOFT))
        for k in range(5):
            v = self.x0 + (self.x1 - self.x0) * k / 4
            r = QtCore.QRectF(self.px(v) - 40, bottom + 1, 80, 13)
            p.drawText(r if 0 < k < 4 else QtCore.QRectF(LEFT, bottom + 1, 80, 13) if k == 0 else
                       QtCore.QRectF(W - 88, bottom + 1, 80, 13),
                       A.AlignCenter if 0 < k < 4 else A.AlignLeft if k == 0 else A.AlignRight, self.fmt(v))
        at = f"   cursor: {self.fmt(self.mouse)}" if self.mouse is not None else ""
        p.drawText(QtCore.QRectF(LEFT, bottom + 15, W - LEFT - 8, 13), A.AlignCenter, self.label + at)
        if self.mouse is not None:
            p.setPen(QtGui.QColor(SOFT))
            p.drawLine(QtCore.QPointF(self.px(self.mouse), 0), QtCore.QPointF(self.px(self.mouse), bottom))

    def mouseMoveEvent(self, ev):
        x = self.x0 + (ev.position().x() - LEFT) / max(1, self.width() - LEFT - 8) * (self.x1 - self.x0)
        self.mouse = x if self.lanes and self.x0 <= x <= self.x1 else None
        self.update()

    def leaveEvent(self, _):
        self.mouse = None
        self.update()

    def mousePressEvent(self, ev):
        self.mouseMoveEvent(ev)
        if self.mouse is not None:
            self.clicked.emit(self.mouse)
