"""What each leg movement goes with: breathing events, a periodic series of its own, both, or neither.

A leg movement at the end of an apnea and a periodic leg movement (PLMS, common in restless legs
syndrome) look the same on the leg channel, and apneas that repeat every 20 to 60 s give the same
rhythm. What separates them is the other signals. This module collects that evidence for every
movement and names the pattern by fixed rules. It does not diagnose: RLS is a diagnosis from the
patient's history, and the doctor's own judgement is stored separately (Event.cause).

Rules
  Breathing   a scored apnea, hypopnea or RERA ends within the 2026 standard's window (from 10.25 s
              before the movement starts to 2 s after it ends), or, where none is scored, airflow
              falls by 30 % or more for 10 s or longer and recovers in that window.
  Periodic    in a series of 4 or more, 10 to 90 s apart, that still stands when every
              breathing-related movement is taken away.
  Both        breathing-related, but inside the time span of such an independent series.
  Isolated    neither.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np
from . import rules
from .algorithms import Resp, runs
from .events import RESP, SLEEP, TYPES

PATTERNS = {"breathing": "Breathing (OSA-type)", "periodic": "Periodic (PLM/RLS-type)", "both": "Both", "isolated": "Isolated"}
CAUSES = {"breathing": "Breathing (OSA-type)", "periodic": "Periodic (PLM/RLS-type)", "both": "Both",
          "other": "Other", "unsure": "Cannot tell"}
FLOW_DROP, DROP_MIN, DROP_MAX = .30, 10.0, 120.0


@dataclass
class Night:
    """Breathing and oxygen of the whole recording, worked out once."""
    flow: str = ""                              # channel used, "" if there is none
    drops: list = field(default_factory=list)   # (start, end, share of normal airflow left)
    sat: np.ndarray | None = None               # one value a second, NaN where unusable


@dataclass
class Evidence:
    move: rules.Movement
    pattern: str
    judged: bool                    # False: breathing was not recorded or scored, so it cannot be ruled out
    resp: object = None             # scored breathing event that explains it
    drop: tuple | None = None       # unscored airflow drop
    after: float | None = None      # seconds from the end of the breathing event to the movement
    sat_drop: float | None = None
    arousal: float | None = None    # arousal start minus movement start
    interval: float | None = None   # to the movement before, in the series it belongs to
    series: int = 0                 # movements in its independent series
    spread: float | None = None     # interval SD / mean in that series

    @property
    def cause(self):
        return next((p.cause for p in self.move.parts if p.cause), "")


def night(rec, progress=lambda f: None) -> Night:
    n = Night()
    flow = rec.roles("Airflow") or rec.roles("Nasal pressure")
    if flow:
        r, fs, pad = Resp().ratio(rec, flow[0]), Resp.FS, 2.0
        n.flow = flow[0].label
        for a, b in runs(r <= 1 - FLOW_DROP):
            s, e = max(0.0, a / fs - pad), b / fs + pad     # the 4 s amplitude window hides about 2 s a side
            if DROP_MIN <= e - s <= DROP_MAX:
                n.drops.append((s, e, float(r[a:b].min())))
    progress(.7)
    sp = rec.roles("SpO2")
    if sp:
        x = rec.read(sp[0].label)[1]
        v = np.interp(np.arange(int(rec.duration)), np.arange(len(x)) / sp[0].fs, x).astype(float)
        v[(v < 40) | (v > 101)] = np.nan
        n.sat = v
    progress(1)
    return n


def _in_window(m, end):
    return m.start <= end + rules.RESP_AFTER and m.end >= end - rules.RESP_BEFORE


def analyse(nt: Night, moves, events) -> list[Evidence]:
    """moves: rules.Result.moves. events: all scored events."""
    live = [e for e in events if e.status != "rejected"]
    resp = [e for e in live if e.type in RESP]
    refused = [e for e in events if e.status == "rejected" and e.type in RESP]
    # an airflow drop the doctor rejected as an event is not evidence
    drops = [d for d in nt.drops if not any(e.start < d[1] and e.end > d[0] for e in refused)]
    arousals = [e for e in live if e.type == "AROUSAL"]
    judged = bool(nt.flow or resp)
    out = []
    for m in moves:
        ev = Evidence(m, "isolated", judged)
        near = [x for x in resp if _in_window(m, x.end)]
        if near:
            ev.resp = min(near, key=lambda x: abs(m.start - x.end))
            ev.after = m.start - ev.resp.end
        else:
            d = [x for x in drops if _in_window(m, x[1])]
            if d:
                ev.drop = min(d, key=lambda x: abs(m.start - x[1]))
                ev.after = m.start - ev.drop[1]
        if nt.sat is not None:
            a, i, b = int(max(0, m.start - 30)), int(m.start), int(m.end + 30)
            pre, post = nt.sat[a:i + 1], nt.sat[max(0, i - 5):b]
            if np.isfinite(pre).any() and np.isfinite(post).any():
                ev.sat_drop = float(max(0.0, np.nanmax(pre) - np.nanmin(post)))
        ar = [x for x in arousals if x.start < m.end + 3 and x.end > m.start - 3]
        if ar:
            ev.arousal = min((x.start - m.start for x in ar), key=abs)
        out.append(ev)

    free = [e for e in out if not (e.move.clm and (e.resp or e.drop))]
    imis, seqs = rules.sequences([e.move for e in free])
    spans = []
    for s in seqs:
        gaps = [imis[i] for i in s[1:]]
        spread = float(np.std(gaps) / np.mean(gaps))
        spans.append((free[s[0]].move.start, free[s[-1]].move.start, len(s), spread))
        for i in s:
            free[i].pattern, free[i].series, free[i].spread = "periodic", len(s), spread
            free[i].interval = imis.get(i) if i != s[0] else None
    for e in out:
        if e.resp or e.drop:
            span = next((x for x in spans if x[0] < e.move.start < x[1]), None) if e.move.clm else None
            e.pattern = "both" if span else "breathing"
            e.interval = e.move.imi_incl
            if span:
                e.series, e.spread = span[2], span[3]
    return out


def explain(e: Evidence) -> list[tuple[str, str]]:
    """The evidence as (points to, sentence). points to: breathing, periodic, neutral or missing."""
    t, m = [], e.move
    when = lambda s: f"{abs(s):.1f} s {'after' if s >= 0 else 'before'}"
    if e.resp:
        t.append(("breathing", f"Starts {when(e.after)} the end of a scored {TYPES[e.resp.type][0].lower()}."))
    elif e.drop:
        t.append(("breathing", f"Starts about {when(e.after)} airflow recovers from a fall to {e.drop[2] * 100:.0f}% of normal that "
                               f"lasted {e.drop[1] - e.drop[0]:.0f} s. No breathing event is scored there."))
    elif e.judged:
        t.append(("periodic" if e.series else "neutral", "No breathing event or airflow drop ends near it."))
    else:
        t.append(("missing", "Breathing is not recorded or scored, so a breathing cause cannot be ruled out."))
    if e.series:
        t.append(("periodic", f"{'Inside' if e.pattern == 'both' else 'Part of'} a series of {e.series} movements"
                              f"{' not explained by breathing' if e.judged else ''}. Intervals vary by {e.spread * 100:.0f}%."))
    elif not m.clm:
        t.append(("neutral", f"Not a candidate leg movement: {m.why_not}."))
    else:
        t.append(("neutral", "Not in a periodic series once breathing-related movements are taken away."))
    if e.sat_drop is not None:
        if e.sat_drop >= 3:
            t.append(("breathing", f"Oxygen falls by {e.sat_drop:.0f}% around it."))
        else:
            t.append(("neutral", f"Oxygen falls by {e.sat_drop:.0f}%, less than 3%."))
    if e.arousal is not None:
        t.append(("neutral", f"An arousal starts {when(e.arousal)} the movement starts."))
    if e.move.stage == "W":
        t.append(("neutral", "In wake."))
    return t


def summary(evs) -> dict:
    asleep = [e for e in evs if e.move.stage in SLEEP]
    unstaged = sum(e.move.stage == "?" for e in evs)
    if not asleep:                      # nothing staged yet: describe all movements rather than none
        asleep = evs if unstaged else []
    out = {"sleep": len(asleep) if unstaged < len(evs) or not evs else 0, "unstaged": unstaged, "wake": sum(e.move.stage == "W" for e in evs), "judged": all(e.judged for e in evs),
           "unscored_drops": sum(e.drop is not None for e in evs), "doctor": {}, "agree": 0, "both_judged": 0}
    out.update({k: sum(e.pattern == k for e in asleep) for k in PATTERNS})
    for e in evs:
        if e.cause:
            out["doctor"][e.cause] = out["doctor"].get(e.cause, 0) + 1
            if e.cause in PATTERNS:
                out["both_judged"] += 1
                out["agree"] += e.cause == e.pattern
    return out
