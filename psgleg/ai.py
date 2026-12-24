"""Local AI through Ollama. Nothing leaves the Mac.

The model gets measured facts (stage, band powers, the algorithm's rule, events, the doctor's
notes), never raw signal, file names or patient details. It explains and drafts; it never scores.
"""
from __future__ import annotations
import json, urllib.request, urllib.error

HOST = "http://localhost:11434"
DEFAULT_MODEL = "gpt-oss:20b"
SYSTEM = ("You assist a sleep physician who reviews a polysomnography recording. Use only the facts you are given. "
          "Do not invent measurements, and do not quote amplitudes, frequencies or other numeric criteria that are not "
          "in the facts. Refer to AASM scoring rules where they apply. Never give a diagnosis and never "
          "change the doctor's scoring: point out evidence and what to look at in the trace. Plain clinical English, "
          "short paragraphs or bullets, at most 180 words.")


class AiError(Exception):
    pass


def _call(path, body=None, host=HOST, timeout=5.0):
    req = urllib.request.Request(host + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except (urllib.error.URLError, OSError) as e:
        raise AiError(f"No local AI model is reachable at {host}. Start Ollama, then try again. ({e})")


def models(host=HOST) -> list[str]:
    return [m["name"] for m in _call("/api/tags", host=host, timeout=2).get("models", [])]


def ask(prompt: str, model=DEFAULT_MODEL, host=HOST) -> str:
    r = _call("/api/chat", {"model": model, "stream": False, "options": {"temperature": .2},
                            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]},
              host=host, timeout=300)
    text = (r.get("message") or {}).get("content", "").strip()
    if not text:
        raise AiError("The model returned no text.")
    return text


def epoch_prompt(facts: dict) -> str:
    """facts: epoch, clock, doctor stage, algorithm stage and reason, features, labels, note, events."""
    lines = [f"Epoch {facts['epoch']} (30 s, at {facts['clock']})."]
    lines.append(f"Doctor's stage: {facts.get('doctor') or 'not scored'}.")
    if facts.get("algorithm"):
        lines.append(f"Algorithm's stage: {facts['algorithm']} (confidence {facts.get('confidence', '?')}). "
                     f"Its rule: {facts.get('reason', '')}")
    if facts.get("features"):
        f = facts["features"]
        bands = ", ".join(f"{k} {v * 100:.0f}%" for k, v in f.items() if k in ("delta", "theta", "alpha", "sigma", "beta"))
        lines.append(f"EEG relative power: {bands}. Slow waves over 75 µV: {f.get('slow_waves', 0) * 100:.0f}% of the epoch.")
        if "n2_signs" in f:
            lines.append(f"Alpha rhythm: {f['alpha_rhythm'] * 100:.0f}% of the epoch. Spindles: {sum(f['spindles'])}. K-complexes: {sum(f['k'])}. "
                         f"Rapid eye movements: {f['rem']}. Chin tone: "
                         + ("not usable" if f["low_tone"] is None else f"{f['chin']}x the night's most relaxed level") + ".")
        else:
            lines.append(f"Chin tone: {f.get('chin')}x night median. Eye movement: {f.get('eog')}x night median.")
    if facts.get("labels"):
        lines.append("Doctor's epoch labels: " + ", ".join(facts["labels"]) + ".")
    if facts.get("note"):
        lines.append(f"Doctor's note: {facts['note']}")
    if facts.get("events"):
        lines.append("Scored events in this epoch: " + "; ".join(facts["events"]) + ".")
    if facts.get("neighbours"):
        lines.append("Doctor's stages of the epochs around it: " + facts["neighbours"] + ".")
    ask_for = ("The doctor and the algorithm disagree. List the evidence for each stage, then what to check in the "
               "trace to decide." if facts.get("algorithm") and facts.get("doctor") and facts["algorithm"] != facts["doctor"]
               else "Explain what these findings mean for staging this epoch and what to check in the trace.")
    return "\n".join(lines + ["", ask_for])


def report_prompt(summary: dict, notes: list[str]) -> str:
    facts = "\n".join(f"- {k}: {v}" for k, v in summary.items() if v not in (None, ""))
    n = "\n".join(f"- {x}" for x in notes) or "- none"
    return (f"Computed results of this sleep study:\n{facts}\n\nDoctor's notes:\n{n}\n\n"
            "Draft a short narrative summary for the report: sleep architecture, breathing, leg movements, notable "
            "findings from the notes. Quote numbers exactly as given. End with 'Draft for physician review.'")
