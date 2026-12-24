"""A finished case, twice: the doctor's full scoring stays with the recording, and a copy without
identifying fields goes into one zip for improving the algorithms.

The copy holds: the doctor's stages, events and judgements, what each algorithm said with its settings,
what the doctor changed, the evidence for every leg movement, and (if chosen) the signals as an EDF with
patient, recording, date and free-text fields blanked. It never holds the file name, the doctor's name,
the recording date, the change log or AI drafts. Notes and custom labels are typed by hand and may name
someone, so they are left out unless the doctor includes them. Nothing is sent anywhere.

    python -m psgleg.casefile FOLDER      compares the algorithms with the doctors over a folder of cases
"""
from __future__ import annotations
import csv, io, json, os, sys, uuid, zipfile
from pathlib import Path
from . import __version__, compare, edf, legcause, rules
from .epochs import EPOCH, LABELS

FORMAT = 1
CONCLUSIONS = {"": "Not decided", "breathing": "Mainly breathing-related (OSA-type)", "periodic": "Mainly periodic (PLM/RLS-type)",
               "both": "Both are present", "none": "No relevant leg movements", "unsure": "Cannot tell from this recording"}
SURE = ("", "low", "medium", "high")


def new_case_id():
    return "case-" + uuid.uuid4().hex[:12]


def corrections(events, audit):
    """What happened to each algorithm mark the doctor touched: accepted, moved, retyped, rejected or deleted."""
    first, gone = {}, set()
    for entry in audit:
        for b in entry.get("before", []):
            if b.get("status") == "auto":
                first.setdefault(b["id"], b)
        if entry["action"].startswith("Delete"):
            gone.update(b["id"] for b in entry.get("before", []))
    now, out = {e.id: e for e in events}, []
    pick = lambda d: {k: d[k] for k in ("type", "start", "end", "channel", "side")}
    for e in events:
        if e.source in ("doctor", "import", "demo") or e.status == "auto":
            continue
        a, b = pick(first.get(e.id, e.to_dict())), pick(e.to_dict())
        what = "rejected" if e.status == "rejected" else "accepted" if a == b else "changed"
        out.append(dict(id=e.id, algorithm=e.source, result=what, algorithm_mark=a, doctor_mark=None if what == "rejected" else b))
    for i in sorted(gone):
        if i not in now and i in first:
            out.append(dict(id=i, algorithm=first[i]["source"], result="deleted", algorithm_mark=pick(first[i]), doctor_mark=None))
    return out


def leg_rows(evs):
    r2 = lambda v: None if v is None else round(float(v), 3)
    return [dict(start=r2(e.move.start), end=r2(e.move.end), legs="+".join(sorted({p.side or "?" for p in e.move.parts})),
                 stage=e.move.stage, candidate=e.move.clm, rules_pattern=e.pattern, breathing_known=e.judged,
                 breathing_event=e.resp.type if e.resp else "", unscored_flow_drop=e.drop is not None,
                 flow_left=r2(e.drop[2]) if e.drop else None, s_after_breathing_end=r2(e.after), spo2_drop=r2(e.sat_drop),
                 arousal_offset=r2(e.arousal), interval=r2(e.interval), series=e.series, interval_spread=r2(e.spread),
                 doctor_cause=e.cause, events=[p.id for p in e.move.parts]) for e in evs]


def freeze(s):
    """Copies what the export needs, so it can run in the background while the doctor goes on."""
    return dict(events=[e for e in s.sorted()], stages=list(s.stages), labels={k: list(v) for k, v in s.epoch_labels.items()},
                notes=dict(s.epoch_notes), algo={k: v.to_dict() for k, v in s.algo_stages.items()}, audit=list(s.audit),
                params=json.loads(json.dumps(s.algo_params)), case=dict(s.case))


def payload(rec, z, night, notes=False):
    evs = legcause.analyse(night, rules.analyse(z["events"], z["stages"], EPOCH, rec.duration).moves, z["events"])
    ev = []
    for e in z["events"]:
        d = e.to_dict()
        if not notes:
            d.pop("note")
        ev.append(d)
    case = {k: z["case"].get(k, "") for k in ("conclusion", "confidence")}
    if notes:
        case["text"] = z["case"].get("text", "")
    d = dict(format="psg-leg-studio-case", version=FORMAT, app=__version__, case_id=z["case"]["id"], duration=rec.duration, epoch=EPOCH,
             may_be_used="The doctor confirmed that this recording may be used to improve algorithms.", notes_included=notes,
             channels=[dict(label=c.label, role=c.role, fs=c.fs, unit=c.unit) for c in rec.channels], conclusion=case,
             doctor_stages=z["stages"], algorithm_stages=z["algo"], algorithm_settings=z["params"], events=ev,
             corrections=corrections(z["events"], z["audit"]), leg_movements=leg_rows(evs),
             epoch_labels={str(k): v2 for k, v in sorted(z["labels"].items()) if (v2 := [l for l in v if notes or l in LABELS])})
    if notes:
        d["epoch_notes"] = {str(k): v for k, v in sorted(z["notes"].items())}
    return d


def export(rec, z, path, signals=True, notes=False, progress=lambda f: None):
    """Writes the case zip at path. Returns the path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    d = payload(rec, z, legcause.night(rec), notes)
    progress(.1)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as f:
            f.writestr("case.json", json.dumps(d, ensure_ascii=False, indent=1))
            t = io.StringIO()
            if d["leg_movements"]:
                w = csv.DictWriter(t, [k for k in d["leg_movements"][0] if k != "events"], extrasaction="ignore")
                w.writeheader(); w.writerows(d["leg_movements"])
            f.writestr("leg_movements.csv", t.getvalue())
            if signals:
                with f.open("signals.edf", "w", force_zip64=True) as out:
                    for done in edf.write_deidentified(rec, out):
                        progress(.1 + .9 * done)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def read_cases(folder):
    """The newest file of every case id in a folder."""
    out = {}
    for p in sorted(Path(folder).glob("*.zip"), key=lambda p: p.stat().st_mtime):
        try:
            with zipfile.ZipFile(p) as f:
                d = json.loads(f.read("case.json"))
        except (zipfile.BadZipFile, KeyError, ValueError):
            continue
        if d.get("format") == "psg-leg-studio-case":
            out[d["case_id"]] = d
    return list(out.values())


def review(cases) -> str:
    """How the algorithms did against the doctors, over all cases."""
    out = [f"{len(cases)} cases"]
    marks, pairs, cause = {}, {}, {}
    for d in cases:
        for c in d["corrections"]:
            marks.setdefault(c["algorithm"], {}).setdefault(c["result"], []).append(c)
        for k, st in d["algorithm_stages"].items():
            pairs.setdefault(k, []).extend((a, b) for a, b in zip(d["doctor_stages"], st["stages"])
                                           if a in compare.SCORED and b in compare.SCORED)
        for m in d["leg_movements"]:
            if m["doctor_cause"]:
                k = (m["rules_pattern"], m["doctor_cause"])
                cause[k] = cause.get(k, 0) + 1
    out.append("\nAlgorithm marks the doctors reviewed")
    for a, r in sorted(marks.items()):
        n = sum(map(len, r.values()))
        kept = len(r.get("accepted", [])) + len(r.get("changed", []))
        out.append(f"  {a}: {n} reviewed, {kept / n * 100:.0f}% kept ({', '.join(f'{len(v)} {k}' for k, v in sorted(r.items()))})")
    out.append("\nSleep stages")
    for a, p in sorted(pairs.items()):
        if not p:
            continue
        k = compare.cohen_kappa(p)
        out.append(f"  {a}: {len(p)} epochs, agreement {sum(x == y for x, y in p) / max(1, len(p)) * 100:.0f}%, "
                   f"kappa {'-' if k is None else f'{k:.2f}'}")
    out.append("\nLeg movement cause (rules, doctor, count)")
    out += [f"  {a:10} {b:10} {n}" for (a, b), n in sorted(cause.items())]
    return "\n".join(out)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m psgleg.casefile FOLDER")
    print(review(read_cases(sys.argv[1])))
