"""Zoom, numbered epochs and events, and the explained AASM stager."""
import csv
import numpy as np
import pytest
from test_app import app, edf, w, wait, drag       # fixtures
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtTest import QTest
from psgleg import aasm, main as M
from psgleg.compare import stage_agreement
from psgleg.edf import Recording
from psgleg.epochs import EPOCH

P = {q.key: q.default for q in aasm.PARAMS}
Mod, Btn = QtCore.Qt.KeyboardModifier, QtCore.Qt.MouseButton


def wheel(c, x, y, dy, mod):
    p = QtCore.QPointF(x, y)
    c.wheelEvent(QtGui.QWheelEvent(p, c.viewport().mapToGlobal(p), QtCore.QPoint(), QtCore.QPoint(0, dy), Btn.NoButton, mod,
                                   QtCore.Qt.ScrollPhase.NoScrollPhase, False))

def test_zoom_keeps_the_moment_under_the_pointer(w, app):
    c = w.canvas
    c.goto(300)
    x = M.RULER and 138 + c.plot_w() * .7
    t = c.t_of(x)
    wheel(c, x, 200, 120, Mod.ControlModifier)
    assert c.win < 30 and c.t_of(x) == pytest.approx(t, abs=.02)
    for _ in range(60): wheel(c, x, 200, 120, Mod.ControlModifier)
    assert c.win == .5 and c.t_of(x) == pytest.approx(t, abs=.02); c.grab()
    for _ in range(90): wheel(c, x, 200, -120, Mod.ControlModifier)
    assert c.win > 1800 and c.t0 >= 0; c.grab()
    w.zoom_reset(); assert c.win == 30 and c.t0 % 30 == 0 and w.win.currentData() == 30
    c.zoom(1.5); assert w.win.currentIndex() == -1 and w.win.placeholderText() == "20.0 s"
    w.win.setCurrentIndex(w.win.findData(60)); assert c.win == 60

def test_pinch_zooms(w, app):
    c = w.canvas; c.goto(300)
    p = QtCore.QPointF(500, 200); t = c.t_of(500)
    app.sendEvent(c.viewport(), QtGui.QNativeGestureEvent(QtCore.Qt.NativeGestureType.ZoomNativeGesture, QtGui.QPointingDevice.primaryPointingDevice(),
                  2, p, p, c.viewport().mapToGlobal(p), .2, QtCore.QPointF()))
    assert c.win < 30 and c.t_of(500) == pytest.approx(t, abs=.02)

def test_drag_to_zoom_marks_nothing(w):
    w.zoom_a.setChecked(True)
    drag(w, "Leg L", 10, 14)
    assert not w.s.events and w.canvas.win == pytest.approx(4, abs=.2) and w.canvas.t0 == pytest.approx(10, abs=.1)
    w.zoom_a.setChecked(False); drag(w, "Leg L", 11, 12)
    assert len(w.s.events) == 1

def test_enlarge_one_signal_and_back(w, app):
    c = w.canvas
    n, lane = len(c.visible), c.lane
    QTest.mouseDClick(c.viewport(), Btn.LeftButton, pos=QtCore.QPoint(60, M.RULER + 3 * lane + lane // 2))
    assert len(c.visible) == 1 and c.lane > 10 * lane
    assert sum(i.checkState(0) == QtCore.Qt.CheckState.Checked for i in w.items()) == 1; c.grab()
    lab = c.visible[0]; g = c.gain.get(lab, 1)
    wheel(c, 400, 200, 120, Mod.AltModifier); assert c.gain[lab] > g          # Option and scroll: signal height
    QTest.mouseDClick(c.viewport(), Btn.LeftButton, pos=QtCore.QPoint(60, 200))
    assert len(c.visible) == n and c.lane == lane

def test_events_are_numbered_and_grouped_by_epoch(w, app, edf, tmp_path):
    w.s.swap("x", (), list(edf[1]))
    num = w.s.event_numbers()
    legs = [e for e in w.s.sorted() if e.type == "LM"]
    assert [num[e.id] for e in legs] == list(range(1, len(legs) + 1))
    w.show_tab(w.events_page); w.refresh_panels()
    heads = [w.list.item(i, 0) for i in range(w.list.rowCount()) if w.list.item(i, 0).data(QtCore.Qt.ItemDataRole.UserRole + 1) is not None]
    assert len(heads) == len({int(e.start // EPOCH) for e in edf[1]}) and heads[0].text().startswith("Epoch 12  ·  N2")
    assert w.list.rowCount() == len(heads) + len(edf[1])
    w.on_epoch_row(0, 0); assert w.canvas.t0 == 11 * 30
    w.s.set_status([legs[0]], "rejected")
    assert legs[0].id not in w.s.event_numbers() and w.s.event_numbers()[legs[1].id] == 1
    w.s.export_csv(tmp_path / "o.csv")
    r = list(csv.DictReader(open(tmp_path / "o.csv", encoding="utf-8-sig")))
    assert r[1]["number"] and int(r[1]["epoch"]) == int(float(r[1]["start"]) // 30) + 1
    for k in (30, 120, 600): w.win.setCurrentIndex(w.win.findData(k)); w.canvas.grab(); w.overview.grab()

def test_waves_are_found_where_they_are():
    g = np.random.default_rng(1); t = np.arange(600 * 100) / 100
    x = g.normal(0, 4, len(t))
    for s in (100, 200, 300):
        i = (t >= s) & (t < s + 1); x[i] += 25 * np.sin(2 * np.pi * 13.5 * t[i])              # spindles
    sp = aasm.find_spindles(x, 2.2)
    assert len(sp) == 3 and np.allclose(sp[:, 0], (100, 200, 300), atol=.3)
    y = g.normal(0, 4, len(t)); i = (t >= 50) & (t < 51); y[i] -= 100 * np.sin(2 * np.pi * (t[i] - 50))
    k = aasm.find_k(y, 75); assert len(k) == 1 and abs(k[0][0] - 50) < .4
    i = (t >= 400) & (t < 420); y[i] -= 60 * np.sin(2 * np.pi * 1 * t[i])                      # a run of slow waves is no K-complex
    assert len(aasm.find_k(y, 75)) == 1 and aasm.share(aasm.find_slow(y, 75), 20)[13] > .5

def feat(**kw):
    d = dict(delta=.6, theta=.2, alpha=.1, sigma=.05, beta=.05, slow_waves=0.0, alpha_rhythm=0.0, spindles=[0, 0], k=[0, 0], rem=0,
             chin=4.0, fast=-1.0, size=8.0)
    d.update(kw); return d

def test_aasm_rules_in_order():
    tone = dict(chin=1.0)
    night = [feat(alpha_rhythm=.8), feat(), feat(spindles=[0, 1]), feat(), feat(slow_waves=.19), feat(slow_waves=.2), feat(k=[1, 0]),
             feat(**tone), feat(rem=5, **tone), feat(**tone), feat(spindles=[1, 0], rem=5, **tone)]
    st, why, _ = aasm.decide(night, P)
    #      alpha  none  spindle late counts for the next   19 % is not N3   relaxed run-up to REM, REM, REM goes on, spindle ends it
    assert st == ["W", "N1", "N1", "N2", "N2", "N3", "N2", "R", "R", "R", "N2"] and all(why)
    c = aasm.criteria(night, 3, st, P)
    assert c["N2"][0][0] and "last half of the epoch before" in c["N2"][0][2] and not c["N3"][0][0]
    assert "slow waves" in aasm.why_not(c, "N3").lower()

def test_flat_or_missing_chin_is_said_not_guessed():
    for chin in (None, 1.1):
        night = [feat(chin=chin, rem=5)] * 3
        night = [dict(f) for f in night]
        st, why, conf = aasm.decide(night, P)
        assert st == ["R"] * 3 and "cannot be checked" in why[0] and conf[0] <= .4
        assert aasm.criteria(night, 1, st, P)["R"][0][0] is None

def test_every_stage_on_the_demo_has_a_met_rule(edf):
    s = aasm.AasmStager().run(Recording(edf[0]), P)
    for i, x in enumerate(s.stages):
        c = aasm.criteria(s.features, i, s.stages, P)
        assert any(ok for ok, _, _ in c[x]), (i, x)
        assert set(c) == set(aasm.STAGES)
    assert stage_agreement(edf[2], s.stages).epochs == len(edf[2])

def test_stage_panel(w, app):
    p = w.stage_panel
    w.show_tab(p); app.processEvents(); assert "Run the AASM stager" in p.text.toPlainText()
    w.run_stager(); wait(app, w)
    assert w.on_tab(p) and w.s.algo_staging().algo == "stage_aasm"
    w.goto_epoch(45); app.processEvents()
    t = p.text.toPlainText()
    assert t.count("Why not") == 4 and "chosen" in t and "Epoch 46" in p.head.text()
    if p.found.rowCount():
        p.zoom(0, 0); assert w.canvas.win < 30; w.canvas.grab()
    p.number.setValue(12); assert w.canvas.t0 <= 11 * 30 < w.canvas.t0 + w.canvas.win
    assert not w.problems
