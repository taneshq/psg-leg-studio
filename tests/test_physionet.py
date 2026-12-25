"""Channel names used by two open PhysioNet databases: CAP (Italian) and St Vincent's University Hospital."""
import numpy as np
import pytest
from psgleg import aasm, algorithms, staging
from psgleg.edf import NO_SCALE, Recording, guess_role, write_edf

NAMES = {
    "Leg L": ["TIB Sx", "SX1-SX2"], "Leg R": ["TIB Dx", "DX1-DX2", "Dx1-DX2"], "Chin EMG": ["EMG1-EMG2", "EMG"],
    "Airflow": ["Flusso", "TERMISTORE", "Flow"], "Thorax": ["TORACE", "ribcage"], "Abdomen": ["ADDDOME", "ADDOME", "abdo"],
    "EOG": ["ROC-LOC", "LOC-ROC", "Lefteye", "RightEye"], "SpO2": ["SAO2", "SpO2"], "Pulse": ["HR", "Pulse"], "Snore": ["MIC"],
    "Position": ["Position", "Posizione", "BodyPos"], "ECG": ["ECG1-ECG2", "ECG"], "EEG": ["Fp2-F4", "C4-A1", "C3A2", "C4A1", "F8-T4"],
}


@pytest.mark.parametrize("role,label", [(r, n) for r, names in NAMES.items() for n in names])
def test_names(role, label):
    assert guess_role(label) == role


def test_no_voltage_scale(tmp_path):
    """St Vincent's files give EEG as 0 to 1 "NV". Real microvolts are lost, so nothing that needs them may run."""
    rng = np.random.default_rng(1)
    x = rng.random(128 * 120)
    write_edf(tmp_path / "a.edf", [("C3A2", "NV", 128, x), ("TIB Sx", "NV", 128, x), ("C4-A1", "uV", 128, x * 100)])
    r = Recording(tmp_path / "a.edf")
    assert [c.unit for c in r.channels] == [NO_SCALE, NO_SCALE, "µV"]
    assert np.ptp(r.read("C3A2")[1]) > .9              # still drawn, in the file's own numbers
    with pytest.raises(ValueError, match="8 µV"):
        algorithms.leg_channels(r)
    r.channels.pop()
    for a in (aasm.AasmStager(), staging.RuleStager()):
        with pytest.raises(ValueError, match="voltage scale"):
            a.run(r, {q.key: q.default for q in a.params})


def test_leg_filtered_below_emg(tmp_path):
    x = np.random.default_rng(1).normal(0, 30, 128 * 60)
    p = tmp_path / "a.edf"
    write_edf(p, [("TIB Sx", "uV", 128, x), ("TIB Dx", "uV", 128, x)])
    assert len(algorithms.leg_channels(Recording(p))) == 2
    b = bytearray(p.read_bytes()); at = 256 + 136 * 2
    b[at:at + 160] = ("LP:20.00Hz HP:1.00Hz".ljust(80) * 2).encode()
    p.write_bytes(b)
    with pytest.raises(ValueError, match="20 Hz low-pass"):
        algorithms.leg_channels(Recording(p))


def test_slow_waves_on_ear_referenced_lead(tmp_path):
    x = np.random.default_rng(1).normal(0, 30, 128 * 60)
    write_edf(tmp_path / "a.edf", [(n, "uV", 128, x) for n in ("Fp2-F4", "F4-C4", "C4-P4", "P4-O2", "C4-A1")])
    r = Recording(tmp_path / "a.edf")
    assert aasm.pick(r, r"\bf[34]\b", ear=True).label == "C4-A1" and staging.pick_eeg(r, 1)[0].label == "C4-A1"
    write_edf(tmp_path / "b.edf", [(n, "uV", 128, x) for n in ("EEG Fpz-Cz", "EEG Pz-Oz")])
    assert staging.pick_eeg(Recording(tmp_path / "b.edf"), 1)[0].label == "EEG Fpz-Cz"
