"""The maths a doctor can run on one stretch of one signal: filters, size, spectrum, repeats, lag.

Every function is plain signal processing with its settings stated, so a result can be checked
by hand or in another program. Nothing here changes the scoring.
"""
from __future__ import annotations
import numpy as np
from scipy import signal
from .algorithms import baseline, moving_mean

BANDS = (("Delta", .5, 4), ("Theta", 4, 8), ("Alpha", 8, 12), ("Sigma", 12, 16), ("Beta", 16, 30), ("Gamma", 30, 45))
BREATH = {"Airflow", "Nasal pressure", "Thorax", "Abdomen"}
LEVEL = {"SpO2", "Pulse", "Position"}
SIZE_FS = 4.0
REPEAT = (10.0, 90.0)       # s, the interval range of periodic leg movements


def apply_filter(x, fs, lo=0.0, hi=0.0, notch=0.0):
    """2nd-order Butterworth run forwards and backwards, so nothing shifts in time. 0 = off."""
    if len(x) < 30:
        return x
    x, top = np.asarray(x, np.float64), .45 * fs
    lo, hi = (lo if 0 < lo < top else 0), (hi if 0 < hi < top else 0)
    if lo and hi and lo >= hi:
        raise ValueError("The low cut must be below the high cut.")
    pad = min(len(x) - 1, int(3 * fs))
    if lo or hi:
        kind, w = ("band", [lo, hi]) if lo and hi else ("high", lo) if lo else ("low", hi)
        x = signal.sosfiltfilt(signal.butter(2, w, kind, fs=fs, output="sos"), x, padlen=pad)
    if 0 < notch < top:
        b, a = signal.iirnotch(notch, 30, fs)
        x = signal.filtfilt(b, a, x, padlen=min(len(x) - 1, int(fs)))
    return x


def stretch(rec, label, a, b, lo=0.0, hi=0.0, notch=0.0):
    """(time of first sample, raw, filtered) of [a, b]. Filtered with 10 s on each side, then cut."""
    c = rec.by_label[label]
    t0, x = rec.read(label, max(0, a - 10), b + 10)
    y = apply_filter(x, c.fs, lo, hi, notch)
    i, j = max(0, int(round((a - t0) * c.fs))), int(round((b - t0) * c.fs))
    return t0 + i / c.fs, x[i:j], y[i:j]


def spectrum(x, fs, window=4.0):
    """Welch power density: Hann windows, half overlapping. Returns (Hz, unit²/Hz)."""
    n = min(len(x), int(window * fs))
    return signal.welch(x, fs, "hann", n, n // 2, detrend="constant")


def band_powers(f, p):
    """[(band, lowest Hz, highest Hz, power in unit², share of 0.5-45 Hz)], for bands the signal can hold."""
    out, df = [], f[1] - f[0]
    total = p[(f >= .5) & (f < 45)].sum() * df
    for name, lo, hi in BANDS:
        if hi <= f[-1]:
            v = float(p[(f >= lo) & (f < hi)].sum() * df)
            out.append((name, lo, hi, v, v / total if total > 0 else 0.0))
    return out


def spectrogram(x, fs):
    """Power over time in dB: 2 s Hann windows every 0.25 s. Returns (Hz, s, dB)."""
    n = min(len(x), int(2 * fs))
    f, t, p = signal.spectrogram(x, fs, "hann", n, n - max(1, int(.25 * fs)), detrend="constant")
    return f, t, 10 * np.log10(np.maximum(p, 1e-12))


def envelope(x, fs, smooth=.15):
    """(envelope, resting baseline) as the leg detector sees them: rectified, 0.15 s mean, 30 s 25th percentile."""
    e = moving_mean(np.abs(np.asarray(x, np.float64)), smooth * fs)
    return e, baseline(e, fs)


def size_series(x, fs, role):
    """How large the signal is over time, 4 values a second. Breathing: highest minus lowest in 4 s.
    Oxygen, pulse, position: the value itself. Everything else: RMS in 1 s."""
    n = int(len(x) / fs * SIZE_FS)
    at = (np.arange(n) + .5) / SIZE_FS
    t = np.arange(len(x)) / fs
    if n < 1:
        return at, np.zeros(0)
    if role in LEVEL:
        return at, np.interp(at, t, x)
    w = 4.0 if role in BREATH else 1.0
    out = np.zeros(n)
    cs = np.concatenate(([0.0], np.cumsum(np.square(np.asarray(x, np.float64)))))
    for i, c in enumerate(at):
        a, b = max(0, int((c - w / 2) * fs)), min(len(x), int((c + w / 2) * fs))
        b = max(b, a + 1)
        out[i] = np.ptp(x[a:b]) if role in BREATH else np.sqrt((cs[b] - cs[a]) / (b - a))
    return at, out


def _z(v):
    v = v - v.mean()
    s = v.std()
    return v / s if s > 1e-12 else None


def repeats(v, longest=100.0):
    """Autocorrelation of a size series: does the activity come back at a steady interval?
    Returns (lags, r, best lag, r there); best is the main peak between 10 and 90 s, or None."""
    z = _z(v)
    m = min(int(longest * SIZE_FS), len(v) // 2)
    if z is None or m < 2:
        return np.zeros(0), np.zeros(0), None, None
    r = np.array([np.mean(z[k:] * z[:len(z) - k]) for k in range(m + 1)])
    lags = np.arange(m + 1) / SIZE_FS
    pk = [k for k in signal.find_peaks(r)[0] if REPEAT[0] <= lags[k] <= REPEAT[1]]
    # the shortest interval that is nearly as strong as the strongest: later peaks are multiples of it
    k = next(k for k in pk if r[k] >= .8 * max(r[j] for j in pk) or r[k] == max(r[j] for j in pk)) if pk else None
    return lags, r, None if k is None else float(lags[k]), None if k is None else float(r[k])


def change(v, over=2.0):
    """How much a size series rises (+) or falls (-) across 2 s, centred. For slow signals such as airflow and oxygen,
    the moment of change says more than the level: airflow is high for a long time after an apnea ends."""
    k = int(over * SIZE_FS / 2)
    p = np.pad(v, k, mode="edge")
    return p[2 * k:] - p[:-2 * k]


def lag(a, b, longest=45.0):
    """Cross-correlation of two series. Positive lag: b follows a. Returns (lags, r, lag, r there). With a steady
    rhythm the relation comes back every cycle, so this takes the peak closest to 0 that reaches 80 % of the strongest.
    A negative r counts too: b falls when a grows."""
    n = min(len(a), len(b))
    za, zb = _z(a[:n]), _z(b[:n])
    m = min(int(longest * SIZE_FS), n // 3)
    if za is None or zb is None or m < 2:
        return np.zeros(0), np.zeros(0), None, None
    ks = np.arange(-m, m + 1)
    r = np.array([np.mean(za[max(0, -k):n - max(0, k)] * zb[max(0, k):n - max(0, -k)]) for k in ks])
    q = np.abs(r)
    pk = [k for k in signal.find_peaks(q)[0] if q[k] >= .8 * q.max()] or [int(np.argmax(q))]
    k = min(pk, key=lambda k: abs(ks[k]))
    return ks / SIZE_FS, r, float(ks[k] / SIZE_FS), float(r[k])


def measure(x, fs, window=4.0):
    """Basic numbers of a stretch."""
    if len(x) < 2:
        return {}
    d = dict(rms=float(np.std(x)), p2p=float(np.ptp(x)), median=float(np.median(x)), low=float(np.min(x)), high=float(np.max(x)))
    if len(x) >= 2 * fs and d["p2p"] > 0:
        f, p = spectrum(x, fs, window)
        ok = f > 0
        d["peak_hz"] = float(f[ok][np.argmax(p[ok])])
    return d
