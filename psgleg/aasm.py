"""Sleep stages by the AASM adult rules, with every criterion checked in the open.

The stager first finds what a scorer looks for in the trace, each with its place in time:
  alpha rhythm        8-13 Hz over the back of the head
  sleep spindles      11-16 Hz, 0.5 s or longer
  K-complexes         a sharp negative wave and a positive one, 0.5 s or longer, standing out from the background
  slow waves          0.5-2 Hz, more than 75 µV from peak to peak, over the front of the head
  rapid eye movements sharp deflections, the first one faster than 0.5 s
  chin tone           against the relaxed level of this night
Then it goes through the epochs in order, since N2 and REM continue from one epoch into the next.
criteria() returns, for any epoch, every rule of every stage with what was measured and whether it is met.

The rules (what counts for which stage) follow the AASM manual. How a wave is recognised in a digital signal is not
defined there: those limits are design choices. Not a validated scorer.
"""
from __future__ import annotations
import re
import numpy as np
from scipy import ndimage, signal
from .algorithms import Param, band, fill_gaps, moving_mean, runs
from .edf import NO_SCALE
from .epochs import EPOCH
from .staging import BANDS, Staging, need_scale, pick_eeg, to_ear

FS = 100
STAGES = ("W", "N1", "N2", "N3", "R")
NAMES = {"alpha": "Alpha rhythm", "spindle": "Sleep spindle", "k": "K-complex", "slow": "Slow wave", "rem": "Rapid eye movement"}


def pick(rec, *patterns, ear=False):
    """First EEG lead whose name fits one of the patterns, in their order; any EEG otherwise. ear: when some leads were
    recorded against an ear or mastoid, choose among those (wave size matters)."""
    eeg = [c for c in rec.roles("EEG") if c.fs >= 64]
    eeg = [c for c in eeg if ear and to_ear(c)] or eeg
    for p in patterns:
        for c in eeg:
            if re.search(p, c.label.lower()):
                return c
    return (pick_eeg(rec, 1) or [None])[0]


def read100(rec, c):
    """The whole night at 100 Hz."""
    x = rec.read(c.label)[1].astype(np.float64)
    if c.fs == FS:
        return x
    n = int(rec.duration * FS)
    if c.fs > FS:
        x = signal.sosfiltfilt(signal.butter(4, 40, "low", fs=c.fs, output="sos"), x)
    return np.interp(np.arange(n) / FS, np.arange(len(x)) / c.fs, x)


def half_waves(x):
    """Full waves of a filtered signal: (start, lowest point, end, peak to peak) as arrays, from one downward zero crossing
    to the next."""
    z = np.flatnonzero((x[:-1] > 0) & (x[1:] <= 0)) + 1
    if len(z) < 3:
        return (np.zeros(0, int),) * 2 + (np.zeros(0),) * 2
    a, b = z[:-1], z[1:]
    lo, hi = np.minimum.reduceat(x, z)[:-1], np.maximum.reduceat(x, z)[:-1]
    return a, b, hi - lo, -lo


def find_slow(x, uv):
    y = band(x, FS, .4, 2.5, 2)
    a, b, pp, neg = half_waves(y)
    d = (b - a) / FS
    ok = (d >= .5) & (d <= 2) & (pp >= uv)
    return np.column_stack([a, b])[ok] / FS


def find_k(x, uv):
    """Large single waves: 75 µV or more, at least twice the background around, no other such wave within 1.5 s."""
    y = band(x, FS, .5, 4, 2)
    a, b, pp, neg = half_waves(y)
    d = (b - a) / FS
    back = np.sqrt(moving_mean(np.square(y), 10 * FS))
    ok = np.flatnonzero((d >= .5) & (d <= 1.6) & (pp >= uv) & (neg >= .4 * pp) & (pp >= 5 * back[np.minimum(a, len(y) - 1)]))
    big = np.flatnonzero((pp >= .7 * uv) & (d >= .4))
    out = []
    for i in ok:
        j = big[(big != i)]
        k = np.searchsorted(j, i)
        near = [q for q in j[max(0, k - 1):k + 1] if max(a[q] - b[i], a[i] - b[q]) / FS < 1.0]
        if not near:
            out.append((a[i] / FS, b[i] / FS))
    return np.array(out).reshape(-1, 2)


def find_spindles(x, k):
    s = np.sqrt(moving_mean(np.square(band(x, FS, 11, 16)), .3 * FS))
    al = np.sqrt(moving_mean(np.square(band(x, FS, 7.5, 10.5)), .5 * FS))
    fast = np.sqrt(moving_mean(np.square(band(x, FS, 20, 35)), .5 * FS))
    small = s[:len(s) // 25 * 25].reshape(-1, 25).mean(1)
    base = np.interp(np.arange(len(s)), np.arange(len(small)) * 25 + 12, ndimage.percentile_filter(small, 50, 4 * 60))
    on = (s >= k * base) & (s >= 1.2 * al) & (s >= 2.0 * fast) & (s >= 3)
    r = np.array([q for q in fill_gaps(runs(on), int(.1 * FS)) if .5 <= (q[1] - q[0]) / FS <= 3]).reshape(-1, 2)
    return r / FS


def find_rem(rec, uv):
    """Rapid eye movements. With two eye channels their difference is used: the eyes move opposite ways there, while EEG
    waves reach both alike and cancel. Returns (spans, channel) or (None, '')."""
    ch = [c for c in rec.roles("EOG") if c.fs >= 40 and c.unit != NO_SCALE]
    if not ch:
        return None, ""
    x = read100(rec, ch[0])
    if len(ch) > 1:
        x = (x - read100(rec, ch[1])) / 2
    y = band(x, FS, .3, 8, 2)
    w = int(.25 * FS)
    jump = np.abs(y[w:] - y[:-w])
    pk, _ = signal.find_peaks(jump, height=uv, distance=int(.4 * FS))
    return np.column_stack([pk, pk + w]) / FS, ch[0].label


def chin_level(rec, n_ep):
    """Chin tone per epoch as a multiple of this night's relaxed level (its 5th percentile), or None."""
    ch = rec.roles("Chin EMG")
    if not ch:
        return None
    c = ch[0]
    x = rec.read(c.label)[1].astype(np.float64)
    x = np.abs(band(x, c.fs, 10, 100)) if c.fs >= 40 else np.abs(x)       # slower channels already hold the level
    k = int(round(EPOCH * c.fs))
    v = np.array([np.median(x[i * k:(i + 1) * k]) if len(x[i * k:(i + 1) * k]) else np.nan for i in range(n_ep)])
    v = np.where(np.isfinite(v), v, np.nanmedian(v))
    return v / max(float(np.percentile(v[v > 0], 5)) if (v > 0).any() else 1.0, 1e-9)


def share(spans, n_ep):
    """Seconds of each epoch covered by the spans, as a share of 30 s."""
    out = np.zeros(n_ep)
    for a, b in spans:
        for e in range(int(a // EPOCH), min(n_ep - 1, int(b // EPOCH)) + 1):
            out[e] += max(0.0, min(b, (e + 1) * EPOCH) - max(a, e * EPOCH))
    return out / EPOCH


PARAMS = [Param("alpha", "Alpha rhythm for wake: more than", 50, 20, 90, 5, "%"),
          Param("alpha_rel", "Alpha share of a second's power", 40, 15, 80, 5, "%"),
          Param("sw", "Slow waves for N3: at least", 20, 5, 50, 1, "%"),
          Param("uv", "Slow wave and K-complex size", 75, 30, 150, 5, "µV"),
          Param("spindle", "Spindle above its background", 2.2, 1.3, 5, .1, "x"),
          Param("rem_uv", "Rapid eye movement size", 50, 15, 200, 5, "µV"),
          Param("tone", "Low chin tone: up to, of relaxed level", 2.2, 1, 5, .1, "x")]


class AasmStager:
    id, name, kind = "stage_aasm", "Sleep stages: AASM rules, explained", "STAGE"
    about = ("Finds alpha rhythm, spindles, K-complexes, slow waves, rapid eye movements and chin tone, then applies the AASM "
             "rules epoch by epoch. The Why stage tab shows each rule for each stage. Not validated.")
    params = PARAMS

    def run(self, rec, p, progress=lambda f: None) -> Staging:
        feats, marks, leads = measure(rec, p, progress)
        stages, reasons, conf = decide(feats, p)
        progress(1)
        return Staging(self.id, self.name, stages, reasons, conf, feats, dict(p), marks, leads)


def measure(rec, p, progress=lambda f: None):
    n_ep = int(np.ceil(rec.duration / EPOCH))
    front, mid, back = pick(rec, r"\bf[34]([am][12])?\b", r"\bfp?z\b", r"\bf", ear=True), pick(rec, r"\bc[34]", r"\bcz", ear=True), pick(rec, r"\bo[12]\b", r"\boz\b", r"\bp")
    if front is None:
        raise ValueError("No EEG channel sampled at 64 Hz or more is set. Set the role EEG in the Signals panel.")
    need_scale(rec.roles("EEG"))
    sig = {}
    for c in (front, mid, back):
        if c.label not in sig:
            sig[c.label] = read100(rec, c)
    progress(.3)
    f, m, b = (sig[c.label] for c in (front, mid, back))
    slow, kc, sp = find_slow(f, p["uv"]), find_k(m, p["uv"]), find_spindles(m, p["spindle"])
    progress(.55)
    # alpha rhythm, second by second
    pw = lambda x, lo, hi: moving_mean(np.square(band(x, FS, lo, hi)), FS)[FS // 2::FS]
    al = pw(b, 8, 13) / np.maximum(pw(b, 1, 30), 1e-9) >= p["alpha_rel"] / 100
    alpha = np.array(fill_gaps(runs(al), 1), float).reshape(-1, 2)
    alpha = alpha[(alpha[:, 1] - alpha[:, 0]) >= 2] if len(alpha) else alpha
    progress(.7)
    rem, eye = find_rem(rec, p["rem_uv"]); progress(.8)
    chin = chin_level(rec, n_ep); progress(.9)
    # band powers for the numbers shown next to the rules
    k = int(EPOCH * FS)
    y = np.zeros(n_ep * k); y[:min(len(m), len(y))] = m[:len(y)]
    fr, pp = signal.welch(y.reshape(n_ep, k), FS, nperseg=2 * FS, axis=1)
    tot = pp[:, (fr >= .5) & (fr < 30)].sum(1) + 1e-12
    rel = {q: pp[:, (fr >= lo) & (fr < hi)].sum(1) / tot for q, (lo, hi) in BANDS.items()}
    fast = np.log10(pp[:, (fr >= 16) & (fr < 30)].mean(1) + 1e-9)
    sh_slow, sh_alpha = share(slow, n_ep), share(alpha, n_ep)
    size = np.sqrt(np.mean(np.square(band(m, FS, .5, 30, 2)[:len(m) // k * k].reshape(-1, k)), 1)) if len(m) >= k else np.zeros(0)
    halves = lambda s: np.histogram(s[:, 0], np.arange(2 * n_ep + 1) * EPOCH / 2)[0].reshape(n_ep, 2) if len(s) else np.zeros((n_ep, 2), int)
    hs, hk, hr = halves(sp), halves(kc), None if rem is None else halves(rem)
    feats = []
    for i in range(n_ep):
        d = {q: round(float(rel[q][i]), 3) for q in BANDS}
        d.update(slow_waves=round(float(sh_slow[i]), 3), alpha_rhythm=round(float(sh_alpha[i]), 3),
                 spindles=[int(v) for v in hs[i]], k=[int(v) for v in hk[i]], rem=None if hr is None else int(hr[i].sum()),
                 chin=None if chin is None else round(float(chin[i]), 2), fast=round(float(fast[i]), 2),
                 size=round(float(size[i]), 1) if i < len(size) else None)
        feats.append(d)
    lead = {"alpha": back.label, "spindle": mid.label, "k": mid.label, "slow": front.label, "rem": eye}
    marks = [[n, round(float(a), 2), round(float(z), 2)] for n, s in (("alpha", alpha), ("spindle", sp), ("k", kc), ("slow", slow),
             ("rem", rem if rem is not None else np.zeros((0, 2)))) for a, z in s]
    return feats, sorted(marks, key=lambda q: q[1]), lead


# --- deciding -------------------------------------------------------------------------------------------------
def fast_reference(feats):
    """Fast EEG (16-30 Hz) of this night's sleep: the median over epochs with a spindle, or over all if there are few."""
    v = [f["fast"] for f in feats if sum(f["spindles"])]
    return float(np.median(v if len(v) >= 10 else [f["fast"] for f in feats])) if feats else 0.0


def context(feats, p):
    """Adds to every epoch what depends on its neighbours and on the night: N2 signs and fast EEG against sleep."""
    ref, prev = fast_reference(feats), None
    tones = [f["chin"] for f in feats if f["chin"] is not None]
    # muscle tone always changes over a night; a channel that hardly does is not recording it
    flat = bool(tones and np.percentile(tones, 90) < CHIN_RANGE * max(np.percentile(tones, 5), 1e-9))
    for f in feats:
        f["fast_x"] = round(10 ** (f["fast"] - ref), 2)
        s = [f"{n} in the {w}" for k, n in (("k", "K-complex"), ("spindles", "spindle"))
             for w, on in (("first half", f[k][0]), ("last half of the epoch before", prev and prev[k][1])) if on]
        f["n2_signs"] = s
        f["chin_flat"] = flat
        f["low_tone"] = None if f["chin"] is None or flat else f["chin"] <= p["tone"]
        f["eyes_awake"] = bool(f["rem"] is not None and f["rem"] >= EYES_WAKE and f["low_tone"] is not True and f["fast_x"] >= FAST_WAKE)
        f["alert"] = bool(f["fast_x"] >= FAST_WAKE and f["low_tone"] is not True)
        prev = f
    return feats


EYES_WAKE, FAST_WAKE, REMS = 6, 2.0, 2       # eye movements in 30 s, times the sleeping level, eye movements in 30 s
CHIN_RANGE, REMS_ALONE = 2.0, 3              # least change of chin tone over a night, eye movements needed without a chin signal


def decide(feats, p):
    """(stages, reasons, confidence). The first rule that fits decides, in the order below."""
    context(feats, p)
    out, why, prev = [], [], "W"
    for f in feats:
        sw, al = f["slow_waves"] * 100, f["alpha_rhythm"] * 100
        if al > p["alpha"]:
            st, t = "W", f"Alpha rhythm in {al:.0f}% of the epoch (wake: more than {p['alpha']:.0f}%)."
        elif f["eyes_awake"]:
            st, t = "W", f"{f['rem']} rapid eye movements or blinks with chin tone that is not relaxed and fast EEG {f['fast_x']:.1f}x the sleeping level."
        elif sw >= p["sw"]:
            st, t = "N3", f"Slow waves over {p['uv']:.0f} µV fill {sw:.0f}% of the epoch (N3: at least {p['sw']:.0f}%)."
        elif f["n2_signs"]:
            st, t = "N2", f"{f['n2_signs'][0].capitalize()}, and slow waves in only {sw:.0f}% of the epoch."
        elif f["low_tone"] and f["rem"] is not None and f["rem"] >= REMS:
            st, t = "R", f"{f['rem']} rapid eye movements with relaxed chin muscles ({f['chin']:.1f}x the night's lowest level), no spindle or K-complex."
        elif f["low_tone"] is None and f["rem"] is not None and f["rem"] >= REMS_ALONE and not f["alert"]:
            st, t = "R", f"{f['rem']} rapid eye movements, no spindle or K-complex, no waking EEG. Chin tone cannot be checked, so this is less sure."
        elif prev == "R" and f["low_tone"] is None and not f["alert"]:
            st, t = "R", "REM goes on: no spindle, K-complex or waking EEG. Chin tone cannot be checked, so this is less sure."
        elif prev == "R" and f["low_tone"]:
            st, t = "R", "REM goes on: chin muscles still relaxed, no spindle or K-complex."
        elif prev == "W" and f["alert"]:
            st, t = "W", f"Wake goes on: fast EEG {f['fast_x']:.1f}x the sleeping level and chin tone not relaxed, no sign of sleep."
        elif prev in ("N2", "N3") and not f["alert"]:
            st, t = "N2", "N2 goes on: no arousal, and no sign of another stage."
        else:
            st, t = "N1", "No alpha rhythm for most of the epoch, and no spindle, K-complex, slow waves or REM signs."
        out.append(st); why.append(t); prev = st
    # AASM: epochs just before REM with the same relaxed chin and no spindle or K-complex are REM as well
    for i in range(len(out) - 2, -1, -1):
        f = feats[i]
        if out[i + 1] == "R" and out[i] in ("N1", "N2") and f["low_tone"] and not f["n2_signs"]:
            out[i], why[i] = "R", "Runs straight into REM with the same relaxed chin muscles, no spindle or K-complex."
    return out, why, [confidence(s, f, p) for s, f in zip(out, feats)]


def confidence(st, f, p):
    """How far the deciding measurement is from its limit: 0.5 at the limit, up to 1. Not a probability."""
    far = lambda v, lim: float(min(1.0, .5 + abs(v - lim) / (2 * max(lim, 1e-6))))
    if st == "W":
        c = far(f["alpha_rhythm"] * 100, p["alpha"]) if f["alpha_rhythm"] * 100 > p["alpha"] else far(f["fast_x"], FAST_WAKE)
    elif st == "N3":
        c = far(f["slow_waves"] * 100, p["sw"])
    elif st == "N2":
        c = min(1.0, .6 + .15 * (sum(f["spindles"]) + sum(f["k"]))) if f["n2_signs"] else .5
    elif st == "R":
        c = .4 if f["low_tone"] is None else far(f["chin"], p["tone"]) if (f["rem"] or 0) >= REMS else .5
    else:
        c = .4
    return round(c, 2)


# --- explaining -----------------------------------------------------------------------------------------------
def criteria(feats, i, stages, p):
    """{stage: [(met, rule, measured)]} for epoch i. met is True, False, or None where the signal is missing.
    A rule that starts with 'or' is another way to the same stage."""
    f, prev = feats[i], stages[i - 1] if i else "W"
    sw, al, chin, rem = f["slow_waves"] * 100, f["alpha_rhythm"] * 100, f["chin"], f["rem"]
    tone = "no chin signal" if chin is None else "the chin signal hardly changes all night, so it is not usable" if f["chin_flat"] else f"{chin:.1f}x the night's lowest level (limit {p['tone']:.1f}x)"
    eyes = "no eye signal" if rem is None else f"{rem} in this epoch"
    signs = "; ".join(f["n2_signs"]) or "none"
    return {
        "W": [(al > p["alpha"], f"Alpha rhythm in more than {p['alpha']:.0f}% of the epoch", f"{al:.0f}%"),
              (None if rem is None else f["eyes_awake"], "or: eye movements or blinks, chin not relaxed, fast EEG",
               f"eyes {eyes}, chin {tone}, fast EEG {f['fast_x']:.1f}x the sleeping level (needs {EYES_WAKE} and {FAST_WAKE:.0f}x)"),
              (prev == "W" and f["alert"] and not f["n2_signs"], "or: was awake before, and nothing shows sleep yet",
               f"epoch before: {prev}, fast EEG {f['fast_x']:.1f}x")],
        "N1": [(al <= p["alpha"], f"Alpha rhythm in {p['alpha']:.0f}% of the epoch or less", f"{al:.0f}%"),
               (not f["n2_signs"], "No K-complex or spindle that starts N2", signs),
               (sw < p["sw"], f"Slow waves below {p['sw']:.0f}%", f"{sw:.0f}%"),
               (prev in ("W", "N1") or f["alert"], "Comes from wake or N1, or after an arousal", f"epoch before: {prev}")],
        "N2": [(bool(f["n2_signs"]), "K-complex or spindle in the first half, or in the last half of the epoch before", signs),
               (prev in ("N2", "N3") and not f["alert"], "or: N2 or N3 before, and no arousal since", f"epoch before: {prev}"),
               (sw < p["sw"], f"Slow waves below {p['sw']:.0f}%", f"{sw:.0f}%")],
        "N3": [(sw >= p["sw"], f"Slow waves (0.5 to 2 Hz, over {p['uv']:.0f} µV) in {p['sw']:.0f}% of the epoch or more", f"{sw:.0f}% = {sw * .3:.0f} s")],
        "R": [(f["low_tone"], "Chin muscles relaxed", tone),
              (None if rem is None else rem >= (REMS_ALONE if f["low_tone"] is None else REMS), "Rapid eye movements", f"{eyes} (needs {REMS_ALONE if f['low_tone'] is None else REMS})"),
              (prev == "R" or (i + 1 < len(stages) and stages[i + 1] == "R"), "or: REM right before or after, nothing against it",
               f"before: {prev}, after: {stages[i + 1] if i + 1 < len(stages) else '-'}"),
              (not f["n2_signs"], "No K-complex or spindle", signs)]}


def why_not(crit, stage):
    """One line on what speaks against a stage the rules did not choose."""
    miss = [r for ok, r, _ in crit[stage] if ok is False and not r.startswith("or:")]
    gone = [r for ok, r, _ in crit[stage] if ok is None and not r.startswith("or:")]
    if any(m.startswith("No K-complex") for m in miss):
        return "A K-complex or spindle was found, which speaks for N2."
    if miss:
        return "Not met: " + "; ".join(m[0].lower() + m[1:] if not m.startswith(("K-", "N", "REM")) else m for m in miss) + "."
    if gone:
        return "Cannot be checked: the signal is missing."
    return "Its rules fit too, but a rule that comes first decided."


def marks_in(st, a, b):
    """The waves found between a and b: [(kind, start, end, signal)]."""
    return [(k, s, e, st.leads.get(k, "")) for k, s, e in st.marks if e > a and s < b]
