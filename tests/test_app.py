"""Drives the real window with mouse and keyboard events."""
import os, json, csv, shutil
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from psgleg.qt import QtCore, QtWidgets, Qt
from PyQt6.QtTest import QTest
from psgleg import main as M
from psgleg.demo import make_demo
from psgleg.events import Event

L = Qt.MouseButton.LeftButton


@pytest.fixture(scope="module")
def app():
    QtCore.QStandardPaths.setTestModeEnabled(True)
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    a.setApplicationName("PSG Leg Studio test"); a.setOrganizationName("PSGLegStudioTest")
    return a

@pytest.fixture(scope="module")
def edf(tmp_path_factory):
    p = tmp_path_factory.mktemp("e") / "night.edf"
    return p, *make_demo(p)

@pytest.fixture
def w(app, edf, tmp_path):
    p = tmp_path / "night.edf"
    shutil.copy(edf[0], p)
    w = M.Main()
    w.problems = []
    w.error = lambda t, x: w.problems.append((t, x))
    w.show()
    assert w.open(str(p))
    w.s.set_stages(dict(enumerate(edf[2])))
    w.s.undo.clear()
    app.processEvents()
    yield w
    w.s.dirty = False
    w.close()

def wait(app, w):
    while w.job:
        app.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, 20)
    app.processEvents()

def drag(w, label, a, b):
    c = w.canvas
    y = M.RULER + c.visible.index(label) * c.lane + c.lane // 2 - c.verticalScrollBar().value()
    P = lambda t: QtCore.QPoint(round(c.x_of(t)), y)
    QTest.mousePress(c.viewport(), L, pos=P(a))
    QTest.mouseMove(c.viewport(), P((a + b) / 2)); QTest.mouseMove(c.viewport(), P(b))
    QTest.mouseRelease(c.viewport(), L, pos=P(b))

def test_all_64_fit_on_one_screen(w):
    assert len(w.canvas.visible) == 64
    assert 64 * w.canvas.lane <= w.canvas.viewport().height() - M.RULER + 1 or w.canvas.lane == 9

def test_draw_resize_delete_undo_redo(w, app):
    s = w.s
    drag(w, "Leg L", 10, 13)
    e, = s.events.values()
    assert e.type == "LM" and e.side == "L" and e.start == pytest.approx(10, abs=.1) and e.end == pytest.approx(13, abs=.1)
    drag(w, "Leg L", e.end, 15)
    assert s.events[e.id].end == pytest.approx(15, abs=.1)
    w.delete(); assert not s.events
    w.undo_a.trigger(); w.undo_a.trigger()
    assert s.events[e.id].end == e.end
    w.undo_a.trigger(); assert not s.events
    w.redo_a.trigger(); assert s.events[e.id] == e
    assert len(s.audit) >= 7

def test_refuses_wrong_marks(w):
    drag(w, "SpO2", 10, 13); assert not w.s.events          # LM on a non-leg signal
    drag(w, "Leg L", 10, 10.3); assert not w.s.events        # shorter than 0.5 s
    drag(w, "Leg L", 10, 13)
    drag(w, "Leg L", 16, 12); assert len(w.s.events) in (1,)  # overlap on the same leg
    drag(w, "Leg R", 11, 14); assert w.s.result().summary["bilateral"] == 1

def test_other_event_types_on_other_signals(w):
    w.tool.setCurrentIndex(w.tool.findData("OA"))
    drag(w, "Airflow", 5, 18)
    w.tool.setCurrentIndex(w.tool.findData("RLS"))
    drag(w, "Leg R", 20, 24)
    assert sorted(e.type for e in w.s.events.values()) == ["OA", "RLS"]
    assert w.s.result().summary["LM"] == 0                   # the RLS label never counts as an LM

def test_run_review_rerun(w, app, edf):
    w.run_algo(); wait(app, w)
    n = len(w.s.events); assert n == 47
    es = w.s.sorted()
    w.canvas.select(es[0]); w.review("accepted")
    w.canvas.select(w.s.sorted()[1]); w.review("rejected")
    w.run_algo(); wait(app, w)                               # reviewed marks survive, nothing doubles
    st = [e.status for e in w.s.sorted()]
    assert len(st) == n and st[0] == "accepted" and st[1] == "rejected"
    w.undo_a.trigger(); assert w.s.sorted()[1].status == "rejected"
    assert not w.problems

def test_compare_and_average(w, app, edf):
    w.compare(); assert w.problems; w.problems.clear()
    w.s.swap("x", (), [e for e in edf[1]])
    w.compare(); wait(app, w)
    rows = {w.cmp.item(i, 0).text(): w.cmp.item(i, 4).text() for i in range(w.cmp.rowCount())}
    assert len(rows) == 6 and rows["smoothed envelope"] == "100%"      # 3 leg, breathing, oxygen, arousal
    for i in range(6):
        w.avg.setCurrentIndex(i); w.average(); wait(app, w)
        w.heat.grab()
    assert not w.problems

def test_linked_signals_show_oxygen_drop(w, edf):
    w.s.swap("x", (), list(edf[1]))
    e = next(e for e in w.s.sorted() if e.type == "OA")
    w.canvas.select(e, show=True); w.show_tab(w.linked_page); w.refresh_panels()
    row = {w.link.item(i, 0).text(): w.link.item(i, 4).text() for i in range(w.link.rowCount())}
    assert len(row) == 64
    assert row["SpO2"] == "lowest 90 (-6)" and "smaller" in row["Airflow"] and row["Thorax"] == "about the same"

def test_save_load_export(w, app, edf, tmp_path):
    w.s.swap("x", (), list(edf[1]))
    a = w.s.result().summary
    assert w.save()
    t = M.Session(w.s.rec.path)
    assert t.result().summary == a and len(t.audit) == len(w.s.audit)
    w.s.export_csv(tmp_path / "o.csv")
    r = list(csv.DictReader(open(tmp_path / "o.csv", encoding="utf-8-sig")))
    assert len(r) == len(edf[1]) and {"nrrPLM", "rrPLM", "non-CLM"} <= {x["class"] for x in r}
    M.report.save_pdf(w.s, tmp_path / "r.pdf")
    assert (tmp_path / "r.pdf").read_bytes()[:4] == b"%PDF"

def test_csv_import_round_trip(w, edf, tmp_path):
    (tmp_path / "i.csv").write_text("start,duration,type,channel\n100,2,Limb Movement (Left),\n300,30,Stage N2,\n400,15,Obstructive Apnea,Airflow\n9,1,Mystery,\n")
    ev, st, skip = w.s.import_csv(tmp_path / "i.csv")
    assert [e.type for e in ev] == ["LM", "OA"] and ev[0].side == "L" and ev[0].channel == "Leg L"
    assert st == {10: "N2"} and list(skip) == ["Mystery"]
    w.undo_a.trigger(); assert not w.s.events

def test_views_stages_windows(w, app):
    for i in range(w.view.count()):
        w.view.setCurrentIndex(i); w.apply_view(); w.canvas.grab()
    w.stage("N3"); assert w.s.stages[0] == "N3" and w.canvas.t0 == 30
    for i in range(w.win.count()):
        w.win.setCurrentIndex(i); w.canvas.grab()
    for k in ("raw",): w.flag(k, True); w.canvas.grab()
    w.flag("notch", 50); w.canvas.grab()
    w.canvas.goto(1e9); w.canvas.grab(); w.page(1); w.canvas.goto(-5); assert w.canvas.t0 == 0

def test_user_algorithm_and_broken_one(w, app):
    f = w.folder()
    src = (f / "_example.py").read_text()
    (f / "mine.py").write_text(src); (f / "broken.py").write_text("import nothing_here")
    try:
        w.load_algorithms()
        assert "my_detector" in w.algos and "broken.py" in w.problems[0][1]
    finally:
        (f / "mine.py").unlink(); (f / "broken.py").unlink()

def test_keys_stay_in_number_boxes_and_lists(w, app, edf):
    w.s.swap("x", (), [e.edit(status="auto") for e in edf[1]])
    e = w.s.sorted()[0]; w.canvas.select(e)
    w.activateWindow(); w.show_tab(w.algo_page); app.processEvents()
    b = next(iter(w.boxes.values())); b.setFocus(); b.selectAll()
    n = len(w.s.audit)
    for k in (Qt.Key.Key_1, Qt.Key.Key_2, Qt.Key.Key_Return):
        QTest.keyClick(b, k)
    assert b.value() == 12 and len(w.s.audit) == n
    QTest.keyClick(b, Qt.Key.Key_Up); assert b.value() > 12
    w.canvas.setFocus()
    QTest.keyClick(w.canvas, Qt.Key.Key_Return)              # on the traces, Return accepts
    assert w.s.events[e.id].status == "accepted"


def test_stager_compare_and_fill(w, app, edf):
    w.run_stager(); wait(app, w)
    st = w.s.algo_staging()
    assert st and len(st.stages) == len(w.s.stages) and all(st.reasons)
    assert w.s.stages == list(edf[2])                        # the doctor's stages are untouched
    w.refresh_panels()
    cp = w.compare_panel
    assert "kappa" in cp.summary.text() and cp.diffs.rowCount() == len(w.s.stages) - sum(
        a == b for a, b in zip(w.s.stages, st.stages))
    if cp.diffs.rowCount():
        cp.go(0, 0); assert int(w.canvas.t0 // 30) == cp.diffs.item(0, 0).data(Qt.ItemDataRole.UserRole)
    w.s.set_stages({0: "?", 1: "?"})
    w.copy_stages(); assert w.s.stages[:2] == st.stages[:2]
    w.undo_a.trigger(); assert w.s.stages[:2] == ["?", "?"]
    assert not w.problems

def test_epoch_labels_and_notes(w, app):
    w.show_tab(w.epoch_panel); w.goto_epoch(4); app.processEvents()
    p = w.epoch_panel
    p.checks["Uncertain"].setChecked(True)
    p.custom.setText("Check video"); p.labels_changed()
    p.note.setPlainText("Spindle at 12 s, K-complex at 20 s"); p.save_note()
    assert w.s.epoch_labels[4] == ["Check video", "Uncertain"] and w.s.epoch_notes[4].startswith("Spindle")
    w.canvas.grab()                                            # ruler draws labels and the note mark
    QTest.keyClicks(p.note, "W2")                              # typing in a note does not stage the epoch
    assert w.s.stages[4] == "W"
    w.undo_a.trigger(); assert 4 not in w.s.epoch_notes

def test_versions_chain_diff_restore(w, app, tmp_path):
    vp = w.versions_panel
    vp.msg.setText("first pass"); vp.commit()
    w.s.set_stages({0: "N3"}); w.s.set_epoch_note(0, "slow waves")
    vp.msg.setText("second read"); vp.commit()
    vs = w.s.versions()
    assert [v.message for v in vs] == ["first pass", "second read"] and all(v.ok for v in vs)
    assert vs[1].parent == vs[0].hash
    w.s.restore(vs[0]); assert w.s.stages[0] == "W" and 0 not in w.s.epoch_notes
    w.undo_a.trigger(); assert w.s.stages[0] == "N3"
    from psgleg import versions
    d = versions.diff(vs[0].state, vs[1].state)
    assert d["stages_changed"] == 1 and d["notes_changed"] == 1
    f = sorted(w.s.versions_dir.glob("v*.json"))[0]            # tampering breaks the chain
    f.write_text(f.read_text().replace("first pass", "edited later"))
    assert [v.ok for v in w.s.versions()] == [False, False]
    vp.refresh(); assert "broken" in vp.chain.text()

def test_save_load_v2_and_epoch_csv(w, app, tmp_path):
    w.run_stager(); wait(app, w)
    w.s.set_epoch_labels(2, ["Artefact"]); w.s.set_epoch_note(2, "electrode pop")
    w.s.add_ai_note("epoch explanation", "test-model", "text", 2); w.s.set_report_summary("All normal.")
    assert w.save()
    t = M.Session(w.s.rec.path)
    assert t.epoch_labels == {2: ["Artefact"]} and t.epoch_notes == {2: "electrode pop"}
    assert t.algo_staging().stages == w.s.algo_staging().stages and t.report_summary == "All normal."
    t.export_epochs_csv(tmp_path / "e.csv")
    r = list(csv.DictReader(open(tmp_path / "e.csv", encoding="utf-8-sig")))
    assert len(r) == len(t.stages) and r[2]["labels"] == "Artefact" and r[2]["reason"]
    assert "Summary" in M.report.document(t).toPlainText() and "kappa" in M.report.document(t).toPlainText()

def test_ai_panel_without_and_with_model(w, app, monkeypatch):
    from psgleg import ai
    w.run_stager(); wait(app, w)
    sent = {}
    def fake(prompt, model=None, host=None):
        sent["prompt"] = prompt
        return "Delta dominates; check for slow waves."
    monkeypatch.setattr(ai, "ask", fake)
    w.goto_epoch(10); w.ai_panel.explain_epoch(); wait(app, w)
    assert "Epoch 11" in sent["prompt"] and "night.edf" not in sent["prompt"]     # no file name to the model
    assert w.ai_panel.out.toPlainText().startswith("Delta") and w.s.ai_notes[-1]["epoch"] == 10
    w.ai_panel.add_to_note(); assert "[AI draft, reviewed]" in w.s.epoch_notes[10]
    w.ai_panel.draft_report(); wait(app, w)
    w.ai_panel.use_in_report(); assert w.s.report_summary.startswith("Delta")
    def down(prompt, model=None, host=None):
        raise ai.AiError("No local AI model is reachable")
    monkeypatch.setattr(ai, "ask", down)
    w.ai_panel.explain_epoch(); wait(app, w)
    assert w.problems and "reachable" in w.problems[-1][1]
