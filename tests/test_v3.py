"""Signal maths, leg movement cause and shared cases."""
import json, zipfile
import numpy as np
import pytest
from test_app import app, edf, w, wait           # fixtures
from psgleg import casefile, legcause, maths, rules
from psgleg.edf import Recording, guess_role
from psgleg.events import Event


def test_maths_on_known_signals():
    fs, t = 200, np.arange(60 * 200) / 200
    x = 10 * np.sin(2 * np.pi * 10 * t)
    f, p = maths.spectrum(x, fs)
    b = {n: (v, s) for n, _, _, v, s in maths.band_powers(f, p)}
    assert b["Alpha"][0] == pytest.approx(50, rel=.01) and b["Alpha"][1] > .99      # A²/2
    m = maths.measure(x, fs)
    assert m["peak_hz"] == pytest.approx(10) and m["rms"] == pytest.approx(7.07, abs=.01)
    mix = x + 10 * np.sin(2 * np.pi * 50 * t)
    y = maths.apply_filter(mix, fs, 0, 0, 50)[2000:-2000]
    assert np.std(y) == pytest.approx(7.07, abs=.1)
    y = maths.apply_filter(mix, fs, 5, 20)[2000:-2000]
    assert np.corrcoef(y, x[2000:-2000])[0, 1] > .999                              # no time shift
    with pytest.raises(ValueError): maths.apply_filter(x, fs, 20, 5)

def test_repeat_and_lag():
    at = np.arange(0, 600, .25)
    v = (at % 25 < 2).astype(float); u = ((at - 6) % 25 < 2).astype(float)
    _, _, every, r = maths.repeats(v)
    assert every == 25 and r > .8                                                    # not 50 or 75
    v[at > 300] = 0; u[at > 306] = 0
    assert maths.lag(v, u)[2] == 6 and maths.lag(u, v)[2] == -6
    assert maths.lag(v, 1 - u)[3] < 0
    assert maths.repeats(np.ones(2400))[2] is None and maths.lag(np.ones(2400), v)[2] is None

def test_leg_cause_separates_same_looking_movements(edf):
    path, ev, st = edf
    nt = legcause.night(Recording(path))
    legs = [e for e in ev if e.type == "LM"]
    for marks in (ev, legs):              # also without any scored breathing event: airflow alone shows it
        got = legcause.analyse(nt, rules.analyse(marks, st).moves, marks)
        for e in got:
            t = e.move.start
            assert e.pattern == ("periodic" if t < 1250 else "breathing" if t < 1990 else "isolated"), t
    assert legcause.summary(got)["unscored_drops"] == 11
    # airflow drops the doctor rejected are no evidence
    marks = legs + [e.edit(status="rejected") for e in ev if e.type in ("OA", "HYP", "CA")]
    got = legcause.analyse(nt, rules.analyse(marks, st).moves, marks)
    assert not any(e.drop for e in got)
    # no airflow recorded: said openly, never "free of breathing cause"
    got = legcause.analyse(legcause.Night(), rules.analyse(legs, st).moves, legs)
    assert not any(e.judged for e in got) and any(k == "missing" for k, _ in legcause.explain(got[0]))

def test_leg_lag_and_unstaged(edf):
    r = Recording(edf[0])
    _, _, y = maths.stretch(r, "Leg L", 1260, 1860, 10, 100); _, _, f = maths.stretch(r, "Airflow", 1260, 1860, .03, 5)
    _, _, best, rr = maths.lag(maths.size_series(y, 256, "Leg L")[1], maths.change(maths.size_series(f, 32, "Airflow")[1]))
    assert -5 < best < 0 and rr > .3                           # airflow comes back just before the leg moves
    marks = [e for e in edf[1] if e.type == "LM"]
    n = legcause.summary(legcause.analyse(legcause.Night(), rules.analyse(marks, ["?"] * 80).moves, marks))
    assert n["sleep"] == 0 and n["unstaged"] == 38 and n["periodic"] > 0

def test_leg_cause_both():
    lm = [Event("LM", 100 + 30 * i, 102 + 30 * i, "Leg L", "L") for i in range(8)]
    marks = lm + [Event("OA", 175, 189, "Airflow")]
    got = legcause.analyse(legcause.Night(), rules.analyse(marks, ["N2"] * 20).moves, marks)
    assert [e.pattern for e in got] == ["periodic"] * 3 + ["both"] + ["periodic"] * 4

def test_italian_leg_names():
    assert (guess_role("DX1-DX2"), guess_role("SX1-SX2"), guess_role("EMG1-EMG2")) == ("Leg R", "Leg L", "Chin EMG")
    assert guess_role("T3-T5") == "EEG"

def test_maths_panel(w, app):
    p = w.maths_panel
    w.show_tab(p); app.processEvents()
    for lab in ("Leg L", "Airflow", "SpO2", "EEG C4-M1", "Position"):
        w.canvas.picked.emit(lab); assert p.sig.currentText() == lab
        for r in range(p.range.count()):
            for k in range(p.what.count()):
                p.range.setCurrentIndex(r); p.what.setCurrentIndex(k); p.grab()
    w.canvas.goto(600); p.sig.setCurrentText("Leg L"); p.range.setCurrentIndex(3); p.what.setCurrentIndex(3); app.processEvents()
    assert "repeat every" in p.text
    p.lo.setValue(90); p.hi.setValue(20); assert "low cut" in p.plot.note and not p.keep.isEnabled()
    p.new_signal(); p.to_note()
    assert w.s.epoch_notes and next(iter(w.s.epoch_notes.values())).startswith("[Measured] Leg L")
    assert not w.problems

def test_legs_panel_judge_and_undo(w, app, edf):
    w.s.swap("x", (), [e.edit(status="auto", source="lm_envelope") if e.type == "LM" else e for e in edf[1]])
    p = w.legs_panel
    w.show_tab(p); wait(app, w); app.processEvents()
    assert p.list.rowCount() == len(w.s.result().moves) == 38 and "11 with breathing" in p.top.text()
    p.list.selectRow(0); app.processEvents(); p.grab()
    first = p.cur
    assert "Periodic" in p.why.text()
    p.judge("periodic"); assert w.s.events[first].cause == "periodic" and w.s.events[first].status == "accepted"
    assert p.cur != first                                    # moved on to the next one
    w.undo_a.trigger(); app.processEvents(); assert w.s.events[first].cause == ""
    p.cur = first; p.show_traces(); w.canvas.grab()
    assert w.canvas.win == 120 and sum(w.s.rec.by_label[l].role == "EEG" for l in w.canvas.visible) <= 2
    assert not w.problems

def test_save_case_and_shared_copy(w, app, edf, tmp_path):
    w.s.reviewer = "Dr Secret Name"
    w.run_all(); wait(app, w)
    s = w.s
    legs = [e for e in s.sorted() if e.type == "LM"]
    s.set_status([legs[0]], "rejected")
    s.edit(legs[1], "Move edge", end=legs[1].end + .4)
    s.set_leg_cause([legs[2]], "breathing")
    s.delete([legs[3]])
    s.set_epoch_note(3, "Mrs Hidden said"); s.set_epoch_labels(3, ["Uncertain", "Hidden label"])
    out = tmp_path / "shared"
    w.finish_case(dict(conclusion="both", confidence="high", text="Hidden reasoning"), dict(folder=out, signals=True, notes=False))
    wait(app, w)
    assert not w.problems and s.versions()[-1].message == "Case saved"
    z, = out.glob("*.zip")
    f = zipfile.ZipFile(z)
    d = json.loads(f.read("case.json"))
    for name in ("case.json", "leg_movements.csv"):
        t = f.read(name).decode()
        assert not any(x in t for x in ("Hidden", "Secret", "night.edf", "2026-"))
    res = {c["result"] for c in d["corrections"]}
    assert res == {"rejected", "changed", "accepted", "deleted"}
    ch = next(c for c in d["corrections"] if c["result"] == "changed")
    assert ch["doctor_mark"]["end"] - ch["algorithm_mark"]["end"] == pytest.approx(.4)
    assert d["conclusion"] == {"conclusion": "both", "confidence": "high"} and d["epoch_labels"] == {"3": ["Uncertain"]}
    assert d["algorithm_settings"]["lm_envelope"]["onset"] == 8 and d["algorithm_stages"]["stage_rules"]["reasons"]
    f.extract("signals.edf", tmp_path)
    r = Recording(tmp_path / "signals.edf")
    assert (r.start.year, r.start.month, r.start.day) == (1985, 1, 1) and r.start.time() == s.rec.start.time()
    assert (tmp_path / "signals.edf").read_bytes()[8:88].strip() == b"X X X X"
    for lab in ("Leg L", "SpO2"):
        assert np.array_equal(r.read(lab)[1], s.rec.read(lab)[1])
    # the doctor's own file keeps everything, and the id stays the same next time
    t = type(s)(s.rec.path)
    assert t.case == s.case and t.case["text"] == "Hidden reasoning" and t.events[legs[2].id].cause == "breathing"
    w.finish_case(dict(conclusion="both", confidence="high", text=""), dict(folder=out, signals=False, notes=True)); wait(app, w)
    assert len(list(out.glob("*.zip"))) == 1
    cases = casefile.read_cases(out)
    assert cases[0]["epoch_notes"] == {"3": "Mrs Hidden said"}
    assert "lm_envelope: 4 reviewed, 50% kept" in casefile.review(cases)
    assert "Doctor's conclusion" in __import__("psgleg.report", fromlist=["x"]).document(s).toPlainText()

def test_annotations_are_not_copied(tmp_path):
    import io, pyedflib
    from psgleg.edf import write_deidentified
    p = str(tmp_path / "a.edf")
    e = pyedflib.EdfWriter(p, 2, file_type=pyedflib.FILETYPE_EDFPLUS)
    e.setPatientName("Hidden Person"); e.setTechnician("Hidden Tech")
    e.setSignalHeaders([dict(label=l, dimension="uV", sample_frequency=fs, physical_max=100, physical_min=-100, digital_max=32767,
                             digital_min=-32768, transducer="Hidden", prefilter="HP:0.3") for l, fs in (("C4-M1", 100), ("Leg L", 200))])
    e.writeSamples([np.random.default_rng(1).normal(0, 20, 100 * 60), np.random.default_rng(2).normal(0, 20, 200 * 60)])
    e.writeAnnotation(5, 2, "Hidden Person calls"); e.close()
    r, b = Recording(p), io.BytesIO()
    list(write_deidentified(r, b))
    assert b"Hidden" not in b.getvalue()
    (tmp_path / "b.edf").write_bytes(b.getvalue())
    q = Recording(tmp_path / "b.edf")
    assert q.duration == r.duration and all(np.array_equal(q.read(l)[1], r.read(l)[1]) for l in ("C4-M1", "Leg L"))
    pyedflib.EdfReader(str(tmp_path / "b.edf")).close()          # an independent reader accepts it

def test_case_dialog_needs_permission(w):
    from psgleg.case_dialog import CaseDialog
    d = CaseDialog(w, w.s, "/tmp/x")
    assert d.sharing() is None and d.ok.isEnabled()
    d.share.setChecked(True); assert not d.ok.isEnabled() and d.sharing() is None
    d.allowed.setChecked(True); assert d.ok.isEnabled() and d.sharing() == dict(folder=d.sharing()["folder"], signals=True, notes=False)
