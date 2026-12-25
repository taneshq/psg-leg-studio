"""Leg movement classification.

Implements the 2026 IRLSSG/EURLSSG/WSS standards (Fulda et al., Sleep Medicine,
doi 10.1016/j.sleep.2026.109429). Section numbers refer to that paper. Written
from page proofs: check against the final published version before clinical use.

Input is scored monolateral LM. Everything here is deterministic.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from .events import Event, RESP, SLEEP

LM_MIN = 0.5            # 4.2.1 A4
BILATERAL_GAP = 0.5     # 4.2.2 A2 (strictly less than)
MONO_MAX = 10.0         # 4.3 A, B3
BILATERAL_MAX = 15.0    # 4.3 B1
BILATERAL_PARTS = 4     # 4.3 B2
IMI_MIN, IMI_MAX = 10.0, 90.0   # 4.4.1
SEQ_MIN = 4             # 4.4.2
AROUSAL_GAP = 0.5       # 4.5.1 (strictly less than)
RESP_BEFORE, RESP_AFTER = 2.0, 10.25  # 4.5.2


def _r(x):
    """Drop floating point noise so that limits such as 0.5 s compare exactly."""
    return round(x, 6)


@dataclass
class Movement:
    start: float
    end: float
    parts: list            # the monolateral LM events it is made of
    bilateral: bool
    clm: bool = False
    why_not: str = ""      # why it is not a CLM
    arousal: bool = False
    rr: bool = False
    stage: str = "?"
    imi_incl: float | None = None
    imi_excl: float | None = None
    plm_incl: int = 0      # sequence number, 0 = not PLM
    plm_excl: int = 0

    @property
    def duration(self):
        return _r(self.end - self.start)

    @property
    def asleep(self):
        return self.stage in SLEEP

    def label(self):
        if not self.clm:
            return "non-CLM"
        name = "PLM" if (self.plm_incl or self.plm_excl) else "CLM"
        return ("rr" if self.rr else "nrr") + name


def is_lm(e: Event):
    return e.type == "LM" and e.status != "rejected" and _r(e.duration) >= LM_MIN


def combine_bilateral(lms):
    """4.2.2: join opposite-leg LM that overlap or are < 0.5 s apart, successively."""
    lms = sorted(lms, key=lambda e: (e.start, e.end))
    parent = list(range(len(lms)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    longest = max((e.duration for e in lms), default=0)
    for i, a in enumerate(lms):
        for j in range(i + 1, len(lms)):
            b = lms[j]
            if b.start > a.start + longest + BILATERAL_GAP:
                break
            if {a.side, b.side} == {"L", "R"} and _r(b.start - a.end) < BILATERAL_GAP:
                parent[find(j)] = find(i)
    groups = {}
    for i, e in enumerate(lms):
        groups.setdefault(find(i), []).append(e)
    out = [Movement(min(e.start for e in g), max(e.end for e in g), g, len(g) > 1)
           for g in groups.values()]
    return sorted(out, key=lambda m: (m.start, m.end))


def classify_clm(m: Movement):
    """4.3"""
    if any(_r(p.duration) > MONO_MAX for p in m.parts):
        m.why_not = "one leg active for more than 10 s"
    elif m.bilateral and m.duration > BILATERAL_MAX:
        m.why_not = "bilateral movement longer than 15 s"
    elif m.bilateral and len(m.parts) > BILATERAL_PARTS:
        m.why_not = "more than 4 single-leg movements"
    m.clm = not m.why_not


def near_arousal(start, end, arousals):
    return any(_r(a.start - end) < AROUSAL_GAP and _r(start - a.end) < AROUSAL_GAP
               for a in arousals)


def resp_related(start, end, resp):
    return any(_r(start) <= _r(x.end + RESP_AFTER) and _r(end) >= _r(x.end - RESP_BEFORE)
               for x in resp)


def sequences(moves):
    """4.4: returns ({index: imi}, [lists of indices forming PLM sequences])."""
    imis, seqs, run, prev = {}, [], [], None

    def close():
        if len(run) >= SEQ_MIN:
            seqs.append(list(run))
        run.clear()

    for i, m in enumerate(moves):
        if not m.clm:
            close()
            prev = None
            continue
        if prev is not None:
            imis[i] = _r(m.start - prev.start)
            if not IMI_MIN <= imis[i] <= IMI_MAX:
                close()
        run.append(i)
        prev = m
    close()
    return imis, seqs


@dataclass
class Result:
    moves: list
    summary: dict
    warnings: list = field(default_factory=list)
    imi_hist: list = field(default_factory=list)


def analyse(events, stages=None, epoch=30.0, duration=0.0):
    """stages: list of stage names, one per epoch. Indices need scored stages."""
    stages = stages or []
    live = [e for e in events if e.status != "rejected"]
    arousals = [e for e in live if e.type == "AROUSAL"]
    resp = [e for e in live if e.type in RESP]
    lms = [e for e in live if is_lm(e)]
    warnings = []

    short = sum(1 for e in live if e.type == "LM" and not is_lm(e))
    if short:
        warnings.append(f"{short} leg events shorter than 0.5 s are not LM and were left out.")
    if not lms:
        warnings.append("No leg movements are marked. If the legs were not recorded or not scored, the leg results below mean nothing.")
    if any(e.side == "B" for e in lms):
        warnings.append("Both legs share one channel, so bilateral rules cannot be applied "
                        "and results are not fully comparable.")
    noside = sum(1 for e in lms if e.side not in ("L", "R", "B"))
    if noside:
        warnings.append(f"{noside} leg movements have no side and cannot be combined as bilateral.")

    last, clash = {}, 0
    for e in sorted(lms, key=lambda e: e.start):
        clash += e.start < last.get(e.side, -1)
        last[e.side] = max(last.get(e.side, -1), e.end)
    if clash:
        warnings.append(f"{clash} leg movements overlap another on the same leg. Remove the duplicates.")

    def stage_at(t):
        i = int(t // epoch)
        return stages[i] if 0 <= i < len(stages) else "?"

    moves = combine_bilateral(lms)
    for m in moves:
        classify_clm(m)
        m.stage = stage_at(m.start)
        m.arousal = near_arousal(m.start, m.end, arousals)
        m.rr = resp_related(m.start, m.end, resp)

    imis, seqs = sequences(moves)
    for i, v in imis.items():
        moves[i].imi_incl = v
    for n, s in enumerate(seqs, 1):
        for i in s:
            moves[i].plm_incl = n
    # 4.5.2 B1: rrCLM are treated as absent. Non-CLM still end a sequence.
    kept = [m for m in moves if not (m.clm and m.rr)]
    imis, seqs2 = sequences(kept)
    for i, v in imis.items():
        kept[i].imi_excl = v
    for n, s in enumerate(seqs2, 1):
        for i in s:
            kept[i].plm_excl = n

    def secs(want):
        total = 0.0
        for i, s in enumerate(stages):
            if want(s):
                end = (i + 1) * epoch
                total += max(0.0, (min(end, duration) if duration else end) - i * epoch)
        return total

    tst = secs(lambda s: s in SLEEP)
    twt = secs(lambda s: s == "W")
    unscored = sum(1 for s in stages if s == "?")
    if not tst:
        warnings.append("No sleep stages are scored, so indices per hour of sleep cannot be calculated.")
    elif unscored:
        warnings.append(f"{unscored} epochs have no sleep stage and are not in sleep or wake time.")

    clms = [m for m in moves if m.clm and m.asleep]
    plms_i = [m for m in clms if m.plm_incl]
    plms_e = [m for m in clms if m.plm_excl]
    per = lambda n, t: (n / (t / 3600.0)) if t else None

    # S2: IMI <= 90 s between consecutive CLMS, including respiratory-related ones
    hist = []
    for a, b in zip(moves, moves[1:]):
        if a.clm and b.clm and a.asleep and b.asleep and b.imi_incl <= IMI_MAX:
            hist.append(b.imi_incl)

    art = sum(e.duration for e in live if e.type == "ARTIFACT")
    if art:
        warnings.append(f"{art:.0f} s are marked unusable. PLM sequences were not interrupted there "
                        "and this time was not removed from the indices.")
    waiting = sum(1 for e in live if e.status == "auto")
    if waiting:
        warnings.append(f"{waiting} algorithm events have not been reviewed by a doctor.")

    summary = {
        "TST_h": tst / 3600, "Wake_h": twt / 3600,
        "LM": len(moves), "LMS": sum(m.asleep for m in moves),
        "CLM": sum(m.clm for m in moves), "CLMS": len(clms),
        "rrCLMS": sum(m.rr for m in clms), "bilateral": sum(m.bilateral for m in moves),
        "PLMS-rr": len(plms_e), "PLMS+rr": len(plms_i), "rrPLMS": sum(m.rr for m in plms_i),
        "sequences-rr": len(seqs2), "sequences+rr": len(seqs),
        "PLMSI-rr": per(len(plms_e), tst), "PLMSI+rr": per(len(plms_i), tst),
        "PLMSAI-rr": per(sum(m.arousal for m in plms_e), tst),
        "PLMSAI+rr": per(sum(m.arousal for m in plms_i), tst),
        "PLMSRI": per(sum(m.rr for m in plms_i), tst),
        "CLMSI": per(len(clms), tst),
        "PLMWI-rr": per(sum(bool(m.plm_excl) and m.stage == "W" for m in moves), twt),
        "PLMWI+rr": per(sum(bool(m.plm_incl) and m.stage == "W" for m in moves), twt),
        "LMSI": per(sum(m.asleep for m in moves), tst),
        "PI": len(plms_i) / len(clms) if clms else None,
        "respiratory events": len(resp), "arousals": len(arousals),
        "AHI": per(sum(e.type in ("OA", "CA", "MA", "HYP") and stage_at(e.start) in SLEEP
                       for e in resp), tst),
    }
    return Result(moves, summary, warnings, hist)
