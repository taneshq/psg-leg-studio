"""Makes a synthetic 64-channel recording so the app can be tried without patient data."""
from __future__ import annotations
from pathlib import Path
import numpy as np
from scipy import signal
from .edf import write_edf
from .events import Event

MIN = 40
DEMO_VERSION = 2            # 2: eye movements and chin tone follow the sleep stage
CHIN_TONE = {"W": 1.6, "N1": 1.0, "N2": .9, "N3": .9, "R": .3}     # REM atonia
SACCADES = {"W": .3, "R": 1.0}                                     # eye movements per second


def eye_movements(stage_per_second, g, fs=200):
    """Sharp conjugate eye movements in REM and wake: added to E1, subtracted from E2."""
    x = np.zeros(len(stage_per_second) * fs)
    shape = np.concatenate([np.linspace(0, 1, int(.08 * fs)), np.exp(-np.arange(int(.5 * fs)) / (.15 * fs))])
    for sec, s in enumerate(stage_per_second):
        for _ in range(g.poisson(SACCADES.get(s, 0))):
            i = sec * fs + g.integers(0, fs)
            seg = x[i:i + len(shape)]
            seg += g.choice((-1, 1)) * g.uniform(60, 120) * shape[:len(seg)]
    return x


def make_demo(path, minutes=MIN, seed=7):
    """Writes the EDF and returns (reference events, sleep stages)."""
    g = np.random.default_rng(seed)
    T = minutes * 60
    ev, t = [], 0.0
    stages = (["W"] * 6 + ["N1"] * 4 + ["N2"] * 24 + ["N3"] * 16 + ["N2"] * 12 + ["R"] * 12 + ["W"] * 2 + ["N2"] * 99)
    stages = stages[:T // 30]
    legs = {"L": np.zeros(T * 256), "R": np.zeros(T * 256)}

    def burst(side, s, d, amp):
        i, n = int(s * 256), int(d * 256)
        env = np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / 20)
        legs[side][i:i + n] += env * amp * g.standard_normal(n)
        ev.append(Event("LM", s, s + d, f"Leg {side}", side, "manual", "demo"))

    # periodic series, then a stretch of obstructive events with movements at their end
    for k, t in enumerate(np.cumsum(g.normal(24, 2.5, 26)) + 330):
        d = g.uniform(1, 3)
        side = "LR"[k % 2]
        burst(side, t, d, g.uniform(35, 80))
        if k % 3 == 0:
            burst("LR"[1 - k % 2], t + .3, d, 45)
        if k % 4 == 0:
            ev.append(Event("AROUSAL", t + .2, t + 5, "EEG C4-M1", "", "manual", "demo"))
    for k, t in enumerate(np.arange(1260, 1860, 46)):
        d = 16 + 4 * (k % 3)
        typ = ("OA", "OA", "HYP", "CA")[k % 4]
        ev.append(Event(typ, t, t + d, "Airflow", "", "manual", "demo"))
        ev.append(Event("DESAT", t + 14, t + d + 16, "SpO2", "", "manual", "demo"))
        ev.append(Event("AROUSAL", t + d - .5, t + d + 5, "EEG C4-M1", "", "manual", "demo"))
        if k % 4 != 3:
            burst("L", t + d + 1.5, 2.2, 60)
    burst("R", 2000, 12, 40)      # too long to be a CLM

    def noise(fs, lo, hi, amp):
        x = signal.sosfilt(signal.butter(2, [lo, min(hi, .45 * fs)], "band", fs=fs, output="sos"),
                           g.standard_normal(T * fs))
        return x / x.std() * amp
    st = np.repeat(stages, 30)

    def eeg(fs=200):
        amp = {"W": (6, 14), "N1": (12, 7), "N2": (22, 4), "N3": (45, 3), "R": (10, 6)}
        slow = np.repeat([amp[s][0] for s in st], fs)
        fast = np.repeat([amp[s][1] for s in st], fs).astype(float)
        for e in ev:
            if e.type == "AROUSAL":
                fast[int(e.start * fs):int(e.end * fs)] = 24
        return noise(fs, .5, 4, 1) * slow + noise(fs, 8, 20, 1) * fast + noise(fs, .5, 40, 3)

    tt = np.arange(T * 32) / 32
    phase = 2 * np.pi * np.cumsum(.25 + .01 * np.sin(tt / 40)) / 32
    flow, eff = np.ones(T * 32), np.ones(T * 32)
    spo2, hr = np.full(T, 96.0), 62 + 2 * np.sin(np.arange(T) / 50)
    for e in ev:
        a, b = int(e.start * 32), int(e.end * 32)
        if e.type in ("OA", "CA"):
            flow[a:b] = .03
        if e.type == "HYP":
            flow[a:b] = .45
        if e.type == "CA":
            eff[a:b] = .04
        if e.type == "DESAT":
            i, j = int(e.start), int(e.end)
            spo2[i:j] -= 6 * np.sin(np.linspace(0, np.pi, j - i))
        if e.type in ("AROUSAL", "LM"):
            i = int(e.start)
            hr[i:i + 8] += 9 * np.exp(-np.arange(len(hr[i:i + 8])) / 4)
    breath = np.sin(phase)
    sigs = []
    refs = ["F3-M2", "F4-M1", "C3-M2", "C4-M1", "O1-M2", "O2-M1", "Fp1-M2", "Fp2-M1", "F7-M2", "F8-M1",
            "T3-M2", "T4-M1", "T5-M2", "T6-M1", "P3-M2", "P4-M1", "Fz-M1", "Cz-M1", "Pz-M1", "Oz-M1",
            "AF3-M2", "AF4-M1", "FC3-M2", "FC4-M1", "CP3-M2", "CP4-M1", "PO3-M2", "PO4-M1"]
    sigs += [(f"EEG {r}", "uV", 200, eeg()) for r in refs]
    eye = eye_movements(st, np.random.default_rng(seed + 1))    # own generator: the other signals stay as before
    sigs += [(n, "uV", 200, noise(200, .3, 8, 15) + k * eye) for n, k in (("EOG E1-M2", 1), ("EOG E2-M1", -1))]
    tone = np.repeat([CHIN_TONE[s] for s in st], 256)
    sigs += [(n, "uV", 256, noise(256, 10, 100, 5) * tone) for n in ("Chin 1-2", "Chin 1-3", "Chin 2-3")]
    sigs += [(f"Leg {s}", "uV", 256, noise(256, 10, 100, 1.2) + signal.sosfiltfilt(
        signal.butter(2, [15, 95], "band", fs=256, output="sos"), legs[s])) for s in "LR"]
    sigs += [(f"Arm {m} {s}", "uV", 256, noise(256, 10, 100, 2)) for m in ("FDS", "EDB") for s in "LR"]
    beat = np.cumsum(np.repeat(hr, 200) / 60 / 200) % 1
    ecg = np.exp(-((beat - .3) / .012) ** 2) + .15 * np.exp(-((beat - .55) / .04) ** 2)
    sigs += [("ECG I", "mV", 200, ecg), ("ECG II", "mV", 200, ecg * 1.2)]
    wob = lambda a: a * g.standard_normal(T * 32)
    sigs += [("Airflow", "a.u.", 32, breath * flow + wob(.01)),
             ("Nasal Pressure", "cmH2O", 32, np.sign(breath) * np.sqrt(np.abs(breath)) * flow + wob(.01)),
             ("Snore", "a.u.", 256, noise(256, 40, 110, .3) * (1 + np.repeat(breath * flow, 8).clip(0))),
             ("Thorax", "a.u.", 32, breath * eff + wob(.01)),
             ("Abdomen", "a.u.", 32, np.sin(phase + .4) * eff + wob(.01)),
             ("SpO2", "%", 1, np.round(spo2)), ("Pulse", "bpm", 1, hr),
             ("Position", "", 1, np.repeat([1, 2], T // 2).astype(float))]
    extra = ["Pleth", "PTT", "CPAP Pressure", "Leak", "etCO2", "TcCO2", "RIP Sum", "RIP Flow", "Light", "Activity",
             "Temp Skin", "Temp Core", "Body X", "Body Y", "Body Z"]
    sigs += [(n, "a.u.", 32, np.interp(tt, np.arange(T), hr - 60) * .05 + breath * .5 + wob(.05)) for n in extra]
    write_edf(path, sigs[:64])
    return sorted(ev, key=lambda e: e.start), stages


def ensure_demo(folder: Path):
    import json
    folder.mkdir(parents=True, exist_ok=True)
    edf, ref = folder / "Demo 64 channels.edf", folder / "Demo reference.json"
    d = json.loads(ref.read_text()) if ref.exists() and edf.exists() else {}
    if d.get("version") != DEMO_VERSION:        # remake when the demo's signals change
        ev, st = make_demo(edf)
        d = {"version": DEMO_VERSION, "events": [e.to_dict() for e in ev], "stages": st}
        ref.write_text(json.dumps(d))
        old = edf.with_suffix(".psgleg.json")      # scoring of the old demo: kept aside, not deleted
        if old.exists():
            old.replace(old.with_name("Demo 64 channels (old demo).psgleg.json"))
    return edf, [Event.from_dict(e) for e in d["events"]], d["stages"]
