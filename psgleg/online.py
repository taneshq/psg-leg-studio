"""The app's only contact with the internet: feedback forms and new versions, both on GitHub, both on request.

Feedback opens a form in the browser with the app and macOS version filled in. The doctor writes and sends it there.
The update check asks GitHub for the newest release number. No recording, scoring or note is ever sent.
"""
from __future__ import annotations
import json, platform, re
from urllib.parse import urlencode
from .qt import QtCore
from . import __version__

REPO = "taneshq/psg-leg-studio"
HOME = f"https://github.com/{REPO}"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
FORMS = {"problem": "problem.yml", "scoring": "scoring.yml", "idea": "idea.yml"}


def feedback_url(kind):
    system = f"macOS {platform.mac_ver()[0]} ({platform.machine()})" if platform.mac_ver()[0] else platform.system()
    return f"{HOME}/issues/new?" + urlencode({"template": FORMS[kind], "version": f"{__version__}, {system}"})


def numbers(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def newer(tag, now=__version__):
    return numbers(tag) > numbers(now)


def check(parent, done):
    """Calls done(tag or None, error text) when GitHub has answered."""
    from PyQt6 import QtNetwork
    net = QtNetwork.QNetworkAccessManager(parent)
    q = QtNetwork.QNetworkRequest(QtCore.QUrl(LATEST))
    q.setHeader(QtNetwork.QNetworkRequest.KnownHeaders.UserAgentHeader, "PSG-Leg-Studio")
    q.setTransferTimeout(10000)
    r = net.get(q)

    def end():
        try:
            if r.error() != QtNetwork.QNetworkReply.NetworkError.NoError:
                return done(None, r.errorString())
            done(str(json.loads(bytes(r.readAll()))["tag_name"]), "")
        except (ValueError, KeyError, TypeError):
            done(None, "GitHub's answer could not be read.")
        finally:
            r.deleteLater(); net.deleteLater()
    r.finished.connect(end)
