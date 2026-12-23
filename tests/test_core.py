import numpy as np, pytest
from psgleg.events import Event
from psgleg.rules import analyse
from psgleg.edf import Recording, write_edf, guess_role, EdfError
from psgleg import algorithms as A
from psgleg.demo import make_demo


def lm(s, d=2.0, side="L"): return Event("LM", s, s + d, "Leg " + side, side)
def oa(e): return Event("OA", e - 10, e)
def run(ev, stages=("N2",) * 40): return analyse(ev, list(stages))
S = lambda ev, **k: run(ev, **k).summary


def test_bilateral_gap_limit():
    assert S([lm(10), lm(12.49, side="R")])["LM"] == 1
    assert S([lm(10), lm(12.5, side="R")])["LM"] == 2      # exactly 0.5 s: separate
    assert S([lm(10), lm(12.2)])["LM"] == 2                # same leg never combines

def test_float_noise_at_limit():
    assert S([lm(0.1, 0.7), Event("LM", 0.1 + 0.7 + 0.5, 3, "Leg R", "R")])["LM"] == 2

def test_clm_limits():
    assert S([lm(10, 10)])["CLM"] == 1
    assert S([lm(10, 10.01)])["CLM"] == 0
    assert S([lm(10, .49)])["LM"] == 0
    assert S([lm(10, 8), lm(17, 8, "R")])["CLM"] == 1      # 15 s exactly
    assert S([lm(10, 8), lm(17, 8.1, "R")])["CLM"] == 0

def test_bilateral_max_four_parts():
    alt = [lm(10 + 1.2 * i, 1, "LR"[i % 2]) for i in range(5)]
    assert S(alt[:4])["CLM"] == 1 and S(alt)["LM"] == 1 and S(alt)["CLM"] == 0

def test_sequence_needs_four_and_imi_limits():
    assert S([lm(10 + 20 * i) for i in range(3)])["PLMS+rr"] == 0
    assert S([lm(10 + 20 * i) for i in range(4)])["PLMS+rr"] == 4
    assert S([lm(10 + 10 * i) for i in range(4)])["PLMS+rr"] == 4
    assert S([lm(10 + 90 * i) for i in range(4)])["PLMS+rr"] == 4
    assert S([lm(10 + 9.9 * i) for i in range(4)])["PLMS+rr"] == 0
    assert S([lm(10 + 90.1 * i) for i in range(4)])["PLMS+rr"] == 0

def test_fig5b_event_after_short_interval_can_start_new():
    t = [10, 36, 60, 78, 85, 105, 125, 145]                # 78->85 is short
    r = run([lm(x) for x in t])
    assert [m.plm_incl for m in r.moves] == [1] * 4 + [2] * 4

def test_non_clm_ends_sequence_and_next_has_no_imi():
    r = run([lm(10), lm(33), lm(60), lm(81, 12), lm(110)])
    assert r.summary["PLMS+rr"] == 0 and r.moves[-1].imi_incl is None

def test_sequence_crosses_sleep_wake():
    s = S([lm(5 + 20 * i) for i in range(4)], stages=["N2", "W", "W"])
    assert s["PLMS+rr"] == 2 and s["PLMWI+rr"] == pytest.approx(2 / (60 / 3600))

def test_resp_window():
    end = 100.0
    for start, dur, want in [(97, 1, 1), (96.9, 1, 0), (110.25, 1, 1), (110.26, 1, 0)]:
        assert S([oa(end), lm(start, dur)])["rrCLMS"] == want, start

def test_fig6c():
    ev = [lm(x) for x in (20, 40, 60, 80, 100)] + [oa(40), oa(80)]
    s = S(ev)
    assert (s["PLMS+rr"], s["rrPLMS"], s["PLMS-rr"]) == (5, 2, 0)

def test_excluding_can_find_plm_that_including_misses():
    # respiratory-related movements 7 s after each true one break the series only when included
    ev = [lm(20 + 40 * i, 1) for i in range(4)] + [lm(27 + 40 * i, 1) for i in range(4)] + [oa(26 + 40 * i) for i in range(4)]
    s = S(ev)
    assert s["PLMS-rr"] == 4 and s["PLMS+rr"] == 0

def test_arousal_gap():
    f = lambda a, b: run([lm(10), Event("AROUSAL", a, b)]).moves[0].arousal
    assert f(12.4, 16) and not f(12.5, 16) and f(5, 9.6) and not f(5, 9.5)

def test_rejected_ignored_and_no_stage_no_index():
    r = analyse([lm(10 + 20 * i).edit(status="rejected") for i in range(5)])
    assert r.summary["LM"] == 0 and r.summary["PLMSI-rr"] is None

def test_imi_histogram():
    assert run([lm(10), lm(30), lm(35), lm(130)]).imi_hist == [20, 5]

def test_roles():
    for lab, role in {"LAT": "Leg L", "RAT": "Leg R", "Leg/L": "Leg L", "PLMr": "Leg R", "LLEG": "Leg L", "EMG Tib R": "Leg R",
                      "Leg 1": "Leg L", "LEG": "Leg L+R", "EEG C4-M1": "EEG", "C3-A2": "EEG", "LOC": "EOG", "Chin 1": "Chin EMG",
                      "SaO2": "SpO2", "THOR RES": "Thorax", "ABDO RES": "Abdomen", "NEW AIR FLOW": "Airflow", "H.R.": "Pulse", "CPAP Pressure": "Other", "RIP Flow": "Other",
                      "ECG II": "ECG", "Pulse": "Pulse", "Snore": "Snore", "Position": "Position"}.items():
        assert guess_role(lab) == role, lab

@pytest.fixture(scope="session")
def demo(tmp_path_factory):
    p = tmp_path_factory.mktemp("d") / "demo.edf"
    ev, st = make_demo(p)
    return p, ev, st

def test_reader_matches_pyedflib(demo):
    import pyedflib
    rec = Recording(demo[0])
    assert len(rec.channels) == 64
    with pyedflib.EdfReader(str(demo[0])) as f:
        for i in (0, 34, 40, 45, 63):
            c = rec.channels[i]
            t0, x = rec.read(c.label, 100.3, 131.7)
            a = int(round(t0 * c.fs))
            np.testing.assert_allclose(x, f.readSignal(i, a, len(x)) * c.scale, atol=.01, rtol=1e-3)

def test_units_to_microvolt(tmp_path):
    x = np.sin(np.arange(2000) / 5)
    write_edf(tmp_path / "a.edf", [("Leg L", "mV", 200, x * .05), ("Leg R", "V", 200, x * 50e-6)])
    r = Recording(tmp_path / "a.edf")
    assert r.read("Leg L")[1].max() == pytest.approx(50, rel=.03)

def test_bad_files(tmp_path):
    (tmp_path / "x.edf").write_bytes(b"hello" * 100)
    with pytest.raises(EdfError): Recording(tmp_path / "x.edf")

def test_truncated_file(demo, tmp_path):
    b = demo[0].read_bytes()
    (tmp_path / "t.edf").write_bytes(b[:len(b) // 2])
    r = Recording(tmp_path / "t.edf")
    assert r.truncated and 0 < r.duration < 40 * 60

@pytest.mark.parametrize("cls,types,se,pp", [
    (A.LmEnvelope, ("LM",), .9, .9), (A.LmPeak, ("LM",), .9, .8), (A.LmTeager, ("LM",), .9, .9),
    (A.Resp, ("OA", "CA", "MA", "HYP"), .8, .8), (A.Desat, ("DESAT",), .8, .8), (A.Arousal, ("AROUSAL",), .8, .8)])
def test_detectors_on_demo(demo, cls, types, se, pp):
    rec, a = Recording(demo[0]), cls()
    got = a.run(rec, {p.key: p.default for p in a.params})
    r = A.agreement(got, [e for e in demo[1] if e.type in types])
    print(cls.id, r)
    assert r["sensitivity"] >= se and r["precision"] >= pp


def test_stager_on_demo_explains_every_epoch(demo):
    from psgleg.staging import RuleStager
    from psgleg.compare import stage_agreement
    a = RuleStager()
    st = a.run(Recording(demo[0]), {p.key: p.default for p in a.params})
    g = stage_agreement(demo[2], st.stages)
    assert len(st.stages) == len(demo[2]) and all(st.reasons) and g.accuracy >= .75
    for s in ("W", "N3", "R"):                      # the stages with clear signs on the demo
        assert g.per_stage[s]["recall"] >= .9, s
    assert "Slow waves" in st.reasons[demo[2].index("N3")]

def test_kappa_and_architecture():
    from psgleg.compare import cohen_kappa, stage_agreement, architecture
    assert cohen_kappa([("W", "W"), ("N2", "N2")]) == 1
    assert cohen_kappa([("W", "N2"), ("N2", "W")]) < 0
    g = stage_agreement(["W", "N2", "?", "R"], ["W", "N3", "N2", "R"])
    assert g.epochs == 3 and g.agree == 2 and g.disagreements == [1]
    a = architecture(["W", "W", "N1", "N2", "N2", "R", "W"])
    assert a["TST_min"] == 2 and a["latency_min"] == 1 and a["REM_latency_min"] == 1.5 and a["SE"] == 2 / 3.5
