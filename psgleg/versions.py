"""Named versions of a scoring, like commits.

Each version is one JSON file in `<recording>.psgleg.versions/`, holding a full snapshot of the
scoring (stages, epoch labels and notes, events, roles), a message, the author and the time. Every
version stores the SHA-256 of the one before it, so the versions form a chain: editing or deleting
an old file breaks the chain, and the app reports it.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import hashlib, json, os


@dataclass
class Version:
    n: int
    message: str
    author: str
    time: str
    parent: str             # hash of the version before, "" for the first
    hash: str
    state: dict
    ok: bool = True         # hash and chain verified

    def meta(self):
        return dict(n=self.n, message=self.message, author=self.author, time=self.time, parent=self.parent)


def digest(meta, state) -> str:
    body = json.dumps({"meta": meta, "state": state}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def folder_for(scoring_file: Path) -> Path:
    name = scoring_file.name.removesuffix(".json")
    return scoring_file.parent / f"{name}.versions"


def load(folder: Path) -> list[Version]:
    """All versions, oldest first, each checked against its hash and its parent."""
    out, prev, intact = [], "", True
    for f in sorted(folder.glob("v*.json")) if folder.exists() else []:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            v = Version(d["n"], d["message"], d["author"], d["time"], d["parent"], d["hash"], d["state"])
        except (ValueError, KeyError, OSError):
            intact = False          # an unreadable file breaks the chain from here on
            continue
        real = digest(v.meta(), v.state)
        intact = intact and real == v.hash and v.parent == prev
        v.ok, prev = intact, real   # the next version must point at what this one really holds
        out.append(v)
    return out


def commit(folder: Path, state: dict, message: str, author: str) -> Version:
    vs = load(folder)
    meta = dict(n=(vs[-1].n + 1) if vs else 1, message=message.strip() or "No message", author=author or "not set",
                time=datetime.now(timezone.utc).isoformat(timespec="seconds"), parent=vs[-1].hash if vs else "")
    v = Version(**meta, hash=digest(meta, state), state=state)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"v{v.n:04d}.json"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({**meta, "hash": v.hash, "state": state}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return v


def diff(old: dict, new: dict, limit=12) -> dict:
    """What changed from one snapshot to another, counted and with the first few examples."""
    so, sn = old.get("stages", []), new.get("stages", [])
    stages = [(i, a, b) for i, (a, b) in enumerate(zip(so, sn)) if a != b]
    eo = {e["id"]: e for e in old.get("events", [])}
    en = {e["id"]: e for e in new.get("events", [])}
    keys = lambda d: {int(k) for k in d}
    lo, ln = old.get("epoch_labels", {}), new.get("epoch_labels", {})
    no, nn = old.get("epoch_notes", {}), new.get("epoch_notes", {})
    return dict(
        stages=stages[:limit], stages_changed=len(stages),
        added=len(en.keys() - eo.keys()), removed=len(eo.keys() - en.keys()),
        edited=sum(1 for k in en.keys() & eo.keys() if en[k] != eo[k]),
        labels_changed=sum(1 for k in keys(lo) | keys(ln) if lo.get(str(k), []) != ln.get(str(k), [])),
        case_changed=int({**old.get("case", {}), "id": ""} != {**new.get("case", {}), "id": ""}),
        notes_changed=sum(1 for k in keys(no) | keys(nn) if no.get(str(k), "") != nn.get(str(k), "")))


def describe(d: dict) -> str:
    parts = []
    if d["stages_changed"]:
        ex = ", ".join(f"epoch {i + 1} {a} to {b}" for i, a, b in d["stages"][:5])
        parts.append(f"{d['stages_changed']} sleep stages changed ({ex}{', …' if d['stages_changed'] > 5 else ''})")
    for k, word in (("added", "events added"), ("removed", "events removed"), ("edited", "events edited"),
                    ("labels_changed", "epochs with changed labels"), ("notes_changed", "epoch notes changed"),
                    ("case_changed", "case conclusion changed")):
        if d[k]:
            parts.append(f"{d[k]} {word}")
    return "; ".join(parts) if parts else "No differences."
