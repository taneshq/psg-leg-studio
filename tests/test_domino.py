"""Import of a DOMINO text export. All files here are made up."""
from datetime import datetime
import pytest
from test_app import app, edf, w       # fixtures
from PyQt6 import QtWidgets
from psgleg import domino

def put(d, name, sid, rows, start="04-11-2026 23:59:00", typ="Impuls", extra="", enc="cp1252"):
    (d / name).write_bytes((f"Signal ID: {sid}\r\nStart Time: {start}\r\nUnit: µV\r\nSignal Type: {typ}\r\n{extra}\r\n" + "\r\n".join(rows) + "\r\n").encode(enc))

@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "x"; d.mkdir()
    # the export's epochs start 15 s before the recording (23:59:00)
    prof = ["23:58:45,000; A", "23:59:15,000; Wake", "23:59:45,000; N1", "00:00:15,000; N2", "00:00:45,000; N4", "00:01:15,000; REM"]
    put(d, "Schlafprofil.txt", r"SchlafProfil\profil", prof, "04-11-2026 23:58:45", "Discret", "Rate: 30 s\r\n")
    put(d, "Flow Events.txt", r"FlowD\flow", ["23:59:50,500-00:00:10,500; 20;Hypopnea", "00:01:00,000-00:01:12,000; 12;Obstructive Apnea"])
    put(d, "Arousals.txt", r"KorrelationMA\MAK", ["00:00:11,000-00:00:15,000; 4;Respiratory Arousal", "00:01:13,000-00:01:17,000; 4;SpO2 Arousal"])
    put(d, "HB.txt", r"Spo2\SpO2_HB", ["00:00:11,000-00:00:15,000; 0.1;Hypoxic Burden"])
    put(d, "Markers.txt", "User markers", ["23:59:20,000; Lights Off", "00:00:20,000; RR: 110/64"])
    put(d, "HR.txt", r"Kardio\PR", ["00:00:11,000; 60"], typ="Analog")
    put(d, "PLM.txt", r"PLM\plm", [])
    (d / "readme.txt").write_text("not an export")
    return d

def test_reads_across_midnight(folder):
    x = domino.read(folder, datetime(2026, 11, 4, 23, 59, 0), 3600)
    at = {m[2]: (m[0], round(m[1], 2)) for m in x.marks}
    assert at["Hypopnea"] == (50.5, 20) and at["Obstructive Apnea"] == (120, 12)
    assert at["Marker: Lights Off"][0] == 20 and "Hypoxic Burden" not in at
    assert (x.stages, x.empty, x.markers, x.shift, x.warnings) == (5, 1, 2, 15, [])

def test_last_half_epoch_is_reported_not_lost(folder):
    x = domino.read(folder, datetime(2026, 11, 4, 23, 59, 0), 150)          # 5 epochs; the export's REM would be a sixth
    assert x.stages == 4 and x.outside == 1

def test_dates(folder):
    assert domino.read(folder, datetime(2026, 4, 11, 23, 59), 3600).warnings == []         # month first
    x = domino.read(folder, datetime(1985, 1, 1, 23, 59), 3600)                             # de-identified recording
    assert "dates differ" in x.warnings[0] and x.stages == 5
    late = domino.read(folder, datetime(2026, 11, 5, 0, 0, 0), 3600)                        # recording starts after midnight
    assert {m[2]: m[0] for m in late.marks}["Obstructive Apnea"] == 60 and late.outside
    with pytest.raises(ValueError, match="same night"):
        domino.read(folder, datetime(2026, 11, 4, 12, 0), 3600)
    with pytest.raises(ValueError, match="no DOMINO"):
        domino.read(folder.parent, datetime(2026, 11, 4), 3600)

def test_import_into_the_app(w, folder, monkeypatch):
    asked, said = [], []
    monkeypatch.setattr(w, "confirm", lambda t, x: asked.append(x) or len(asked) > 1)
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *a: said.append(a[2]))
    w.s.rec.start = datetime(2026, 11, 4, 23, 59, 0)
    w.load_domino(folder); assert not w.s.events                    # cancelled
    w.s.set_stages({i: "?" for i in range(len(w.s.stages))}); w.s.set_stages({9: "N2"}); w.load_domino(folder)
    assert "replace the stages" in asked[1] and "15 s before" in asked[1]
    assert w.s.stages[:7] == ["?", "W", "N1", "N2", "N3", "R", "?"]   # no epoch lost or doubled by the half epoch
    ev = w.s.sorted()
    assert sorted(e.type for e in ev) == ["AROUSAL", "AROUSAL", "HYP", "NOTE", "NOTE", "OA"]
    assert all(e.source == "import" and e.status == "manual" for e in ev)
    w.canvas.grab(); w.show_tab(w.events_page); w.refresh_panels()
    w.load_domino(folder); assert len(w.s.events) == 6 and "already imported" in said[-1] and "Not recognised" not in said[-1]
    w.undo_a.trigger(); assert not w.s.events and w.s.stages[9] == "N2" and w.s.stages[1] == "?"
