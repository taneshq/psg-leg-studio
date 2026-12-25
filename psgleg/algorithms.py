"""Detectors the doctor can pick, tune, run and compare.

Each algorithm is a class with: id, name, kind, about, params and run(rec, params,
progress) -> list[Event]. Drop a .py file with an ALGORITHMS list into the
"algorithms" folder (Algorithms menu > Open algorithms folder) to add your own.

These are transparent signal-processing baselines. None is clinically validated.
"""
from __future__ import annotations
from dataclasses import dataclass
import importlib.util, traceback
import numpy as np
from scipy import signal, ndimage
from .edf import NO_SCALE
from .events import Event


@dataclass
class Param:
    key: str
    label: str
    default: float
    lo: float
    hi: float
    step: float
    unit: str = ""


def band(x, fs, lo, hi, order=4):
    hi = min(hi, 0.45 * fs)
    if hi <= lo:
        raise ValueError(f"The channel is sampled at {fs:g} Hz, too slow for a {lo:g} Hz filter.")
    return signal.sosfiltfilt(signal.butter(order, [lo, hi], "band", fs=fs, output="sos"), x).astype(np.float32)


def runs(mask):
    """[(start, end)] index pairs of the True stretches, end exclusive."""
    d = np.diff(np.concatenate(([0], np.asarray(mask, np.int8), [0])))
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def fill_gaps(rs, n):
    out = []
    for a, b in rs:
        if out and a - out[-1][1] < n:
            out[-1][1] = b
        else:
            out.append([a, b])
    return out


def moving_mean(x, n):
    return ndimage.uniform_filter1d(x, max(1, int(n)), mode="nearest")


def baseline(env, fs, window=30.0, pct=25):
    """Slowly changing resting level: low percentile of the envelope, at 4 Hz.
    A 30 s window at the 25th percentile follows shifts that last about 15 s or more."""
    k = max(1, int(fs / 4))
    n = len(env) // k
    if n < 4:
        return np.full(len(env), np.percentile(env, pct), np.float32)
    small = env[:n * k].reshape(n, k).mean(1)
    size = min(n, int(window * fs / k))
    b = ndimage.percentile_filter(small, pct, size=size, mode="nearest")
    return np.interp(np.arange(len(env)), (np.arange(n) + .5) * k, b).astype(np.float32)


def leg_channels(rec):
    legs = rec.roles("Leg L", "Leg R") or rec.roles("Leg L+R")
    if not legs:
        raise ValueError("No leg channel is set. Give the leg EMG channels the role Leg L or Leg R "
                         "in the Signals panel.")
    legs = [c for c in legs if c.unit != NO_SCALE]
    if not legs:
        raise ValueError("The leg channels in this file have no usable voltage scale, so the 8 µV rule for leg movements cannot be checked.")
    slow = [c for c in legs if 0 < c.low_pass < 30]
    legs = [c for c in legs if c not in slow]
    if not legs:
        raise ValueError(f"The leg channels were recorded with a {slow[0].low_pass:g} Hz low-pass filter ({', '.join(c.label for c in slow)}). Leg "
                         "EMG lies mostly between 10 and 100 Hz, so the muscle signal is gone and leg movements cannot be detected.")
    return [(c, {"Leg L": "L", "Leg R": "R"}.get(c.role, "B")) for c in legs]


def lm_from_envelope(above, absx, fs, p):
    """Apply the 2026 onset, offset, duration and morphology criteria (4.2.1).
    above: envelope over baseline; absx: absolute amplitude over baseline."""
    low = above >= p["offset"]
    hold = int(round(p["hold"] * fs))
    out = []
    # a movement ends only once the signal has stayed under the offset level for `hold`
    for a, b in fill_gaps(runs(low), hold):
        hit = np.flatnonzero(above[a:b] >= p["onset"])
        if not len(hit):
            continue
        s = a + hit[0]
        win = max(1, int(0.5 * fs))
        if b - s < win:
            continue
        seg = absx[s:b]
        # median over 0.5 s windows moved in 0.1 s steps
        step = max(1, int(0.1 * fs))
        best = max(np.median(seg[i:i + win]) for i in range(0, len(seg) - win + 1, step))
        if best >= p["morph"]:
            out.append((s / fs, b / fs))
    return out


LM_PARAMS = [
    Param("onset", "Onset above baseline", 8, 1, 50, .5, "µV"),
    Param("offset", "Offset above baseline", 2, .5, 20, .5, "µV"),
    Param("hold", "Time below offset to end", .5, .1, 3, .1, "s"),
    Param("morph", "Minimum 0.5 s median", 2, 0, 20, .5, "µV"),
]


class LmEnvelope:
    id, name, kind = "lm_envelope", "Leg movement: smoothed envelope", "LM"
    about = ("Applies the 2026 onset (8 µV), offset (2 µV) and duration limits to a smoothed EMG envelope. "
             "Closest to how a scorer reads the trace. The paper does not fix the amount of smoothing.")
    params = LM_PARAMS + [Param("smooth", "Smoothing", .15, .02, 1, .01, "s")]

    def run(self, rec, p, progress=lambda f: None):
        out, legs = [], leg_channels(rec)
        for i, (c, side) in enumerate(legs):
            _, x = rec.read(c.label)
            ax = np.abs(band(x, c.fs, 10, 100))
            env = self.envelope(ax, x, c.fs, p)
            b = baseline(env, c.fs)
            for s, e in lm_from_envelope(env - b, ax - b, c.fs, p):
                lvl = b[int(s * c.fs)]
                out.append(Event("LM", s, e, c.label, side, "auto", self.id,
                                 f"Resting baseline {lvl:.0f} µV is above 16 µV: interpret with caution"
                                 if lvl > 16 else ""))
            progress((i + 1) / len(legs))
        return out

    def envelope(self, ax, x, fs, p):
        return moving_mean(ax, p["smooth"] * fs)


class LmPeak(LmEnvelope):
    id, name = "lm_peak", "Leg movement: peak amplitude"
    about = ("Uses the largest EMG deflection in a short window instead of an average, so it reads the "
             "thresholds from the peaks. More sensitive, with more false detections.")
    params = LM_PARAMS + [Param("smooth", "Peak window", .1, .02, .5, .01, "s")]

    def envelope(self, ax, x, fs, p):
        return ndimage.maximum_filter1d(ax, max(1, int(p["smooth"] * fs)), mode="nearest")


class LmTeager:
    id, name, kind = "lm_teager", "Leg movement: adaptive energy", "LM"
    about = ("Teager-Kaiser energy compared with the background noise. Needs no microvolt calibration, "
             "so it suits recordings with uncertain gain. It does not apply the 8/2 µV limits.")
    params = [Param("k", "Threshold over noise", 8, 2, 40, 1, "x"),
              Param("hold", "Time below offset to end", .5, .1, 3, .1, "s"),
              Param("smooth", "Smoothing", .2, .02, 1, .01, "s")]

    def run(self, rec, p, progress=lambda f: None):
        out, legs = [], leg_channels(rec)
        for i, (c, side) in enumerate(legs):
            _, x = rec.read(c.label)
            y = band(x, c.fs, 10, 100)
            t = np.zeros_like(y)
            t[1:-1] = np.abs(y[1:-1] ** 2 - y[:-2] * y[2:])
            env = np.sqrt(moving_mean(t, p["smooth"] * c.fs))
            r = env / np.maximum(baseline(env, c.fs), 1e-6)
            for a, b in fill_gaps(runs(r >= max(1.5, p["k"] / 4)), int(p["hold"] * c.fs)):
                hit = np.flatnonzero(r[a:b] >= p["k"])
                if len(hit) and b - a - hit[0] >= .5 * c.fs:
                    out.append(Event("LM", (a + hit[0]) / c.fs, b / c.fs, c.label, side, "auto", self.id))
            progress((i + 1) / len(legs))
        return out


class Resp:
    id, name, kind = "resp_amplitude", "OSA: apnea and hypopnea from airflow", "RESP"
    about = ("Finds drops in breathing amplitude against the preceding breathing. Apnea type comes from the effort "
             "belts. A hypopnea needs an oxygen drop after it. Screening aid, not AASM scoring.")
    params = [Param("apnea", "Apnea flow drop", 90, 70, 100, 1, "%"),
              Param("hyp", "Hypopnea flow drop", 30, 20, 70, 1, "%"),
              Param("dur", "Minimum duration", 10, 5, 30, 1, "s"),
              Param("desat", "Oxygen drop for hypopnea", 3, 2, 10, 1, "%")]
    FS = 10.0

    def amplitude(self, rec, c):
        _, x = rec.read(c.label)
        n = int(rec.duration * self.FS)
        k = max(1, int(c.fs / self.FS))
        if k > 1:
            x = moving_mean(x, k)
        x = np.interp(np.arange(n) / self.FS, np.arange(len(x)) / c.fs, x)
        x = band(x, self.FS, .1, 1.0, 2)
        w = int(4 * self.FS)
        return ndimage.maximum_filter1d(x, w) - ndimage.minimum_filter1d(x, w)

    def ratio(self, rec, c):
        """Breathing amplitude against the 70th percentile of the 2 minutes before, at 10 Hz."""
        w = int(120 * self.FS)
        a = self.amplitude(rec, c)
        small = ndimage.percentile_filter(a[::10], 70, size=max(3, w // 10), origin=max(0, w // 20 - 1),
                                          mode="nearest")
        return a / np.maximum(np.interp(np.arange(len(a)), np.arange(len(small)) * 10, small), 1e-9)

    def run(self, rec, p, progress=lambda f: None):
        flow = rec.roles("Airflow") or rec.roles("Nasal pressure")
        hflow = rec.roles("Nasal pressure") or flow
        if not flow:
            raise ValueError("No airflow or nasal pressure channel is set.")
        fs, ratio = self.FS, lambda c: self.ratio(rec, c)
        ra = ratio(flow[0]); progress(.3)
        rh = ratio(hflow[0]) if hflow[0] is not flow[0] else ra; progress(.5)
        effort = [ratio(c) for c in rec.roles("Thorax", "Abdomen")]; progress(.7)
        spo2 = rec.roles("SpO2")
        sat, sfs = (rec.read(spo2[0].label)[1], spo2[0].fs) if spo2 else (None, 1)
        out, pad = [], 2.0      # the 4 s amplitude window hides ~2 s at each side

        def spans(r, drop):
            for a, b in runs(r <= 1 - drop / 100):
                s, e = max(0, a / fs - pad), b / fs + pad
                if p["dur"] <= e - s <= 120:
                    yield s, e
        for s, e in spans(ra, p["apnea"]):
            typ = "OA"
            if effort:
                q = np.max([x[int(s * fs):int(e * fs)] for x in effort], axis=0) > .25
                h = len(q) // 2
                typ = "CA" if q.mean() < .3 else "MA" if q[:h].mean() < .3 and q[h:].mean() > .6 else "OA"
            out.append(Event(typ, s, e, flow[0].label, "", "auto", self.id))
        ap = list(out)
        for s, e in spans(rh, p["hyp"]):
            if any(x.start < e and x.end > s for x in ap) or sat is None:
                continue
            pre = sat[int(max(0, s - 10) * sfs):int((s + 5) * sfs)]
            post = sat[int(s * sfs):int((e + 30) * sfs)]
            pre, post = pre[pre > 40], post[post > 40]
            if len(pre) and len(post) and pre.max() - post.min() >= p["desat"]:
                out.append(Event("HYP", s, e, hflow[0].label, "", "auto", self.id))
        progress(1)
        return out


class Desat:
    id, name, kind = "desat", "Oxygen desaturation", "SPO2"
    about = "Marks falls in SpO2 from a recent peak, and ignores readings that look like a lost probe."
    params = [Param("drop", "Minimum drop", 3, 2, 10, 1, "%"), Param("dur", "Minimum duration", 5, 2, 60, 1, "s")]

    def run(self, rec, p, progress=lambda f: None):
        ch = rec.roles("SpO2")
        if not ch:
            raise ValueError("No SpO2 channel is set.")
        c = ch[0]
        x = rec.read(c.label)[1]
        n = int(rec.duration)
        s = np.interp(np.arange(n), np.arange(len(x)) / c.fs, x)
        bad = (s < 40) | (s > 101)
        s = ndimage.median_filter(np.where(bad, np.nan_to_num(np.median(s[~bad]) if (~bad).any() else 0), s), 3)
        out, i = [], 0
        while i < n - 1:
            j, peak = i, s[i]
            if s[i + 1] >= peak:
                i += 1
                continue
            low = i
            while j < n - 1 and j - i < 120:
                j += 1
                if s[j] < s[low]:
                    low = j
                if s[j] >= s[low] + max(1.0, .5 * (peak - s[low])) or s[j] > peak:
                    break
            if peak - s[low] >= p["drop"] and j - i >= p["dur"] and not bad[i:j].any():
                out.append(Event("DESAT", float(i), float(j), c.label, "", "auto", self.id,
                                 f"{peak:.0f}% to {s[low]:.0f}%"))
                i = j
            else:
                i += 1
        progress(1)
        return out


class Arousal:
    id, name, kind = "arousal_eeg", "Arousal: EEG frequency shift", "AROUSAL"
    about = ("Marks sudden rises in alpha and beta EEG power lasting 3 to 15 s against the 10 s before. "
             "Does not check sleep stage, so review the marks, above all in wake and REM.")
    params = [Param("k", "Rise in fast activity", 2.5, 1.2, 8, .1, "x"),
              Param("dur", "Minimum duration", 3, 2, 10, .5, "s")]

    def run(self, rec, p, progress=lambda f: None):
        ch = [c for c in rec.roles("EEG") if c.fs >= 80][:6]
        if not ch:
            raise ValueError("No EEG channel sampled at 80 Hz or more is set.")
        fs, n, rs = 4.0, int(rec.duration * 4), []
        for i, c in enumerate(ch):
            x = rec.read(c.label)[1]
            y = np.sqrt(np.maximum(0, moving_mean(band(x, c.fs, 8, 30) ** 2, c.fs)))     # rounding can dip under 0
            y = np.interp(np.arange(n) / fs, np.arange(len(y)) / c.fs, y)
            cs = np.concatenate(([0], np.cumsum(y)))
            k = np.arange(n)
            a = np.maximum(0, k - int(11 * fs)); b = np.maximum(a + 1, k - int(1 * fs))
            rs.append(y / np.maximum((cs[np.minimum(b, n)] - cs[a]) / (np.minimum(b, n) - a), 1e-6))
            progress((i + 1) / len(ch))
        r = np.median(rs, axis=0)
        out = []
        for a, b in fill_gaps(runs(r >= p["k"] / 1.5), int(fs)):
            if r[a:b].max() >= p["k"] and p["dur"] <= (b - a) / fs <= 15 and a > 11 * fs:
                out.append(Event("AROUSAL", a / fs, b / fs, ch[0].label, "", "auto", self.id))
        return out


BUILTIN = [LmEnvelope, LmPeak, LmTeager, Resp, Desat, Arousal]


def load_all(folder=None):
    """Built-in algorithms plus the doctor's own files. Returns (dict, [problems])."""
    from .aasm import AasmStager
    from .staging import STAGERS        # imported here: staging builds on this module
    algos, problems = {c.id: c() for c in BUILTIN + [AasmStager] + STAGERS}, []
    for f in sorted(folder.glob("*.py")) if folder and folder.exists() else []:
        if f.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"userlgo_{f.stem}", f)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            for c in m.ALGORITHMS:
                if c.id in algos:
                    raise ValueError(f"the id {c.id!r} is already used")
                algos[c.id] = c()
        except Exception as e:
            problems.append(f"{f.name}: {e or traceback.format_exc(limit=1)}")
    return algos, problems


def agreement(found, truth, iou=0.2):
    """Event-by-event match on the same side: greedy one-to-one by overlap / union."""
    pairs = []
    truth = sorted(truth, key=lambda e: e.start)
    starts = np.array([t.start for t in truth])
    longest = max((t.duration for t in truth), default=0)
    for i, a in enumerate(found):
        lo = np.searchsorted(starts, a.start - longest) if len(truth) else 0
        for j in range(lo, len(truth)):
            b = truth[j]
            if b.start >= a.end:
                break
            inter = min(a.end, b.end) - max(a.start, b.start)
            if inter > 0 and a.side == b.side:
                v = inter / (max(a.end, b.end) - min(a.start, b.start))
                if v >= iou:
                    pairs.append((v, i, j))
    fi, tj = set(), set()
    for v, i, j in sorted(pairs, reverse=True):
        if i not in fi and j not in tj:
            fi.add(i); tj.add(j)
    tp = len(fi)
    se = tp / len(truth) if truth else None
    pp = tp / len(found) if found else None
    f1 = 2 * tp / (len(found) + len(truth)) if found or truth else None
    return dict(found=len(found), truth=len(truth), matched=tp, sensitivity=se, precision=pp, f1=f1)
