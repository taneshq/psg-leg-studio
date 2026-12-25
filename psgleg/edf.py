"""EDF / EDF+C reader that maps the file instead of loading it, so a full night
with 60+ channels opens quickly and uses little memory."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
import os, re
import numpy as np

UV = {"uv": 1.0, "µv": 1.0, "μv": 1.0, "microv": 1.0, "mv": 1e3, "v": 1e6, "nv": 1e-3}
NO_SCALE = "(no scale)"      # unit of a voltage signal whose size in the file cannot be a real voltage
ROLES = ["EEG", "EOG", "Chin EMG", "Leg L", "Leg R", "Leg L+R", "Arm EMG", "ECG", "Airflow",
         "Nasal pressure", "Snore", "Thorax", "Abdomen", "SpO2", "Pulse", "Position", "Other"]


def guess_role(label, dim=""):
    s = re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()
    has = lambda *w: any(re.search(rf"\b{x}\b", s) for x in w)
    if re.search(r"cpap|\bleak|\brip\b", s): return "Other"
    if has("spo2", "sao2", "sat", "osat", "o2sat"): return "SpO2"
    if has("pulse", "pr", "hr", "h r", "heart rate", "pulse rate"): return "Pulse"
    if re.search(r"\b(chin|ment|submental)", s): return "Chin EMG"
    if re.search(r"\b([lr]?leg|[lr]?tib|[lr]?plm|lat|rat|[lr]at|anterior|ta)\w*\b", s) and not has("ref"):
        left = has("l", "left", "sx", "lat", "lleg", "legl", "1", "tibl", "leg1", "plml", "tal") or "left" in s
        right = has("r", "right", "dx", "rat", "rleg", "legr", "2", "tibr", "leg2", "plmr", "tar") or "right" in s
        return "Leg L" if left and not right else "Leg R" if right and not left else "Leg L+R"
    if re.fullmatch(r"dx ?1 dx ?2|tib(ial\w*)? dx", s): return "Leg R"      # Italian: destra, sinistra (CAP Sleep Database)
    if re.fullmatch(r"sx ?1 sx ?2|tib(ial\w*)? sx", s): return "Leg L"
    if re.fullmatch(r"emg ?1 emg ?2", s): return "Chin EMG"
    if s == "emg": return "Chin EMG"          # a single EMG with no place named is the chin (St Vincent's database)
    if has("arm", "fdi", "fds", "edb"): return "Arm EMG"
    if re.search(r"\b(ecg|ekg)", s): return "ECG"
    if re.search(r"\b(eog|loc|roc|e1|e2|(left|right) ?eye)", s): return "EOG"
    if re.search(r"snor|\bmic", s): return "Snore"
    if re.search(r"nasal|\bpress|cannula|ptaf", s): return "Nasal pressure"
    if re.search(r"flow|therm|fluss|termist", s): return "Airflow"
    if re.search(r"tho|torac|chest|ribcage|\brc\b", s): return "Thorax"
    if re.search(r"abd|add+ome", s): return "Abdomen"
    if re.search(r"\bpos|body", s): return "Position"
    if re.search(r"\b(eeg|fp?[z0-9]+|a?f[z0-9]+|c[pz0-9]+|p[oz0-9]+|o[z12]|t[p0-9]+|m[12]|a[12]|[cfo][34z]?[12]?[am][12])\b", s):
        return "EEG"
    return "Other"


@dataclass
class Channel:
    index: int
    label: str
    dim: str
    fs: float
    n: int
    offset: int
    gain: float
    zero: float
    scale: float        # multiplies the physical value (to microvolts for voltages)
    unit: str
    role: str
    low_pass: float = 0.0        # Hz, from the header; 0 when it does not say


class EdfError(Exception):
    pass


class Recording:
    def __init__(self, path):
        self.path = Path(path)
        with open(path, "rb") as f:
            h = f.read(256)
            if len(h) < 256:
                raise EdfError("This file is too short to be an EDF recording.")
            if h[:1] == b"\xff":
                raise EdfError("This is a BDF (24-bit) file. Please export it as EDF or EDF+ first.")
            if h[:8].strip() != b"0":
                raise EdfError("This is not an EDF file.")
            txt = lambda b: b.decode("latin-1").strip()
            try:
                hlen, nrec, self.rec_dur, ns = (int(txt(h[184:192])), int(txt(h[236:244])),
                                                float(txt(h[244:252])), int(txt(h[252:256])))
            except ValueError:
                raise EdfError("The EDF header is damaged and cannot be read.")
            if txt(h[192:236]).startswith("EDF+D"):
                raise EdfError("This EDF+ file has gaps in the recording (EDF+D). Event times would be "
                               "wrong, so please export it as a continuous EDF.")
            if self.rec_dur <= 0 or ns < 1:
                raise EdfError("This EDF file has no signals to show.")
            sh = f.read(256 * ns)
        if len(sh) < 256 * ns:
            raise EdfError("The EDF header is cut short.")
        try:
            self.start = datetime.strptime(txt(h[168:184]), "%d.%m.%y%H.%M.%S")
        except ValueError:
            self.start = datetime(2000, 1, 1)

        def col(at, w):
            return [txt(sh[at * ns + i * w: at * ns + (i + 1) * w]) for i in range(ns)]
        labels, dims = col(0, 16), col(96, 8)
        lows = [re.search(r"LP:\s*([\d.]+)\s*Hz", t, re.I) for t in col(136, 80)]
        pmin, pmax, dmin, dmax = (list(map(float, col(a, 8))) for a in (104, 112, 120, 128))
        nsamp = list(map(int, col(216, 8)))
        total = sum(nsamp)
        have = max(0, os.path.getsize(path) - hlen) // (2 * total)
        self.truncated = nrec > 0 and have < nrec
        self.nrec = min(nrec, have) if nrec > 0 else have
        if self.nrec < 1:
            raise EdfError("This EDF file holds no signal data.")
        self._mm = np.memmap(path, "<i2", "r", hlen, (self.nrec, total))
        self.duration = self.nrec * self.rec_dur
        self.channels, self._ann, off, seen = [], [], 0, {}
        for i in range(ns):
            if labels[i].lower() in ("edf annotations", "bdf annotations"):
                self._ann.append((off, nsamp[i]))
            elif nsamp[i] > 0:
                gain = (pmax[i] - pmin[i]) / ((dmax[i] - dmin[i]) or 1)
                k = UV.get(dims[i].lower())
                role = guess_role(labels[i])
                volt = k is not None and role in ("EEG", "EOG", "Chin EMG", "Leg L", "Leg R", "Leg L+R",
                                                  "Arm EMG", "ECG", "Other")
                lost = volt and abs(pmax[i] - pmin[i]) * k < 5      # full range under 5 µV: an export without calibration
                name = labels[i] or f"Channel {i + 1}"
                seen[name] = seen.get(name, 0) + 1
                if seen[name] > 1:
                    name = f"{name} ({seen[name]})"
                self.channels.append(Channel(i, name, dims[i], nsamp[i] / self.rec_dur, nsamp[i], off,
                                             gain, pmin[i] - dmin[i] * gain, k if volt and not lost else 1.0,
                                             NO_SCALE if lost else "µV" if volt else dims[i], role,
                                             float(lows[i][1]) if lows[i] else 0.0))
            off += nsamp[i]
        self.by_label = {c.label: c for c in self.channels}

    def read(self, label, t0=0.0, t1=None):
        """Returns (time of the first sample, samples as float32)."""
        c = self.by_label[label]
        t1 = self.duration if t1 is None else min(t1, self.duration)
        i0 = max(0, int(np.floor(t0 * c.fs)))
        i1 = min(self.nrec * c.n, int(np.ceil(t1 * c.fs)))
        if i1 <= i0:
            return max(t0, 0.0), np.zeros(0, np.float32)
        r0, r1 = i0 // c.n, (i1 - 1) // c.n + 1
        x = np.asarray(self._mm[r0:r1, c.offset:c.offset + c.n]).reshape(-1)[i0 - r0 * c.n: i1 - r0 * c.n]
        return i0 / c.fs, (x.astype(np.float32) * np.float32(c.gain) + np.float32(c.zero)) * np.float32(c.scale)

    def roles(self, *want):
        return [c for c in self.channels if c.role in want]

    def clock(self, t):
        return (self.start + timedelta(seconds=float(t))).strftime("%H:%M:%S")

    def annotations(self):
        """EDF+ annotations as (onset, duration, text)."""
        out = []
        for off, n in self._ann:
            for r in range(self.nrec):
                raw = self._mm[r, off:off + n].tobytes()
                for tal in raw.split(b"\x00"):
                    p = tal.split(b"\x14")
                    if len(p) < 2:
                        continue
                    on, _, dur = p[0].partition(b"\x15")
                    try:
                        on, dur = float(on), float(dur or 0)
                    except ValueError:
                        continue
                    out += [(on, dur, t.decode("utf-8", "replace").strip()) for t in p[1:] if t.strip()]
        return sorted(out)


def write_deidentified(rec, out):
    """Copies a recording to the open binary file `out` without patient, recording, date or free-text fields.
    The annotation channel is left out, since it can hold typed names. Clock time and signals are unchanged."""
    with open(rec.path, "rb") as f:
        h = f.read(256)
        ns = int(h[252:256])
        sh = f.read(256 * ns)
    keep, at = [c.index for c in rec.channels], 0
    head = b"0".ljust(8) + b"X X X X".ljust(80) + b"Startdate X X X X".ljust(80) + b"01.01.85" + h[176:184]
    head += str(256 * (len(keep) + 1)).encode().ljust(8) + b" " * 44 + str(rec.nrec).encode().ljust(8)
    head += h[244:252] + str(len(keep)).encode().ljust(4)
    for w, blank in ((16, 0), (80, 1), (8, 0), (8, 0), (8, 0), (8, 0), (8, 0), (80, 0), (8, 0), (32, 1)):
        for i in keep:                                      # blank: transducer and reserved text
            head += b" " * w if blank else sh[at * ns + i * w: at * ns + (i + 1) * w]
        at += w
    out.write(head)
    cols = np.concatenate([np.arange(c.offset, c.offset + c.n) for c in rec.channels])
    step = max(1, 8_000_000 // rec._mm.shape[1])
    for r in range(0, rec.nrec, step):
        out.write(np.asarray(rec._mm[r:r + step])[:, cols].tobytes())
        yield min(1.0, (r + step) / rec.nrec)


def write_edf(path, signals, rec_dur=1.0, start=datetime(2026, 1, 1, 22, 0)):
    """signals: list of (label, unit, fs, array). Used for the demo and tests."""
    ns = len(signals)
    nrec = int(min(len(x) / fs for _, _, fs, x in signals) / rec_dur)
    f8 = lambda v: f"{v:.6g}"[:8].ljust(8)
    lim, blocks = [], []
    for _, _, fs, x in signals:
        n = int(round(fs * rec_dur))
        lo, hi = float(f8(float(np.min(x)) - 1e-3)), float(f8(float(np.max(x)) + 1e-3))
        lim.append((lo, hi, n))
        d = np.clip(np.round((np.asarray(x[:n * nrec], np.float64) - lo) / (hi - lo) * 65535 - 32768), -32768, 32767)
        blocks.append(d.astype("<i2").reshape(nrec, n))
    h = "0".ljust(8) + "X X X Demo".ljust(80) + "Startdate X X X Synthetic".ljust(80)
    h += start.strftime("%d.%m.%y%H.%M.%S") + str(256 * (ns + 1)).ljust(8) + " " * 44
    h += str(nrec).ljust(8) + f8(rec_dur) + str(ns).ljust(4)
    for vals, w in (([s[0] for s in signals], 16), ([""] * ns, 80), ([s[1] for s in signals], 8),
                    ([f8(a[0]) for a in lim], 8), ([f8(a[1]) for a in lim], 8), (["-32768"] * ns, 8),
                    (["32767"] * ns, 8), ([""] * ns, 80), ([a[2] for a in lim], 8), ([""] * ns, 32)):
        h += "".join(str(v)[:w].ljust(w) for v in vals)
    with open(path, "wb") as f:
        f.write(h.encode("latin-1"))
        f.write(np.hstack(blocks).tobytes())
