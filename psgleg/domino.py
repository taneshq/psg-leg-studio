"""Scoring exported as text files from SOMNOmedics DOMINO: one .txt per result, all in one folder.

Each file starts with a few "Name: value" lines (Signal ID, Start Time, Unit, Signal Type, Rate), then:
  Sleep profile      21:40:00,000; N2                              one line per epoch
  events             22:05:41,090-22:06:06,670; 26;Hypopnea        start-end; size; name
  user markers       21:49:51,400; Lights Off
Lines carry a clock time without a date, so midnight is found by following them in order. Files are told apart by their
Signal ID, not by their name. Curves (heart rate, spectra) and body position are not scoring and are left alone.
"""
from __future__ import annotations
import math, re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

DAY = 86400.0
LINE = re.compile(r"(\d\d?):(\d\d):(\d\d)(?:[.,](\d+))?(?:\s*-\s*(\d\d?):(\d\d):(\d\d)(?:[.,](\d+))?)?\s*;\s*(.*)")
PROFILE, MARKERS, NOT_EVENTS = "schlafprofil\\profil", "user markers", ("spo2\\spo2_hb",)      # hypoxic burden repeats the desaturations


@dataclass
class Export:
    marks: list = field(default_factory=list)        # (start in s from the recording's start, duration, text, channel)
    stages: int = 0
    empty: int = 0                                   # epochs without a stage in the export
    shift: float = 0.0                               # s by which its epochs start before (+) or after (-) the app's
    counts: Counter = field(default_factory=Counter) # events by name
    markers: int = 0
    outside: int = 0                                 # lines outside the recording
    unread: int = 0                                  # lines that could not be read
    warnings: list = field(default_factory=list)


def _sec(h, m, s, f):
    return int(h) * 3600 + int(m) * 60 + int(s) + (float("0." + f) if f else 0.0)


def parse_file(path):
    """(header dict, [(start, end or None, fields)], unread lines). Times in s from midnight of the start day; None if the
    file is not such an export."""
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    if not text.lstrip().startswith("Signal ID:"):
        return None
    head, rows, bad, prev = {}, [], 0, None
    for ln in re.split(r"[\r\n]+", text):
        ln = ln.strip()
        m = LINE.fullmatch(ln)
        if not m:
            if ln and not rows and ":" in ln:
                k, v = ln.split(":", 1)
                head[k.strip().lower()] = v.strip()
            elif ln:
                bad += 1
            continue
        g = m.groups()
        if prev is None:
            c = re.search(r"(\d\d?):(\d\d):(\d\d)\s*$", head.get("start time", ""))
            prev = _sec(*c.groups(), None) if c else _sec(*g[:4])
        a = _sec(*g[:4])
        a += DAY * round((prev - a) / DAY)           # the day that puts it nearest to the line before
        prev, b = a, None
        if g[4] is not None:
            b = _sec(*g[4:8])
            while b < a:
                b += DAY
            if b - a > DAY / 2:
                bad += 1
                continue
        rows.append((a, b, [x.strip() for x in g[8].split(";")]))
    return head, rows, bad


def _dates(head):
    """The start day as day-month and as month-day, whichever exist."""
    m = re.match(r"(\d\d?)[-./](\d\d?)[-./](\d{4})", head.get("start time", ""))
    out = []
    if m:
        a, b, y = map(int, m.groups())
        for d, mo in ((a, b), (b, a)):
            try:
                out.append(datetime(y, mo, d))
            except ValueError:
                pass
    return out


def read(folder, start, duration):
    """Reads every export file in the folder and places it on a recording that begins at `start` and lasts `duration` s."""
    from .epochs import EPOCH
    from .session import parse_stage
    files = []
    for p in sorted(Path(folder).glob("*")):
        if p.suffix.lower() == ".txt" and p.is_file() and p.stat().st_size < 50e6:
            f = parse_file(p)
            if f:
                files.append(f)
    if not files:
        raise ValueError("This folder holds no DOMINO text export. Its .txt files start with a line 'Signal ID:'.")
    x = Export()
    midnight = datetime(start.year, start.month, start.day)
    dates = next((d for h, _, _ in files if (d := _dates(h))), [])
    t0 = (start - midnight).total_seconds()
    near = [d for d in dates if abs((d - midnight) / timedelta(days=1)) <= 1]
    day = (near[0] - midnight).total_seconds() if near else 0.0
    if dates and not near:
        x.warnings.append(f"The dates differ: the export says {dates[0]:%d %b %Y}, the recording {start:%d %b %Y}. "
                          "Only the clock times were matched. Make sure both are the same night.")
    elif not dates:
        x.warnings.append("The export states no date. Only the clock times were matched.")
    if not near:                                     # without a date, the start nearest to the recording's
        first = next((r[0][0] for _, r, _ in files if r), t0)
        day = DAY * round((t0 - first) / DAY)
    seen = set()
    for head, rows, bad in files:
        sid, x.unread = head.get("signal id", "").lower(), x.unread + bad
        if sid == PROFILE:
            r = float(re.sub(r"[^\d.]", "", head.get("rate", "30").replace(",", ".")) or 30)
            if r != EPOCH:
                x.warnings.append(f"The sleep profile has epochs of {r:g} s, not 30 s, and was left out.")
                continue
            for a, _, f in rows:
                on = a + day - t0
                s = parse_stage(f[0])
                if not s:
                    x.empty += 1
                elif 0 <= int((on + EPOCH / 2) // EPOCH) < math.ceil(duration / EPOCH):
                    x.marks.append((on, EPOCH, f[0], "")); x.stages += 1
                    x.shift = -((on + EPOCH / 2) % EPOCH - EPOCH / 2)
                else:
                    x.outside += 1
        elif sid == MARKERS or (head.get("signal type", "").lower().startswith("impuls") and sid not in NOT_EVENTS):
            for a, b, f in rows:
                on, name = a + day - t0, f[-1]
                if sid == MARKERS:
                    b, name = a + 1, "; ".join(f)
                if b is None or not name:
                    x.unread += 1
                elif not (0 <= on < duration):
                    x.outside += 1
                elif (sid == MARKERS, on, name) not in seen:
                    seen.add((sid == MARKERS, on, name))
                    x.marks.append((on, b - a, ("Marker: " if sid == MARKERS else "") + name, ""))
                    if sid == MARKERS:
                        x.markers += 1
                    else:
                        x.counts[name] += 1
    if not x.marks:
        raise ValueError("The export holds no sleep stages, events or markers within this recording. Is it the same night?")
    return x
