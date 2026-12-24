"""Feedback links and update check, without going online."""
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from test_app import app, edf, w                  # fixtures
from PyQt6 import QtWidgets
from psgleg import __version__, online


def test_versions_and_links():
    assert online.newer("v0.10.0", "0.9.1") and not online.newer("v0.3.0", "0.3.0") and not online.newer("v0.2.9", "0.3.0")
    for k, f in online.FORMS.items():
        q = parse_qs(urlparse(online.feedback_url(k)).query)
        assert set(q) == {"template", "version"} and q["version"][0].startswith(__version__)      # nothing else leaves the app
        assert (Path(__file__).parents[1] / ".github/ISSUE_TEMPLATE" / f).exists()

def test_update_messages(w, monkeypatch):
    asked, opened = [], []
    B = QtWidgets.QMessageBox
    monkeypatch.setattr(B, "question", lambda *a, **k: asked.append(a[2]) or B.StandardButton.Yes)
    monkeypatch.setattr(w, "browse", opened.append)
    monkeypatch.setattr(online, "check", lambda p, done: done("v99.0.0", ""))
    w.check_updates(); assert "99.0.0" in asked[0] and opened == [online.HOME + "/releases/latest"]
    monkeypatch.setattr(online, "check", lambda p, done: done(None, "offline"))
    w.check_updates(quiet=True); assert not w.problems
    w.check_updates(); assert w.problems[-1][1] == "offline"
    assert not w.auto_update.isChecked()            # off until the doctor turns it on
