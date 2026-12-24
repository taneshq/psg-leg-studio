"""Event model. Times are seconds from the start of the recording."""
from __future__ import annotations
from dataclasses import dataclass, asdict, replace
import uuid

# key: (label, group, colour)
TYPES = {
    "LM":    ("Leg movement (LM)", "leg", "#d1495b"),
    "AROUSAL": ("Arousal", "arousal", "#e09f1f"),
    "OA":    ("Obstructive apnea", "resp", "#2b6cb0"),
    "CA":    ("Central apnea", "resp", "#5a67d8"),
    "MA":    ("Mixed apnea", "resp", "#4c8fbd"),
    "HYP":   ("Hypopnea", "resp", "#3aa0c9"),
    "RERA":  ("RERA", "resp", "#6aaed6"),
    "DESAT": ("Oxygen desaturation", "spo2", "#2f9e6e"),
    "RLS":   ("RLS-related movement (doctor's label)", "motor", "#9b51b6"),
    "ALMA":  ("Alternating leg muscle activation", "motor", "#b06ab3"),
    "HFT":   ("Hypnagogic foot tremor", "motor", "#8e6bbf"),
    "FM":    ("Fragmentary myoclonus", "motor", "#7a5cc0"),
    "LMGM":  ("Large muscle group movement", "motor", "#a8577e"),
    "ARTIFACT": ("Signal unusable", "other", "#808080"),
    "NOTE":  ("Note", "other", "#5f6b7a"),
}
RESP = {k for k, v in TYPES.items() if v[1] == "resp"}
STATUSES = ("auto", "accepted", "rejected", "manual")
STAGES = ("W", "N1", "N2", "N3", "R", "?")
SLEEP = {"N1", "N2", "N3", "R"}


def new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass(frozen=True)
class Event:
    type: str
    start: float
    end: float
    channel: str = ""       # signal the event was scored on
    side: str = ""          # L, R, or B (single combined leg channel)
    status: str = "manual"  # auto | accepted | rejected | manual
    source: str = "doctor"  # "doctor", "import" or the algorithm id
    note: str = ""
    id: str = ""
    cause: str = ""         # leg movements: what the doctor thinks it goes with (legcause.CAUSES)

    def __post_init__(self):
        if self.type not in TYPES:
            raise ValueError(f"Unknown event type {self.type!r}")
        object.__setattr__(self, "start", float(self.start))   # plain floats, also from numpy
        object.__setattr__(self, "end", float(self.end))
        if not (self.end > self.start >= 0):
            raise ValueError("An event must end after it starts, at or after 0 s")
        if self.status not in STATUSES:
            raise ValueError(f"Unknown status {self.status!r}")
        if not self.id:
            object.__setattr__(self, "id", new_id())

    @property
    def duration(self):
        return self.end - self.start

    def edit(self, **kw):
        return replace(self, **kw)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})
