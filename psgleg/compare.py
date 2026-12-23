"""Human vs algorithm: how far the doctor's scoring and an algorithm's agree, and where they do not."""
from __future__ import annotations
from dataclasses import dataclass
from .events import SLEEP

SCORED = ("W", "N1", "N2", "N3", "R")


@dataclass
class StageAgreement:
    epochs: int                 # epochs both scored
    agree: int
    kappa: float | None
    confusion: dict             # (doctor, algorithm) -> count
    per_stage: dict             # stage -> dict(doctor, algorithm, agree, recall, precision)
    disagreements: list         # epoch indices

    @property
    def accuracy(self):
        return self.agree / self.epochs if self.epochs else None


def cohen_kappa(pairs, labels=SCORED):
    n = len(pairs)
    if not n:
        return None
    po = sum(a == b for a, b in pairs) / n
    pe = sum((sum(a == l for a, _ in pairs) / n) * (sum(b == l for _, b in pairs) / n) for l in labels)
    return None if pe >= 1 else (po - pe) / (1 - pe)


def stage_agreement(doctor, algo) -> StageAgreement:
    """Epoch by epoch, over the epochs that both the doctor and the algorithm staged."""
    idx = [i for i, (a, b) in enumerate(zip(doctor, algo)) if a in SCORED and b in SCORED]
    pairs = [(doctor[i], algo[i]) for i in idx]
    conf = {(a, b): 0 for a in SCORED for b in SCORED}
    for p in pairs:
        conf[p] += 1
    per = {}
    for s in SCORED:
        d = sum(conf[s, b] for b in SCORED)
        g = sum(conf[a, s] for a in SCORED)
        per[s] = dict(doctor=d, algorithm=g, agree=conf[s, s],
                      recall=conf[s, s] / d if d else None, precision=conf[s, s] / g if g else None)
    return StageAgreement(len(pairs), sum(a == b for a, b in pairs), cohen_kappa(pairs), conf, per,
                          [i for i in idx if doctor[i] != algo[i]])


def architecture(stages, epoch=30.0):
    """Sleep architecture from one set of stages: times in minutes, shares of total sleep time."""
    mins = {s: stages.count(s) * epoch / 60 for s in SCORED}
    scored = [i for i, s in enumerate(stages) if s in SCORED]
    tst = sum(mins[s] for s in SLEEP)
    first = next((i for i, s in enumerate(stages) if s in SLEEP), None)
    tib = (scored[-1] - scored[0] + 1) * epoch / 60 if scored else 0
    out = {"TST_min": tst, "TIB_min": tib, "SE": tst / tib if tib else None,
           "latency_min": (first - scored[0]) * epoch / 60 if first is not None and scored else None,
           "REM_latency_min": None}
    if first is not None:
        rem = next((i for i, s in enumerate(stages) if s == "R" and i >= first), None)
        out["REM_latency_min"] = (rem - first) * epoch / 60 if rem is not None else None
    for s in SCORED:
        out[f"{s}_min"] = mins[s]
        if s in SLEEP:
            out[f"{s}_pct"] = mins[s] / tst if tst else None
    return out


def review_rates(events, algo_ids):
    """How the doctor handled each algorithm's marks: {algo id: dict(accepted, rejected, waiting)}."""
    out = {}
    for e in events:
        if e.source in algo_ids:
            r = out.setdefault(e.source, dict(accepted=0, rejected=0, waiting=0))
            r[{"accepted": "accepted", "rejected": "rejected"}.get(e.status, "waiting")] += 1
    return out
