"""How the other signals behave around an event."""
from __future__ import annotations
import numpy as np
from .canvas import DC, display_filter

BEFORE, AFTER = 10.0, 20.0


def rms(x):
    return float(np.sqrt(np.mean(np.square(x - np.mean(x))))) if len(x) > 1 else float("nan")


def event_table(rec, e, labels):
    """Rows of (label, before, during, after, change, unit, strength). Before is the 10 to 2 s
    ahead of the event, after the 10 s that follow it. Levels for SpO2, pulse and position;
    signal size (RMS) for the rest."""
    rows = []
    for lab in labels:
        c = rec.by_label[lab]
        t0, x = rec.read(lab, e.start - 14, e.end + 34)
        if c.role not in DC:
            x = display_filter(x, c.fs, c.role, False, 0)
        cut = lambda a, b: x[max(0, int(round((a - t0) * c.fs))):max(0, int(round((b - t0) * c.fs)))]
        pre, mid, post = cut(e.start - 10, e.start - 2), cut(e.start, e.end), cut(e.end, e.end + 10)
        if not len(pre):
            rows.append((lab, None, None, None, "no baseline", c.unit, 0.0))
            continue
        if c.role in DC:
            m = lambda v: float(np.mean(v)) if len(v) else None
            b = m(pre)
            if c.role == "SpO2":        # oxygen falls late, so look 30 s past the end
                late = cut(e.start, e.end + 30)
                d = float(late.min()) - b if len(late) else 0.0
                txt, k = f"lowest {b + d:.0f} ({d:+.0f})", d / 4
            else:
                late = cut(e.start, e.end + 10)
                d = float(late[np.argmax(np.abs(late - b))]) - b if len(late) else 0.0
                txt, k = f"{d:+.1f} at most", d / 10
            rows.append((lab, b, m(mid), m(post), txt, c.unit, k))
        else:
            b, d, a = rms(pre), rms(mid), rms(post)
            if not (b > 0) or np.isnan(d):
                rows.append((lab, b, d, a, "too few samples", c.unit, 0.0))
                continue
            r = d / b
            txt = f"{r:.1f}x larger" if r >= 1.15 else f"{(1 - r) * 100:.0f}% smaller" if r <= .87 else "about the same"
            rows.append((lab, b, d, a, txt, c.unit, float(np.log2(max(r, 1e-3)))))
    return rows


def response_map(rec, onsets, labels, progress=lambda f: None, limit=200):
    """Average behaviour of every signal around many events, in 0.5 s steps.
    Returns (matrix channels x time, times, number used). Values: log2 of the size against
    the 10 to 2 s before; SpO2 in units of 4 %, pulse in units of 10 bpm."""
    on = [t for t in onsets if t >= BEFORE + 3 and t + AFTER + 3 <= rec.duration]
    if len(on) > limit:
        on = [on[i] for i in np.linspace(0, len(on) - 1, limit).astype(int)]
    step = .5
    n = int((BEFORE + AFTER) / step)
    times = -BEFORE + step * (np.arange(n) + .5)
    base = times < -2
    out = np.full((len(labels), n), np.nan)
    for i, lab in enumerate(labels):
        c, acc = rec.by_label[lab], []
        for t in on:
            t0, x = rec.read(lab, t - BEFORE - 3, t + AFTER + 3)
            if c.role in DC:
                y = np.interp(t + times, t0 + np.arange(len(x)) / c.fs, x)
                acc.append((y - y[base].mean()) / (4 if c.role == "SpO2" else 10))
            else:
                x = display_filter(x, c.fs, c.role, False, 0)
                w = 4.0 if c.role in ("Airflow", "Nasal pressure", "Thorax", "Abdomen") else step
                cs = np.concatenate(([0], np.cumsum(np.square(x - x.mean(), dtype=np.float64))))
                a = np.clip(((t + times - w / 2 - t0) * c.fs).astype(int), 0, len(x) - 1)
                b = np.clip(((t + times + w / 2 - t0) * c.fs).astype(int), a + 1, len(x))
                acc.append((cs[b] - cs[a]) / (b - a))
        if acc:
            a = np.array(acc)
            if c.role in DC:
                out[i] = a.mean(0)
            else:
                a = a / np.maximum(a[:, base].mean(1, keepdims=True), 1e-12)
                out[i] = .5 * np.log2(np.maximum(np.median(a, 0), 1e-6))
        progress((i + 1) / len(labels))
    return out, times, len(on)
