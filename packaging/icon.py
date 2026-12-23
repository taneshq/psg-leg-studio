"""Draws the app icon (packaging/icon.png)."""
import os, sys, math
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from psgleg.qt import QtCore, QtGui, QtWidgets, Qt
app = QtWidgets.QApplication([])
im = QtGui.QImage(1024, 1024, QtGui.QImage.Format.Format_ARGB32); im.fill(0)
p = QtGui.QPainter(im); p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
p.setPen(Qt.PenStyle.NoPen); p.setBrush(QtGui.QColor("#16324a")); p.drawRoundedRect(100, 100, 824, 824, 185, 185)
for y, col, amp, w in ((330, "#8fc1de", 34, 24), (700, "#8fc1de", 34, 24), (515, "#ff7b86", 0, 30)):
    pts = []
    for x in range(180, 845, 5):
        v = amp * math.sin(x / 38) if amp else 130 * math.exp(-((x - 512) / 105) ** 2) * math.sin(x / 9.5)
        pts.append(QtCore.QPointF(x, y + v))
    p.setPen(QtGui.QPen(QtGui.QColor(col), w * .8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPolyline(QtGui.QPolygonF(pts))
p.end(); im.save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png"))
