"""Save case: the doctor's conclusion, a version of the scoring, and a de-identified copy if allowed."""
from __future__ import annotations
from pathlib import Path
from .qt import QtWidgets
from .casefile import CONCLUSIONS, SURE
from .panels import label


class CaseDialog(QtWidgets.QDialog):
    def __init__(self, parent, s, folder):
        super().__init__(parent)
        self.setWindowTitle("Save case"); self.setMinimumWidth(520)
        c, v = s.case, QtWidgets.QVBoxLayout(self)
        f = QtWidgets.QFormLayout()
        self.conclusion, self.sure = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        for k, t in CONCLUSIONS.items():
            self.conclusion.addItem(t, k)
        for k in SURE:
            self.sure.addItem(k.capitalize() or "Not stated", k)
        self.conclusion.setCurrentIndex(max(0, self.conclusion.findData(c.get("conclusion", ""))))
        self.sure.setCurrentIndex(max(0, self.sure.findData(c.get("confidence", ""))))
        self.text = QtWidgets.QPlainTextEdit(c.get("text", "")); self.text.setMaximumHeight(90)
        self.text.setPlaceholderText("What decided it, and what an algorithm should have noticed.")
        f.addRow("Leg movements are", self.conclusion); f.addRow("How sure", self.sure); f.addRow("Your reasoning", self.text)
        v.addLayout(f)
        waiting = sum(e.status == "auto" for e in s.events.values())
        unstaged = s.stages.count("?")
        left = [t for n, t in ((waiting, f"{waiting} algorithm marks are not reviewed"), (unstaged, f"{unstaged} epochs are not staged")) if n]
        if left:
            v.addWidget(label("Still open: " + " and ".join(left) + ". You can save now and come back."))
        v.addWidget(label(f"<b>For you</b><br>Everything is saved next to the recording, as a new version in {s.versions_dir.name}."))
        self.share = QtWidgets.QGroupBox("Also make a copy for improving the algorithms")
        self.share.setCheckable(True); self.share.setChecked(False)
        g = QtWidgets.QVBoxLayout(self.share)
        g.addWidget(label("One zip file on this Mac. It leaves out the file name, patient fields, recording date, your name "
                          "and the change log. The app does not send it anywhere."))
        self.allowed = QtWidgets.QCheckBox("This recording may be used for this purpose (patient or site has agreed)")
        self.signals = QtWidgets.QCheckBox("Include the signals"); self.signals.setChecked(True)
        self.notes = QtWidgets.QCheckBox("Include my notes and custom labels (I checked that they name nobody)")
        self.folder = label(str(folder)); b = QtWidgets.QPushButton("Change folder…"); b.clicked.connect(self.pick)
        r = QtWidgets.QHBoxLayout(); r.addWidget(self.folder, 1); r.addWidget(b)
        for w in (self.allowed, self.signals, self.notes):
            g.addWidget(w)
        g.addLayout(r)
        v.addWidget(self.share)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Save | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.ok = bb.button(QtWidgets.QDialogButtonBox.StandardButton.Save); self.ok.setText("Save case")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.share.toggled.connect(self.check); self.allowed.toggled.connect(self.check)

    def check(self, *_):
        self.ok.setEnabled(not self.share.isChecked() or self.allowed.isChecked())

    def pick(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder for shared cases", self.folder.text())
        if d:
            self.folder.setText(d)

    def values(self):
        return dict(conclusion=self.conclusion.currentData(), confidence=self.sure.currentData(), text=self.text.toPlainText().strip())

    def sharing(self):
        """None, or how to make the copy."""
        if not (self.share.isChecked() and self.allowed.isChecked()):
            return None
        return dict(folder=Path(self.folder.text()), signals=self.signals.isChecked(), notes=self.notes.isChecked())
