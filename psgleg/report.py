from __future__ import annotations
from html import escape
import numpy as np
from .qt import QtCore, QtGui, Qt
from . import compare
from .casefile import CONCLUSIONS
from .legcause import CAUSES

ROWS = [("Recommended", [
    ("PLMSI-rr", "PLMS index, respiratory-related movements excluded", "/h"),
    ("PLMSI+rr", "PLMS index, respiratory-related movements included", "/h"),
    ("PLMSAI-rr", "PLMS with arousal index, excluded", "/h"),
    ("PLMSAI+rr", "PLMS with arousal index, included", "/h"),
    ("PLMSRI", "Respiratory-related PLMS index", "/h"),
    ("CLMSI", "Candidate leg movement index in sleep", "/h")]),
    ("Optional", [
        ("PLMWI-rr", "PLM index in wake, excluded", "/h"), ("PLMWI+rr", "PLM index in wake, included", "/h"),
        ("LMSI", "Leg movement index in sleep", "/h"), ("PI", "Periodicity index", "")]),
    ("Counts", [
        ("TST_h", "Total sleep time", "h"), ("Wake_h", "Scored wake time", "h"), ("LMS", "Leg movements in sleep", ""),
        ("bilateral", "Bilateral leg movements, all", ""), ("CLMS", "Candidate leg movements in sleep", ""),
        ("rrCLMS", "of which respiratory-related", ""), ("PLMS-rr", "PLMS, excluded", ""), ("PLMS+rr", "PLMS, included", ""),
        ("respiratory events", "Respiratory events", ""), ("arousals", "Arousals", ""),
        ("AHI", "Apneas and hypopneas in sleep", "/h")])]


def fmt(v, unit):
    if v is None:
        return "not available"
    return (f"{v}" if isinstance(v, int) else f"{v:.2f}" if unit in ("h", "") else f"{v:.1f}") + (f" {unit}" if unit else "")


def histogram(values, w=520, h=170):
    img = QtGui.QImage(w * 2, h * 2, QtGui.QImage.Format.Format_RGB32)
    img.setDevicePixelRatio(2)
    img.fill(QtGui.QColor("white"))
    p = QtGui.QPainter(img)
    f = p.font(); f.setPointSizeF(8.5); p.setFont(f)
    n, _ = np.histogram(values, bins=np.arange(0, 92, 2))
    L, B, top = 34, h - 32, 12
    peak = max(1, int(n.max()))
    p.fillRect(QtCore.QRectF(L + (w - L - 10) * 10 / 90, top, (w - L - 10) * 80 / 90, B - top), QtGui.QColor("#f3f6fa"))
    for i, v in enumerate(n):
        x = L + (w - L - 10) * i * 2 / 90
        p.fillRect(QtCore.QRectF(x + .5, B - (B - top) * v / peak, (w - L - 10) * 2 / 90 - 1, (B - top) * v / peak), QtGui.QColor("#a3283a"))
    p.setPen(QtGui.QColor("#1d2733"))
    p.drawLine(L, B, w - 10, B)
    for t in range(0, 91, 10):
        p.drawText(QtCore.QRectF(L + (w - L - 10) * t / 90 - 15, B + 2, 30, 13), Qt.AlignmentFlag.AlignCenter, str(t))
    p.drawText(QtCore.QRectF(L, B + 16, w - L - 10, 14), Qt.AlignmentFlag.AlignCenter, "Interval between movements (s)")
    p.drawText(QtCore.QRectF(0, top - 6, L - 4, 13), Qt.AlignmentFlag.AlignRight, str(peak))
    p.drawText(QtCore.QRectF(0, B - 7, L - 4, 13), Qt.AlignmentFlag.AlignRight, "0")
    p.end()
    return img


def minutes(v):
    return "not available" if v is None else f"{v:.1f} min"


def pct(v):
    return "not available" if v is None else f"{v * 100:.0f}%"


def sleep_section(s):
    """Sleep architecture from the doctor's stages, and agreement with the algorithm stager."""
    a = compare.architecture(s.stages)
    h = ["<h3>Sleep architecture (doctor's stages)</h3><table width='100%' cellpadding='3'>"]
    rows = [("Total sleep time", minutes(a["TST_min"])), ("Time from first to last scored epoch", minutes(a["TIB_min"])),
            ("Sleep efficiency", pct(a["SE"])), ("Sleep latency", minutes(a["latency_min"])),
            ("REM latency (from sleep onset)", minutes(a["REM_latency_min"]))]
    rows += [(f"{k} (share of sleep)", f"{minutes(a[k + '_min'])}, {pct(a[k + '_pct'])}") for k in ("N1", "N2", "N3", "R")]
    rows.append(("Wake", minutes(a["W_min"])))
    h += [f"<tr><td>{n}</td><td align='right'><b>{v}</b></td></tr>" for n, v in rows]
    h.append("</table>")
    st = s.algo_staging()
    if st:
        g = compare.stage_agreement(s.stages, st.stages)
        k = "not available" if g.kappa is None else f"{g.kappa:.2f}"
        h.append(f"<h3>Doctor vs {escape(st.name)}</h3><p>{g.epochs} epochs staged by both: agreement "
                 f"<b>{pct(g.accuracy)}</b>, Cohen's kappa <b>{k}</b>, {len(g.disagreements)} epochs differ. "
                 "The algorithm is a transparent baseline and is not validated.</p>")
    return "".join(h)


def cause_section(s):
    """The doctor's conclusion and judgements. Nothing if there are none."""
    c, h = s.case, []
    if c.get("conclusion"):
        sure = f" (confidence: {c['confidence']})" if c.get("confidence") else ""
        h.append(f"<p>Doctor's conclusion: <b>{escape(CONCLUSIONS.get(c['conclusion'], c['conclusion']))}</b>{escape(sure)}</p>")
        if c.get("text"):
            h.append(f"<p>{escape(c['text'])}</p>")
    n = {}
    for m in s.result().moves:
        k = next((p.cause for p in m.parts if p.cause), "")
        if k:
            n[k] = n.get(k, 0) + 1
    if n:
        h.append(f"<p>Movements judged one by one by the doctor: {sum(n.values())} of {len(s.result().moves)}. "
                 + ", ".join(f"{escape(CAUSES[k])}: {v}" for k, v in n.items() if k in CAUSES) + ".</p>")
    return "<h3>Cause of the leg movements</h3>" + "".join(h) if h else ""


def document(s):
    r, doc = s.result(), QtGui.QTextDocument()
    waiting = any(e.status == "auto" for e in s.events.values())
    h = [f"<h2>Sleep study review{' (draft)' if waiting else ''}</h2><p>{escape(s.rec.path.name)}<br>Reviewer: "
         f"{escape(s.reviewer or 'not set')}</p>"]
    if s.report_summary:
        h.append("<h3>Summary</h3>" + "".join(f"<p>{escape(x)}</p>" for x in s.report_summary.split("\n\n")))
    h.append(sleep_section(s))
    h.append("<h2>Leg movements</h2>")
    if r.warnings:
        h.append("<p><b>Check before use</b></p><ul>" + "".join(f"<li>{escape(w)}</li>" for w in r.warnings) + "</ul>")
    h.append(cause_section(s))
    for title, rows in ROWS:
        h.append(f"<h3>{title}</h3><table width='100%' cellpadding='3'>")
        for k, name, unit in rows:
            code = f" ({k})" if title != "Counts" and k != name else ""
            h.append(f"<tr><td>{escape(name + code)}</td><td align='right'><b>{fmt(r.summary[k], unit)}</b></td></tr>")
        h.append("</table>")
    h.append("<h3>Intervals between candidate leg movements in sleep</h3>")
    if r.imi_hist:
        doc.addResource(QtGui.QTextDocument.ResourceType.ImageResource.value, QtCore.QUrl("imi"), histogram(r.imi_hist))
        h.append("<img src='imi' width='340'>")
    else:
        h.append("<p>No intervals of 90 s or less yet.</p>")
    h.append("<p style='color:#5f6b7a'>Classified with the 2026 IRLSSG/EURLSSG/WSS leg movement standards (Fulda et al., "
             "doi 10.1016/j.sleep.2026.109429, page proofs). Research use. Not a medical device and not a diagnosis.</p>")
    doc.setHtml("".join(h))
    return doc


def save_pdf(s, path):
    w = QtGui.QPdfWriter(str(path))
    w.setPageSize(QtGui.QPageSize(QtGui.QPageSize.PageSizeId.A4))
    w.setPageMargins(QtCore.QMarginsF(16, 16, 16, 16), QtGui.QPageLayout.Unit.Millimeter)
    w.setTitle("Sleep study review")
    d = document(s)
    getattr(d, "print")(w) if hasattr(d, "print") else d.print_(w)
