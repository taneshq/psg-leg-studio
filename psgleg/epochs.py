"""Epoch-level annotation: labels and notes the doctor attaches to a 30 s epoch."""
from __future__ import annotations

EPOCH = 30.0

# label: short tag shown in the epoch ruler
LABELS = {
    "Artefact": "ART",
    "Uncertain": "?",
    "Arousal-rich": "AR",
    "Spindles": "SP",
    "K-complexes": "K",
    "Slow waves": "SW",
    "REM without atonia": "RWA",
    "Alpha intrusion": "α",
    "Teaching case": "T",
    "Review with colleague": "RV",
}


def tag(label: str) -> str:
    return LABELS.get(label, label[:3].upper())


def epoch_of(t: float) -> int:
    return int(t // EPOCH)


def clean_labels(labels) -> list[str]:
    """Sorted, unique, non-empty labels."""
    return sorted({str(l).strip() for l in labels if str(l).strip()})
