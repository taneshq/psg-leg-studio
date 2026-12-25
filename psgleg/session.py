"""One recording and its scoring: undo/redo, audit trail, saving, importing, versions."""
from __future__ import annotations
import csv, json, math, os, re
from datetime import datetime, timezone
from pathlib import Path
from .qt import QtCore, QtGui, Signal
from .edf import Recording
from .events import Event, TYPES, STAGES
from .epochs import EPOCH, clean_labels
from .staging import Staging
from . import __version__, casefile, rules, versions

FORMAT_VERSION = 3      # 2: epoch labels and notes, algorithm stages, AI notes, report summary. 3: leg causes, case, algorithm settings


class _Events(QtGui.QUndoCommand):
    def __init__(self, s, text, remove, add):
        super().__init__(text)
        self.s, self.remove, self.add = s, list(remove), list(add)

    def _swap(self, out, into, word):
        for e in out:
            self.s.events.pop(e.id, None)
        for e in into:
            self.s.events[e.id] = e
        self.s.touched(word + self.text(), out, into)

    def redo(self): self._swap(self.remove, self.add, "")
    def undo(self): self._swap(self.add, self.remove, "Undo: ")


class _Stages(QtGui.QUndoCommand):
    def __init__(self, s, text, changes):
        super().__init__(text)
        self.s, self.new = s, dict(changes)
        self.old = {i: s.stages[i] for i in self.new}

    def _set(self, d, word):
        for i, v in d.items():
            self.s.stages[i] = v
        self.s.touched(word + self.text(), stages=d if len(d) < 5 else {"epochs": len(d)})

    def redo(self): self._set(self.new, "")
    def undo(self): self._set(self.old, "Undo: ")


class _EpochMeta(QtGui.QUndoCommand):
    """Labels or note of one epoch. attr is "epoch_labels" or "epoch_notes"."""
    def __init__(self, s, text, attr, i, value):
        super().__init__(text)
        self.s, self.attr, self.i, self.new = s, attr, i, value
        self.old = getattr(s, attr).get(i)

    def _set(self, v, word):
        d = getattr(self.s, self.attr)
        if v:
            d[self.i] = v
        else:
            d.pop(self.i, None)
        self.s.touched(word + self.text(), epoch=self.i + 1)

    def redo(self): self._set(self.new, "")
    def undo(self): self._set(self.old, "Undo: ")


class _Case(QtGui.QUndoCommand):
    """The doctor's conclusion about the case."""
    def __init__(self, s, value):
        super().__init__("Case conclusion")
        self.s, self.new, self.old = s, value, dict(s.case)

    def _set(self, v, word):
        self.s.case = dict(v)
        self.s.touched(word + self.text(), case={k: x for k, x in v.items() if k != "id"})

    def redo(self): self._set(self.new, "")
    def undo(self): self._set(self.old, "Undo: ")


class _Restore(QtGui.QUndoCommand):
    """Replace the whole scoring with a snapshot (restoring a version)."""
    def __init__(self, s, text, state):
        super().__init__(text)
        self.s, self.new, self.old = s, state, s.snapshot()

    def redo(self): self.s.apply_snapshot(self.new, self.text())
    def undo(self): self.s.apply_snapshot(self.old, "Undo: " + self.text())


class Session(QtCore.QObject):
    changed = Signal()

    def __init__(self, path, reviewer=""):
        super().__init__()
        self.rec = Recording(path)
        self.reviewer = reviewer
        self.events: dict[str, Event] = {}
        self.stages = ["?"] * math.ceil(self.rec.duration / EPOCH)
        self.epoch_labels: dict[int, list[str]] = {}
        self.epoch_notes: dict[int, str] = {}
        self.algo_stages: dict[str, Staging] = {}     # kept apart from the doctor's stages
        self.ai_notes: list[dict] = []
        self.report_summary = ""                      # doctor-approved text for the report
        self.case: dict = {}                          # id for shared copies, conclusion, confidence, text
        self.algo_params: dict[str, dict] = {}        # settings of the last run of each algorithm
        self.audit = []
        self.undo = QtGui.QUndoStack(self)
        self.dirty = False
        self.file = Path(path).with_suffix(".psgleg.json")
        self._result = self._numbers = None
        if self.file.exists():
            self.load(self.file)

    # --- changes -----------------------------------------------------------
    def touched(self, text, out=(), into=(), stages=None, **extra):
        entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "reviewer": self.reviewer, "action": text}
        if len(out) + len(into) <= 6:
            entry["before"], entry["after"] = [e.to_dict() for e in out], [e.to_dict() for e in into]
        else:
            entry["removed"], entry["added"] = len(out), len(into)
        if stages:
            entry["stages"] = stages
        entry.update(extra)
        self.audit.append(entry)
        self.dirty, self._result, self._numbers = True, None, None
        self.changed.emit()

    def swap(self, text, remove=(), add=()):
        if remove or add:
            self.undo.push(_Events(self, text, remove, add))

    def add(self, e): self.swap(f"Add {TYPES[e.type][0]}", (), [e])
    def delete(self, es): self.swap(f"Delete {len(es)} event" + "s" * (len(es) > 1), es)

    def edit(self, e, text, **kw):
        # a doctor's edit counts as review
        if e.status == "auto" and "status" not in kw:
            kw["status"] = "accepted"
        self.swap(text, [e], [e.edit(**kw)])

    def set_status(self, es, status):
        es = [e for e in es if e.status != status and not (e.status == "manual" and status == "accepted")]
        self.swap(("Accept" if status == "accepted" else "Reject") + f" {len(es)} event" + "s" * (len(es) > 1),
                  es, [e.edit(status=status) for e in es])

    def set_stages(self, d):
        d = {i: v for i, v in d.items() if 0 <= i < len(self.stages) and self.stages[i] != v}
        if d:
            t = f"Stage {next(iter(d.values()))}" if len(d) == 1 else f"Stage {len(d)} epochs"
            self.undo.push(_Stages(self, t, d))

    def set_epoch_labels(self, i, labels):
        labels = clean_labels(labels)
        if 0 <= i < len(self.stages) and labels != self.epoch_labels.get(i, []):
            self.undo.push(_EpochMeta(self, f"Epoch {i + 1} labels: {', '.join(labels) or 'none'}", "epoch_labels", i, labels))

    def set_epoch_note(self, i, text):
        text = text.strip()
        if 0 <= i < len(self.stages) and text != self.epoch_notes.get(i, ""):
            self.undo.push(_EpochMeta(self, f"Epoch {i + 1} note", "epoch_notes", i, text))

    def set_leg_cause(self, parts, cause):
        """The doctor's judgement of one movement, stored on each of its single-leg marks. Judging counts as review."""
        new = [e.edit(cause=cause, status="accepted" if e.status == "auto" else e.status) for e in parts]
        if any(a != b for a, b in zip(parts, new)):
            self.swap(f"Leg movement cause: {cause or 'cleared'}", parts, new)

    def set_case(self, conclusion="", confidence="", text=""):
        """Also gives the case its random id, which stays the same each time it is shared."""
        new = dict(id=self.case.get("id") or casefile.new_case_id(), conclusion=conclusion, confidence=confidence, text=text)
        if new != self.case:
            self.undo.push(_Case(self, new))

    # --- algorithm stages ------------------------------------------------------
    def set_algo_staging(self, st: Staging):
        self.algo_stages.pop(st.algo, None)         # the last one run comes last
        self.algo_stages[st.algo] = st
        self.touched(f"Run {st.name}")

    def algo_staging(self) -> Staging | None:
        """The algorithm staging shown next to the doctor's: the last one run."""
        return next(reversed(self.algo_stages.values()), None)

    def copy_algo_stages(self):
        """Fill epochs the doctor has not staged with the algorithm's stages, as one undoable step."""
        st = self.algo_staging()
        if not st:
            return 0
        d = {i: a for i, (h, a) in enumerate(zip(self.stages, st.stages)) if h == "?" and a in STAGES}
        self.set_stages(d)
        return len(d)

    # --- AI -----------------------------------------------------------------------
    def add_ai_note(self, kind, model, text, epoch=None):
        n = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "kind": kind, "model": model,
             "epoch": epoch, "text": text, "status": "draft"}
        self.ai_notes.append(n)
        self.touched(f"AI {kind} draft ({model})")
        return n

    def set_report_summary(self, text):
        if text.strip() != self.report_summary:
            self.report_summary = text.strip()
            self.touched("Report summary approved by the doctor")

    # --- versions -------------------------------------------------------------------
    def snapshot(self) -> dict:
        """Everything a version keeps: the doctor's scoring, not the change log."""
        return {"stages": list(self.stages), "events": [e.to_dict() for e in self.sorted()],
                "epoch_labels": {str(k): v for k, v in sorted(self.epoch_labels.items())},
                "epoch_notes": {str(k): v for k, v in sorted(self.epoch_notes.items())},
                "roles": {c.label: c.role for c in self.rec.channels}, "report_summary": self.report_summary,
                "case": dict(self.case)}

    def apply_snapshot(self, d, text):
        self.events = {e["id"]: Event.from_dict(e) for e in d["events"]}
        self.stages = list(d["stages"])
        self.epoch_labels = {int(k): v for k, v in d.get("epoch_labels", {}).items()}
        self.epoch_notes = {int(k): v for k, v in d.get("epoch_notes", {}).items()}
        self.report_summary = d.get("report_summary", "")
        self.case = {**d.get("case", {}), **({"id": self.case["id"]} if "id" in self.case else {})}
        for c in self.rec.channels:
            c.role = d.get("roles", {}).get(c.label, c.role)
        self.touched(text)

    @property
    def versions_dir(self):
        return versions.folder_for(self.file)

    def versions(self):
        return versions.load(self.versions_dir)

    def commit(self, message):
        v = versions.commit(self.versions_dir, self.snapshot(), message, self.reviewer)
        self.touched(f"Saved version {v.n}: {v.message}", version=v.n, hash=v.hash[:12])
        return v

    def restore(self, v):
        self.undo.push(_Restore(self, f"Restore version {v.n}", v.state))

    def set_role(self, ch, role):
        old, ch.role = ch.role, role
        self.touched(f"Signal {ch.label}: role {old} to {role}")

    def clash(self, e, ignore=()):
        """Another live event of the same kind (same leg for LM) that overlaps e."""
        grp = TYPES[e.type][1]
        for o in self.events.values():
            if (o.id != e.id and o.id not in ignore and o.status != "rejected" and TYPES[o.type][1] == grp
                    and grp in ("leg", "resp") and o.side == e.side and o.start < e.end and o.end > e.start):
                return o

    def apply_algorithm(self, algo, found):
        """Replace unreviewed marks of the same kind. Reviewed marks, rejected ones included, stay."""
        groups = {"LM": {"leg"}, "RESP": {"resp"}, "SPO2": {"spo2"}, "AROUSAL": {"arousal"}}.get(
            algo.kind, {TYPES[e.type][1] for e in found})
        old = [e for e in self.events.values() if e.status == "auto" and TYPES[e.type][1] in groups]
        kept = [e for e in self.events.values() if e.status != "auto" and TYPES[e.type][1] in groups]
        new = [f for f in found if not any(k.start < f.end and k.end > f.start and k.side == f.side for k in kept)]
        self.swap(f"Run {algo.name}", old, new)
        return len(new), len(found) - len(new)

    def result(self) -> rules.Result:
        if self._result is None:
            self._result = rules.analyse(self.events.values(), self.stages, EPOCH, self.rec.duration)
        return self._result

    def event_numbers(self) -> dict:
        """{event id: number}: each kind counted from 1 through the night. Rejected marks have no number."""
        if self._numbers is None:
            n, self._numbers = {}, {}
            for e in self.sorted():
                if e.status != "rejected":
                    n[e.type] = n.get(e.type, 0) + 1
                    self._numbers[e.id] = n[e.type]
        return self._numbers

    def sorted(self):
        return sorted(self.events.values(), key=lambda e: (e.start, e.end))

    # --- files ---------------------------------------------------------------
    def save(self, path=None):
        path = Path(path or self.file)
        d = {"format": "psg-leg-studio", "version": FORMAT_VERSION, "app": __version__, "recording": self.rec.path.name,
             "duration": self.rec.duration, "epoch": EPOCH, **self.snapshot(),
             "algorithm_stages": {k: v.to_dict() for k, v in self.algo_stages.items()},
             "algorithm_settings": self.algo_params, "ai_notes": self.ai_notes, "audit": self.audit}
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
        self.file, self.dirty = path, False

    def load(self, path):
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if d.get("format") != "psg-leg-studio":
            raise ValueError("This is not a PSG Leg Studio scoring file.")
        if abs(d["duration"] - self.rec.duration) > 1:
            raise ValueError("This scoring file belongs to a recording of a different length.")
        self.events = {e["id"]: Event.from_dict(e) for e in d["events"]}
        self.stages = [s if s in STAGES else "?" for s in d["stages"]][:len(self.stages)]
        self.stages += ["?"] * (math.ceil(self.rec.duration / EPOCH) - len(self.stages))
        self.audit = d.get("audit", [])
        self.epoch_labels = {int(k): v for k, v in d.get("epoch_labels", {}).items()}
        self.epoch_notes = {int(k): v for k, v in d.get("epoch_notes", {}).items()}
        self.algo_stages = {k: Staging.from_dict(v) for k, v in d.get("algorithm_stages", {}).items()}
        self.ai_notes = d.get("ai_notes", [])
        self.report_summary = d.get("report_summary", "")
        self.case, self.algo_params = d.get("case", {}), d.get("algorithm_settings", {})
        for c in self.rec.channels:
            c.role = d.get("roles", {}).get(c.label, c.role)
        self.undo.clear()
        self.dirty, self._result, self._numbers = False, None, None

    def import_marks(self, marks, what):
        """marks: (start, duration, text, channel). Returns (events, epochs, skipped texts)."""
        ev, st, skipped, twice = [], {}, {}, 0
        have = {(e.type, round(e.start, 2), round(e.end, 2), e.note) for e in self.events.values() if e.source == "import"}
        for on, dur, text, ch in marks:
            s = parse_stage(text)
            if s:
                for k in range(math.floor(on / EPOCH + .5), math.floor((on + max(dur, EPOCH)) / EPOCH + .5)):     # always halves up
                    st[k] = s
                continue
            typ = "NOTE" if text.startswith("Marker: ") else parse_type(text)
            if not typ or dur <= 0 or on < 0 or on >= self.rec.duration:
                skipped[text] = skipped.get(text, 0) + 1
                continue
            side = ""
            if typ == "LM":
                role = self.rec.by_label[ch].role if ch in self.rec.by_label else ""
                w = (text + " " + ch).lower()
                side = {"Leg L": "L", "Leg R": "R", "Leg L+R": "B"}.get(role) or (
                    "L" if re.search(r"left|\bl\b|\(l", w) else "R" if re.search(r"right|\br\b|\(r", w) else "")
                if ch not in self.rec.by_label:
                    c = self.rec.roles({"L": "Leg L", "R": "Leg R"}.get(side, "Leg L+R"))
                    ch = c[0].label if c else ch
            if ch not in self.rec.by_label:          # the kind of signal such an event is scored on, if recorded
                roles = {"DESAT": ["SpO2"], "AROUSAL": ["EEG"]}.get(typ, ["Nasal pressure", "Airflow"] if TYPES[typ][1] == "resp" else [])
                ch = next((c.label for r in roles for c in self.rec.roles(r)), ch)
            e = Event(typ, on, min(on + dur, self.rec.duration), ch, side, "manual", "import",
                      "" if text in TYPES else text.removeprefix("Marker: "))
            key = (e.type, round(e.start, 2), round(e.end, 2), e.note)
            if key in have:                          # the same file imported again
                twice += 1
                continue
            have.add(key)
            ev.append(e)
        if ev or any(0 <= k < len(self.stages) and self.stages[k] != v for k, v in st.items()):      # else no empty undo step
            self.undo.beginMacro(f"Import {what}")
            self.swap(f"Import {len(ev)} events", (), ev)
            self.set_stages(st)
            self.undo.endMacro()
        if twice:
            skipped["already imported"] = twice
        return ev, st, skipped

    def import_csv(self, path):
        marks = []
        with open(path, newline="", encoding="utf-8-sig") as f:
            for n, r in enumerate(csv.DictReader(f), 2):
                r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if not isinstance(v, list)}
                try:
                    on = float(r["start"])
                    dur = float(r["duration"]) if r.get("duration") else float(r["end"]) - on
                    marks.append((on, dur, r["type"], r.get("channel", "")))
                except (KeyError, ValueError):
                    raise ValueError(f"Line {n} needs a start, a type, and an end or duration, in seconds.")
        return self.import_marks(marks, "CSV")

    def export_csv(self, path):
        info = {}
        for m in self.result().moves:
            for p in m.parts:
                info[p.id] = m
        num = lambda v: "" if v is None else f"{v:.2f}"
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["start", "end", "duration", "clock", "type", "channel", "side", "status", "source", "stage",
                        "class", "bilateral", "arousal", "respiratory_related", "PLM_excluding_rr", "PLM_including_rr",
                        "interval_excluding_rr", "interval_including_rr", "note", "doctor_cause", "number", "epoch"])
            for e in self.sorted():
                m = info.get(e.id)
                k = int(e.start // EPOCH)
                w.writerow([f"{e.start:.3f}", f"{e.end:.3f}", f"{e.duration:.3f}", self.rec.clock(e.start), e.type,
                            e.channel, e.side, e.status, e.source, self.stages[k] if k < len(self.stages) else "?"]
                           + ([m.label(), m.bilateral, m.arousal, m.rr, bool(m.plm_excl), bool(m.plm_incl),
                               num(m.imi_excl), num(m.imi_incl)] if m else [""] * 8) + [e.note, e.cause, self.event_numbers().get(e.id, ""), k + 1])


    def export_epochs_csv(self, path):
        """One row per epoch: doctor and algorithm stage side by side, with reason, labels and note."""
        st = self.algo_staging()
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["epoch", "start_s", "clock", "doctor", "algorithm", "agree", "confidence", "reason", "labels", "note"])
            for i, h in enumerate(self.stages):
                a = st.stages[i] if st and i < len(st.stages) else ""
                w.writerow([i + 1, i * EPOCH, self.rec.clock(i * EPOCH), h, a, "" if not a or h == "?" else h == a,
                            st.confidence[i] if a else "", st.reasons[i] if a else "",
                            "; ".join(self.epoch_labels.get(i, [])), self.epoch_notes.get(i, "")])


def parse_stage(t):
    t = t.strip().lower()
    m = re.fullmatch(r"(?:sleep\s*)?(?:stage\s*)?(w|wake|r|rem|n?[1-4])", t)
    if not m:
        return None
    s = m[1]
    return "W" if s[0] == "w" else "R" if s[0] == "r" else {"1": "N1", "2": "N2", "3": "N3", "4": "N3"}[s[-1]]


def parse_type(t):
    if t in TYPES:
        return t
    s = t.lower()
    for typ, pat in (("DESAT", "desat"), ("HYP", "hypop"), ("CA", "central.*ap|ap.*central"), ("MA", "mixed.*ap|ap.*mixed"),
                     ("OA", "obstr.*ap|ap.*obstr"), ("RERA", r"\brera\b"), ("AROUSAL", "arousal"),
                     ("LM", r"limb|leg mov|\bplm|\blm\b"), ("ARTIFACT", "artifact|artefact")):
        if re.search(pat, s):
            return typ
