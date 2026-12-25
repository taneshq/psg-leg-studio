"""Explainable rule-based sleep stager.

Every 30 s epoch gets a stage, the measurements behind it and the rule that decided it, in
words a sleep doctor can check against the trace. Features follow the AASM manual where it
gives a number (slow waves of 0.5-2 Hz over 75 µV in at least 20 % of the epoch for N3);
the other limits are design choices, tunable in the Algorithms tab, and are compared with the
night's own median so that they do not depend on amplifier gain.

This is a transparent baseline for human vs algorithm comparison, not a validated scorer.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import re, warnings
import numpy as np
from scipy import signal
from .algorithms import Param, band
from .edf import NO_SCALE
from .epochs import EPOCH

BANDS = {"delta": (.5, 4), "theta": (4, 8), "alpha": (8, 12), "sigma": (12, 15), "beta": (15, 30)}


@dataclass
class Staging:
    """Output of a stager: one entry per epoch."""
    algo: str
    name: str
    stages: list
    reasons: list
    confidence: list
    features: list
    params: dict = field(default_factory=dict)
    marks: list = field(default_factory=list)       # [kind, start, end]: waves the stager found (aasm.NAMES)
    leads: dict = field(default_factory=dict)       # kind: signal it was found on

    def to_dict(self):
        return dict(algo=self.algo, name=self.name, stages=self.stages, reasons=self.reasons,
                    confidence=self.confidence, features=self.features, params=self.params, marks=self.marks, leads=self.leads)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


def to_ear(c):
    """Recorded against an ear or mastoid (C4-A1, F3-M2), as AASM asks. Between two scalp leads slow waves look too small."""
    return bool(re.search(r"[am][12]\b", c.label.lower()))


def pick_eeg(rec, n=2):
    """Central leads first (C3/C4), then frontal, then any EEG fast enough for 30 Hz."""
    eeg = [c for c in rec.roles("EEG") if c.fs >= 64]
    rank = lambda c: (0 if re.search(r"\bc[34]\b", c.label.lower()) else 1 if re.search(r"\bf[34z]\b", c.label.lower()) else 2)
    return sorted(eeg, key=lambda c: (not to_ear(c), rank(c)))[:n]


def need_scale(eeg):
    """Slow waves are judged by their size, so without microvolts there is no honest N3, and no staging."""
    if all(c.unit == NO_SCALE for c in eeg):
        raise ValueError("The EEG in this file has no usable voltage scale, so the 75 µV rule for slow waves cannot be checked. "
                         "The signals can be viewed, but not staged.")


def per_epoch(x, fs, n_ep):
    """Reshape a whole-night signal into (epochs, samples), padding the last epoch."""
    k = int(round(EPOCH * fs))
    x = np.asarray(x[:n_ep * k], np.float32)
    if len(x) < n_ep * k:
        x = np.concatenate([x, np.full(n_ep * k - len(x), np.nan, np.float32)])
    return x.reshape(n_ep, k)


def rms(a):
    return np.sqrt(np.nanmean(np.square(a - np.nanmean(a, 1, keepdims=True)), 1))


def eeg_features(rec, chans, n_ep):
    """Relative band power and slow-wave share per epoch, averaged over the chosen leads."""
    rel = {b: np.zeros(n_ep) for b in BANDS}
    sw = np.zeros(n_ep)
    for c in chans:
        _, x = rec.read(c.label)
        ep = per_epoch(x, c.fs, n_ep)
        f, p = signal.welch(np.nan_to_num(ep), fs=c.fs, nperseg=int(2 * c.fs), axis=1)
        tot = p[:, (f >= .5) & (f < 30)].sum(1) + 1e-12
        for b, (lo, hi) in BANDS.items():
            rel[b] += p[:, (f >= lo) & (f < hi)].sum(1) / tot / len(chans)
        # AASM N3: waves of 0.5-2 Hz with peak-to-peak over 75 µV, share of 1 s windows
        slow = per_epoch(band(x, c.fs, .5, 2, 2), c.fs, n_ep)
        win = slow[:, :slow.shape[1] // 30 * 30].reshape(n_ep, 30, -1)
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)     # the padded end of the last epoch is NaN
            sw += np.mean(np.nanmax(win, 2) - np.nanmin(win, 2) >= 75, 1) / len(chans)
    return rel, sw


def relative_level(rec, chans, lo, hi, n_ep, diff=False):
    """Epoch RMS in a band, divided by the night's median. None without a channel."""
    if not chans:
        return None
    xs = []
    for c in chans[:2]:
        _, x = rec.read(c.label)
        if .45 * c.fs <= lo:        # stored as a slow level (chin tone at 1 Hz), not as a waveform
            r = np.nanmean(np.abs(per_epoch(x, c.fs, n_ep)), 1)
            return r / max(float(np.nanmedian(r)), 1e-9)
        xs.append((band(x, c.fs, lo, min(hi, .45 * c.fs), 2), c.fs))
    if diff and len(xs) == 2 and xs[0][1] == xs[1][1] and len(xs[0][0]) == len(xs[1][0]):
        x, fs = xs[0][0] - xs[1][0], xs[0][1]   # eye movements are out of phase, EEG spill-over is not
    else:
        x, fs = xs[0]
    r = rms(per_epoch(x, fs, n_ep))
    return r / max(float(np.nanmedian(r)), 1e-9)


class RuleStager:
    id, name, kind = "stage_rules", "Sleep stages: band power (older, simpler)", "STAGE"
    about = ("Stages each 30 s epoch from EEG band power, AASM slow waves, eye movements and chin tone, "
             "and writes the reason for every epoch. Stored apart from the doctor's stages, for comparison. "
             "Not validated: a transparent baseline.")
    params = [Param("sw", "Slow waves for N3", 20, 5, 50, 1, "%"),
              Param("wake", "Fast/slow EEG ratio for wake", .8, .1, 5, .05, "x"),
              Param("n2", "Fast/slow ratio below which N2", .15, .02, 1, .01, "x"),
              Param("atonia", "Chin tone for REM, of night median", .6, .1, 1.5, .05, "x"),
              Param("rem_eog", "Eye movement for REM, of night median", 1.5, 1, 5, .1, "x")]

    def run(self, rec, p, progress=lambda f: None) -> Staging:
        n_ep = int(np.ceil(rec.duration / EPOCH))
        eeg = pick_eeg(rec)
        if not eeg:
            raise ValueError("No EEG channel sampled at 64 Hz or more is set. Set the role EEG in the Signals panel.")
        need_scale(eeg)
        rel, sw = eeg_features(rec, eeg, n_ep); progress(.5)
        eog = relative_level(rec, rec.roles("EOG"), .5, 5, n_ep, diff=True); progress(.7)
        chin = relative_level(rec, rec.roles("Chin EMG"), 10, 100, n_ep); progress(.9)
        stages, reasons, conf, feats = [], [], [], []
        for i in range(n_ep):
            f = {b: round(float(rel[b][i]), 3) for b in BANDS}
            f["slow_waves"] = round(float(sw[i]), 3)
            f["fast_slow"] = round(float((rel["alpha"][i] + rel["beta"][i]) / max(rel["delta"][i] + rel["theta"][i], 1e-6)), 3)
            f["chin"] = None if chin is None else round(float(chin[i]), 2)
            f["eog"] = None if eog is None else round(float(eog[i]), 2)
            st, why, c = self.decide(f, p)
            stages.append(st); reasons.append(why); conf.append(round(c, 2)); feats.append(f)
        progress(1)
        return Staging(self.id, self.name, stages, reasons, conf, feats, dict(p))

    @staticmethod
    def decide(f, p):
        """Returns (stage, reason, confidence 0-1). Rules are tried in order; the first that fits decides."""
        sw, fs, chin, eog = f["slow_waves"] * 100, f["fast_slow"], f["chin"], f["eog"]
        margin = lambda v, lim: min(1.0, .5 + abs(v - lim) / (2 * max(lim, 1e-6)))
        if sw >= p["sw"]:
            return "N3", f"Slow waves over 75 µV in {sw:.0f}% of the epoch (N3 needs {p['sw']:.0f}%).", margin(sw, p["sw"])
        tone = "" if chin is None else f", chin tone {chin:.1f}x the night's median"
        if fs >= p["wake"] and (chin is None or chin >= p["atonia"]):
            return "W", f"Fast EEG dominates: alpha+beta {fs:.2f}x delta+theta (wake from {p['wake']:.2f}x){tone}.", margin(fs, p["wake"])
        if chin is not None and chin <= p["atonia"] and sw < 5 and fs >= p["n2"]:
            if eog is not None and eog >= p["rem_eog"]:
                return "R", (f"Low chin tone ({chin:.1f}x median, REM from {p['atonia']:.1f}x) with rapid eye movements "
                             f"({eog:.1f}x median) and mixed-frequency EEG."), min(margin(chin, p["atonia"]), margin(eog, p["rem_eog"]))
            return "R", (f"Low chin tone ({chin:.1f}x median) and mixed-frequency EEG, but no rapid eye movements "
                         f"(eye signal {'missing' if eog is None else f'{eog:.1f}x median'}): REM by atonia only."), .4
        if fs < p["n2"]:
            return "N2", (f"Slow activity dominates (fast/slow {fs:.2f}, N2 below {p['n2']:.2f}) with slow waves in only "
                          f"{sw:.0f}% of the epoch; sigma (spindle band) {f['sigma'] * 100:.0f}% of power."), margin(fs, p["n2"])
        return "N1", (f"Mixed, low-amplitude EEG: fast/slow {fs:.2f} sits between N2 ({p['n2']:.2f}) and wake ({p['wake']:.2f}); "
                      f"theta {f['theta'] * 100:.0f}% of power{tone}."), .5


STAGERS = [RuleStager]
