from __future__ import annotations
import argparse, html, os, sys, traceback
from pathlib import Path
import numpy as np
from .qt import QtCore, QtGui, QtWidgets, Signal, Qt
from . import APP_NAME, __version__, algorithms, casefile, linked, online, report, compare
from .canvas import Canvas, Overview, RULER, STAGE_BACK
from .panels import EpochPanel, ComparePanel, VersionsPanel, AiPanel
from .maths_panel import MathsPanel
from . import domino
from .legs_panel import LegsPanel
from .stage_panel import StagePanel
from .case_dialog import CaseDialog
from .demo import ensure_demo
from .edf import EdfError, ROLES
from .epochs import EPOCH
from .events import TYPES, RESP
from .session import Session
from .staging import pick_eeg

K = Qt.Key
VIEWS = {"All signals": None,
         "Leg movements": {"Leg L", "Leg R", "Leg L+R", "Arm EMG", "Chin EMG", "Airflow", "Nasal pressure", "SpO2", "Pulse", "ECG"},
         "OSA and breathing": {"Airflow", "Nasal pressure", "Snore", "Thorax", "Abdomen", "SpO2", "Pulse", "Leg L", "Leg R", "Leg L+R"},
         "Leg movement cause": {"Leg L", "Leg R", "Leg L+R", "Airflow", "Nasal pressure", "Thorax", "Abdomen", "SpO2", "Pulse", "EEG"},
         "Sleep and arousal": {"EEG", "EOG", "Chin EMG", "Leg L", "Leg R", "Leg L+R", "ECG"}}


def data_dir():
    return Path(QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.AppDataLocation))


class Job(QtCore.QThread):
    done, failed, step = Signal(object), Signal(str), Signal(int)

    def __init__(self, fn, parent):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(lambda f: self.step.emit(int(f * 100))))
        except Exception as e:
            traceback.print_exc()
            self.failed.emit(str(e) or type(e).__name__)


class KeepKeys(QtCore.QObject):
    """Lets lists and number boxes keep their arrow and Return keys instead of the scoring shortcuts."""
    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Type.ShortcutOverride:
            if isinstance(obj, (QtWidgets.QLineEdit, QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit)) and not (
                    ev.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)):
                ev.accept()         # typing a note: letters, digits, arrows and Return stay in the field
                return True
            spin = isinstance(obj, QtWidgets.QAbstractSpinBox)
            if (ev.key() in (K.Key_Up, K.Key_Down) and (spin or isinstance(obj, (QtWidgets.QAbstractItemView, QtWidgets.QComboBox)))
                    or spin and ev.key() in (K.Key_Return, K.Key_Enter)):
                ev.accept()
                return True
        return False


class HeatMap(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.data = None

    def show_data(self, m, times, labels, note):
        self.data = (m, times, labels, note)
        self.setMinimumHeight(60 + 13 * len(labels))
        self.update()

    def paintEvent(self, _):
        if not self.data:
            return
        m, times, labels, note = self.data
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor("white"))
        f = p.font(); f.setPointSizeF(8.5); p.setFont(f)
        L, top, h = 108, 22, 13
        w = (self.width() - L - 8) / m.shape[1]
        p.setPen(QtGui.QColor("#1d2733"))
        for t in (-10, 0, 10, 20):
            p.drawText(QtCore.QRectF(L + (t + 10) * 2 * w - (0 if t < 0 else 28 if t == 20 else 14), 3, 28, 14),
                       Qt.AlignmentFlag.AlignCenter, f"{t:+d} s" if t else "0")
        for i, lab in enumerate(labels):
            y = top + i * h
            p.setPen(QtGui.QColor("#1d2733"))
            p.drawText(QtCore.QRectF(2, y, L - 6, h), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(lab, Qt.TextElideMode.ElideRight, L - 8))
            for j, v in enumerate(m[i]):
                if np.isnan(v):
                    c = QtGui.QColor("#eceff2")
                else:
                    a = min(1.0, abs(v) / 2)
                    r, g, b = (163, 40, 58) if v > 0 else (28, 90, 140)
                    c = QtGui.QColor(int(255 + (r - 255) * a), int(255 + (g - 255) * a), int(255 + (b - 255) * a))
                p.fillRect(QtCore.QRectF(L + j * w, y, w + .6, h - 1), c)
        x = L + 20 * w
        p.setPen(QtGui.QPen(QtGui.QColor("#1d2733"), 1))
        p.drawLine(QtCore.QPointF(x, top), QtCore.QPointF(x, top + h * len(labels)))
        p.setPen(QtGui.QColor("#5f6b7a"))
        p.drawText(QtCore.QRectF(4, top + h * len(labels) + 6, self.width() - 8, 30), Qt.TextFlag.TextWordWrap, note)


class Main(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1440, 900)
        self.settings = QtCore.QSettings()
        self.s, self.job, self.reference = None, None, None
        self.canvas = Canvas()
        self.overview = Overview(self.canvas)
        self.overview.jump.connect(self.canvas.goto)
        mid = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(mid); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0)
        v.addWidget(self.canvas, 1); v.addWidget(self.overview)
        self.setCentralWidget(mid)
        self.canvas.selected.connect(self.on_select)
        self.canvas.message.connect(lambda t: self.statusBar().showMessage(t, 9000))
        self.canvas.menu.connect(self.event_menu)
        self.canvas.moved.connect(self.on_move)
        self.canvas.zoomed.connect(self.on_zoom)
        self.canvas.focused.connect(self.fill_tree)
        self.canvas.picked.connect(lambda lab: self.maths_panel.set_signal(lab))
        self.group = QtGui.QUndoGroup(self)
        self._after = []        # calls waiting for the running task to end
        self.needs = []         # actions that need a recording
        self.build_signals()
        self.build_side()
        self.build_actions()
        self.bar = QtWidgets.QProgressBar(); self.bar.setFixedWidth(160); self.bar.hide()
        self.statusBar().addPermanentWidget(self.bar)
        self.timer = QtCore.QTimer(self, interval=3000, singleShot=True); self.timer.timeout.connect(self.autosave)
        self.redraw = QtCore.QTimer(self, interval=0, singleShot=True); self.redraw.timeout.connect(self.refresh_panels)
        self.setAcceptDrops(True)
        self.keys = KeepKeys(self); QtWidgets.QApplication.instance().installEventFilter(self.keys)
        self.load_algorithms()
        self.enable(False)

    # --- building --------------------------------------------------------------------
    def build_signals(self):
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["Signal", "Role"])
        self.tree.setColumnWidth(0, 130)
        self.tree.setRootIsDecorated(False)
        self.tree.itemChanged.connect(self.on_tick)
        self.tree.itemDoubleClicked.connect(self.pick_role)
        self.view = QtWidgets.QComboBox(); self.view.addItems(VIEWS)
        self.view.activated.connect(lambda _: self.apply_view())
        tip = QtWidgets.QLabel("Double-click a role to change it."); tip.setWordWrap(True)
        w = QtWidgets.QWidget(); l = QtWidgets.QVBoxLayout(w)
        l.addWidget(self.view); l.addWidget(self.tree, 1); l.addWidget(tip)
        d = QtWidgets.QDockWidget("Signals", self); d.setObjectName("signals"); d.setWidget(w)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, d)
        self.resizeDocks([d], [215], Qt.Orientation.Horizontal)
        self.docks = [d]

    def add_tab(self, w, title):
        self.tabs.addTab(w, title)
        return w

    def show_tab(self, w):
        self.tabs.setCurrentWidget(w)

    def on_tab(self, w):
        return self.tabs.currentWidget() is w

    def build_side(self):
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        self.epoch_panel = self.add_tab(EpochPanel(self), "Epoch")
        self.stage_panel = self.add_tab(StagePanel(self), "Why stage")
        self.events_page = self.add_tab(QtWidgets.QWidget(), "Events")
        self.legs_panel = self.add_tab(LegsPanel(self), "Leg cause")
        self.maths_panel = self.add_tab(MathsPanel(self), "Maths")
        self.compare_panel = self.add_tab(ComparePanel(self), "Compare")
        self.cmp = self.compare_panel.events
        # algorithms
        w = QtWidgets.QWidget(); l = QtWidgets.QVBoxLayout(w)
        self.algo = QtWidgets.QComboBox(); self.algo.currentIndexChanged.connect(self.show_algo)
        self.about = QtWidgets.QLabel(); self.about.setWordWrap(True)
        self.form_box = QtWidgets.QWidget(); self.form = QtWidgets.QFormLayout(self.form_box)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.run_btn = QtWidgets.QPushButton("Run this algorithm"); self.run_btn.clicked.connect(self.run_algo)
        reset = QtWidgets.QPushButton("Reset settings"); reset.clicked.connect(self.show_algo)
        r = QtWidgets.QHBoxLayout(); r.addWidget(self.run_btn, 1); r.addWidget(reset)
        cmp_l = QtWidgets.QLabel("Human vs algorithm results are in the Compare tab. Algorithm output never "
                                 "overwrites your scoring: event marks wait for review, stages are kept apart.")
        cmp_l.setWordWrap(True)
        self.cmp_btn = self.compare_panel.events_btn
        for x in (self.algo, self.about, self.form_box):
            l.addWidget(x)
        l.addLayout(r); l.addSpacing(14); l.addWidget(cmp_l); l.addStretch(1)
        self.algo_page = self.add_tab(w, "Algorithms")
        # events
        w = self.events_page; l = QtWidgets.QVBoxLayout(w)
        self.filter = QtWidgets.QComboBox()
        self.filter.addItems(["All events", "Waiting for review", "Leg movements", "Breathing", "Arousals", "Other movements", "Rejected"])
        self.filter.currentIndexChanged.connect(lambda _: self.fill_events())
        self.list = self.table(["No.", "Time", "Length", "Class", "Status"])
        self.list.cellClicked.connect(self.on_epoch_row)
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.itemSelectionChanged.connect(self.on_row)
        r = QtWidgets.QHBoxLayout()
        self.ev_btns = []
        for t, f in (("Accept", lambda: self.review("accepted")), ("Reject", lambda: self.review("rejected")), ("Delete", self.delete)):
            b = QtWidgets.QPushButton(t); b.clicked.connect(lambda _=False, f=f: f()); r.addWidget(b); self.ev_btns.append(b)
        l.addWidget(self.filter); l.addWidget(self.list, 1); l.addLayout(r)
        # linked signals
        w = QtWidgets.QWidget(); l = QtWidgets.QVBoxLayout(w)
        self.sel_info = QtWidgets.QLabel("Select an event to see what every other signal does around it.")
        self.sel_info.setWordWrap(True)
        self.link = self.table(["Signal", "Before", "During", "After", "Change"])
        self.link.cellClicked.connect(self.show_channel)
        l.addWidget(self.sel_info); l.addWidget(self.link, 1)
        self.linked_page = self.add_tab(w, "Linked")
        # average response
        w = QtWidgets.QWidget(); l = QtWidgets.QVBoxLayout(w)
        self.avg = QtWidgets.QComboBox()
        self.avg.addItems(["Periodic leg movements", "Respiratory-related leg movements", "Other leg movements", "All leg movements",
                           "Apneas and hypopneas (from their end)", "Arousals", "RLS-related movements"])
        b = QtWidgets.QPushButton("Show average response"); b.clicked.connect(self.average); self.avg_btn = b
        self.heat = HeatMap()
        sc = QtWidgets.QScrollArea(); sc.setWidgetResizable(True); sc.setWidget(self.heat)
        l.addWidget(self.avg); l.addWidget(b); l.addWidget(sc, 1)
        self.add_tab(w, "Average")
        self.versions_panel = self.add_tab(VersionsPanel(self), "Versions")
        self.ai_panel = self.add_tab(AiPanel(self), "AI")
        # report
        w = QtWidgets.QWidget(); l = QtWidgets.QVBoxLayout(w)
        self.rep = QtWidgets.QTextBrowser()
        self.rep.setStyleSheet("background: white; color: #1d2733;")
        b = QtWidgets.QPushButton("Save report as PDF"); b.clicked.connect(self.save_pdf); self.pdf_btn = b
        l.addWidget(self.rep, 1); l.addWidget(b)
        self.report_page = self.add_tab(w, "Report")
        self.tabs.currentChanged.connect(lambda _: self.refresh_panels())
        d = QtWidgets.QDockWidget("Scoring", self); d.setObjectName("scoring"); d.setWidget(self.tabs)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
        self.resizeDocks([d], [440], Qt.Orientation.Horizontal)
        self.docks.append(d)

    def table(self, heads):
        t = QtWidgets.QTableWidget(0, len(heads))
        t.setHorizontalHeaderLabels(heads)
        t.verticalHeader().hide()
        t.verticalHeader().setDefaultSectionSize(22)
        t.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        t.horizontalHeader().setStretchLastSection(True)
        t.setShowGrid(False)
        return t

    def act(self, menu, text, fn, key=None, need=True, check=None):
        a = QtGui.QAction(text, self)
        if key is not None:
            a.setShortcuts([QtGui.QKeySequence(k) for k in (key if isinstance(key, list) else [key])])
        if check is not None:
            a.setCheckable(True); a.setChecked(check); a.toggled.connect(fn)
        else:
            a.triggered.connect(lambda _=False: fn())
        menu.addAction(a)
        if need:
            self.needs.append(a)
        return a

    def build_actions(self):
        SK, m, A = QtGui.QKeySequence.StandardKey, self.menuBar(), self.act
        f = m.addMenu("File")
        A(f, "Open recording…", self.open, SK.Open, need=False)
        A(f, "Open demo recording", self.open_demo, need=False)
        f.addSeparator()
        A(f, "Save scoring", self.save, SK.Save)
        A(f, "Save scoring as…", self.save_as, SK.SaveAs)
        f.addSeparator()
        A(f, "Import scoring from the EDF+ file", self.import_edf)
        A(f, "Import scoring from CSV…", self.import_csv)
        A(f, "Import scoring from a DOMINO text export…", self.import_domino)
        A(f, "Export events as CSV…", self.export_csv)
        A(f, "Export epochs as CSV (doctor vs algorithm)…", self.export_epochs)
        A(f, "Save report as PDF…", self.save_pdf)
        f.addSeparator()
        A(f, "Save case…", self.save_case, "Ctrl+Shift+K")
        A(f, "Save version…", self.save_version, "Ctrl+Alt+S")
        f.addSeparator()
        A(f, "Reviewer name…", self.ask_reviewer, need=False)
        q = A(f, "Quit", self.close, SK.Quit, need=False); q.setMenuRole(QtGui.QAction.MenuRole.QuitRole)

        e = m.addMenu("Edit")
        self.undo_a, self.redo_a = self.group.createUndoAction(self, "Undo"), self.group.createRedoAction(self, "Redo")
        self.undo_a.setShortcuts(SK.Undo); self.redo_a.setShortcuts([QtGui.QKeySequence("Ctrl+Shift+Z")])
        e.addAction(self.undo_a); e.addAction(self.redo_a); e.addSeparator()
        A(e, "Accept event", lambda: self.review("accepted"), ["Return", "Enter"])
        A(e, "Reject event", lambda: self.review("rejected"), "X")
        A(e, "Delete event", self.delete, ["Backspace", "Delete"])
        A(e, "Add note to event…", self.note, "Ctrl+E")
        A(e, "Accept all algorithm events on this page", self.accept_page, "Ctrl+Return")
        e.addSeparator()
        A(e, "Next event", lambda: self.step_event(1), ".")
        A(e, "Previous event", lambda: self.step_event(-1), ",")
        A(e, "Next event waiting for review", lambda: self.step_event(1, True), "N")

        n = m.addMenu("Mark")
        self.tool = QtWidgets.QComboBox()
        keys = {"LM": "L", "AROUSAL": "A", "OA": "O", "CA": "C", "MA": "M", "HYP": "H", "DESAT": "D", "RLS": "S", "ARTIFACT": "U"}
        for t, (lab, _, col) in TYPES.items():
            px = QtGui.QPixmap(12, 12); px.fill(QtGui.QColor(col))
            self.tool.addItem(QtGui.QIcon(px), lab, t)
            A(n, lab, lambda t=t: self.tool.setCurrentIndex(self.tool.findData(t)), keys.get(t))
        self.tool.currentIndexChanged.connect(lambda _: setattr(self.canvas, "tool", self.tool.currentData()))
        st = m.addMenu("Sleep stage")
        for s, lab, k in (("W", "Wake", "W"), ("N1", "N1", "1"), ("N2", "N2", "2"), ("N3", "N3", "3"), ("R", "REM", "R"), ("?", "Not scored", "0")):
            A(st, lab, lambda s=s: self.stage(s), k)
        ep = m.addMenu("Epoch")
        A(ep, "Note for this epoch", self.edit_epoch_note, "Ctrl+Shift+N")
        A(ep, "Why this stage? All AASM rules", lambda: self.show_tab(self.stage_panel), "Ctrl+Y")
        A(ep, "Next disagreement with the algorithm", lambda: self.step_disagreement(1), "G")
        A(ep, "Previous disagreement", lambda: self.step_disagreement(-1), "Shift+G")
        A(ep, "Fill unscored epochs from the algorithm", self.copy_stages)

        A(ep, "Maths of the chosen signal", lambda: self.show_tab(self.maths_panel), "Ctrl+M")

        v = m.addMenu("View")
        A(v, "Next page", lambda: self.page(1), ["Right", "PgDown", "Space"])
        A(v, "Previous page", lambda: self.page(-1), ["Left", "PgUp"])
        A(v, "Forward one second", lambda: self.canvas.goto(self.canvas.t0 + 1), "Shift+Right")
        A(v, "Back one second", lambda: self.canvas.goto(self.canvas.t0 - 1), "Shift+Left")
        v.addSeparator()
        A(v, "Zoom in", lambda: self.canvas.zoom(1.5), ["Ctrl++", "Ctrl+="])
        A(v, "Zoom out", lambda: self.canvas.zoom(1 / 1.5), "Ctrl+-")
        A(v, "Back to one epoch (30 s)", self.zoom_reset, "Ctrl+0")
        A(v, "Zoom to the chosen event", self.zoom_event, "Ctrl+Shift+E")
        self.zoom_a = A(v, "Drag to zoom", self.set_zoom_tool, "Z", check=False)
        A(v, "Enlarge the chosen signal, or show all again", lambda: self.canvas.focus(self.canvas.channel), "E")
        v.addSeparator()
        A(v, "Fit all signals on screen", self.canvas.fit, "F")
        A(v, "Taller signals", lambda: self.canvas.set_lane(self.canvas.lane * 1.25), "Ctrl+Alt+=")
        A(v, "Shorter signals", lambda: self.canvas.set_lane(self.canvas.lane / 1.25), "Ctrl+Alt+-")
        A(v, "Increase gain of the chosen signal", lambda: self.canvas.scale_channel(1.4), ["Up", "+", "="])
        A(v, "Decrease gain of the chosen signal", lambda: self.canvas.scale_channel(1 / 1.4), ["Down", "-"])
        v.addSeparator()
        A(v, "Show the waves the AASM stager found", lambda b: self.flag("waves", b), need=False, check=True)
        A(v, "Shade events across all signals", lambda b: self.flag("links", b), need=False, check=True)
        A(v, "Show raw signals without filters", lambda b: self.flag("raw", b), need=False, check=False)
        nm = v.addMenu("Mains filter (view only)"); g = QtGui.QActionGroup(self)
        for hz, lab in ((0, "Off"), (50, "50 Hz"), (60, "60 Hz")):
            a = A(nm, lab, lambda b, hz=hz: b and self.flag("notch", hz), need=False, check=hz == 0); g.addAction(a)
        v.addSeparator()
        for d in self.docks:
            v.addAction(d.toggleViewAction())

        al = m.addMenu("Algorithms")
        A(al, "Run chosen algorithm", self.run_algo, "Ctrl+R")
        A(al, "Run all: events and sleep stages", self.run_all)
        A(al, "Run sleep stager", self.run_stager)
        A(al, "Compare event detectors with the doctor", self.compare)
        al.addSeparator()
        A(al, "Open algorithms folder", self.open_folder, need=False)
        A(al, "Reload algorithms", self.load_algorithms, need=False)
        ai_m = m.addMenu("AI")
        A(ai_m, "Explain current epoch", lambda: self.ai_panel.explain_epoch(), "Ctrl+I")
        A(ai_m, "Draft report summary", lambda: self.ai_panel.draft_report())
        A(ai_m, "Find local models", lambda: self.ai_panel.find_models(), need=False)
        h = m.addMenu("Help")
        for k, t in (("problem", "Report a problem…"), ("scoring", "An algorithm scored something wrongly…"), ("idea", "Suggest an improvement…")):
            A(h, t, lambda k=k: self.feedback(k), need=False)
        h.addSeparator()
        A(h, "Check for updates…", self.check_updates, need=False)
        self.auto_update = A(h, "Check for updates when the app opens", lambda b: self.settings.setValue("auto_update", int(b)), need=False,
                             check=bool(int(self.settings.value("auto_update", 0))))
        A(h, "Guide and source code on GitHub", lambda: self.browse(online.HOME), need=False)
        h.addSeparator()
        a = A(h, f"About {APP_NAME}", self.about_box, need=False); a.setMenuRole(QtGui.QAction.MenuRole.AboutRole)

        tb = self.addToolBar("Main"); tb.setObjectName("main"); tb.setMovable(False)
        o = tb.addAction("Open"); o.triggered.connect(lambda: self.open())
        tb.addAction(self.undo_a); tb.addAction(self.redo_a); tb.addSeparator()
        tb.addWidget(QtWidgets.QLabel(" Mark: ")); tb.addWidget(self.tool)
        tb.addSeparator()
        self.win = QtWidgets.QComboBox()
        for s, lab in ((1, "1 s"), (2, "2 s"), (5, "5 s"), (10, "10 s"), (30, "30 s"), (60, "1 min"), (120, "2 min"), (300, "5 min"), (600, "10 min")):
            self.win.addItem(lab, s)
        self.win.setCurrentIndex(self.win.findData(30))
        self.win.currentIndexChanged.connect(lambda i: i >= 0 and self.canvas.set_window(self.win.currentData()))
        tb.addWidget(QtWidgets.QLabel(" Page length: ")); tb.addWidget(self.win)
        for t, tip, f in (("Zoom −", "Show more time (Cmd -)", lambda: self.canvas.zoom(1 / 1.5)),
                          ("Zoom +", "Show less time (Cmd +). Also: pinch, or Cmd and scroll", lambda: self.canvas.zoom(1.5)),
                          ("30 s", "Back to one epoch (Cmd 0)", self.zoom_reset)):
            b = tb.addAction(t); b.setToolTip(tip); b.triggered.connect(lambda _=False, f=f: f()); self.needs.append(b)
        self.zoom_a.setIconText("Drag to zoom"); tb.addAction(self.zoom_a)
        tb.addSeparator()
        for t, d in (("Previous", -1), ("Next", 1)):
            b = tb.addAction(t); b.triggered.connect(lambda _=False, d=d: self.page(d)); self.needs.append(b)
        b = tb.addAction("Fit all signals"); b.triggered.connect(lambda: self.canvas.fit()); self.needs.append(b)
        tb.addSeparator()
        b = tb.addAction("Save case"); b.triggered.connect(lambda: self.save_case()); self.needs.append(b)

    def enable(self, on):
        for a in self.needs:
            a.setEnabled(on)
        cp, vp, ap = self.compare_panel, self.versions_panel, self.ai_panel
        for w in (self.run_btn, self.cmp_btn, self.avg_btn, self.pdf_btn, self.tool, self.win, self.view, *self.ev_btns,
                  cp.run_btn, cp.copy_btn, vp.save_btn, vp.restore_btn, ap.explain_btn, ap.report_btn, self.epoch_panel,
                  self.legs_panel, self.maths_panel, self.stage_panel):
            w.setEnabled(on)

    # --- files -------------------------------------------------------------------------
    def error(self, title, text):
        QtWidgets.QMessageBox.warning(self, title, text)

    def open(self, path=None):
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open recording", self.settings.value("dir", ""),
                                                            "EDF recordings (*.edf *.EDF *.rec);;All files (*)")
        if not path or self.busy() or not self.close_session():
            return False
        try:
            s = Session(path, self.settings.value("reviewer", ""))
        except (EdfError, OSError, ValueError, KeyError) as e:
            self.error("Could not open the recording", str(e))
            return False
        self.settings.setValue("dir", str(Path(path).parent))
        self.s, self.reference = s, None
        self.epoch_panel.shown = None
        s.changed.connect(self.on_change)
        self.group.addStack(s.undo); self.group.setActiveStack(s.undo)
        self.canvas.set_session(s)
        self.view.setCurrentIndex(0)
        self.fill_tree()
        self.enable(True)
        self.setWindowTitle(f"{s.rec.path.name} - {APP_NAME}")
        self.cmp.setRowCount(0); self.heat.data = None; self.heat.update()
        self.on_select(None)
        self.canvas.set_window(self.win.currentData())
        self.canvas.fit()
        self.refresh_panels()
        note = f"{len(s.rec.channels)} signals, {s.rec.duration / 3600:.1f} h."
        if s.rec.truncated:
            note += " The file ends earlier than its header says."
        if not s.rec.roles("Leg L", "Leg R", "Leg L+R"):
            note += " No leg channel was recognised: set the role in the Signals panel."
        self.statusBar().showMessage(note, 12000)
        return True

    def open_demo(self):
        self.start(lambda p: ensure_demo(data_dir() / "demo"), self.demo_ready, "Making the demo recording")

    def demo_ready(self, r):
        path, ev, st = r
        if self.open(str(path)):
            if not self.s.events and all(x == "?" for x in self.s.stages):
                self.s.set_stages(dict(enumerate(st)))
            self.reference = ev
            self.canvas.goto(300)

    def close_session(self):
        if self.s:
            self.epoch_panel.save_note()        # a note still being typed
        if self.s and self.s.dirty:
            return self.save()
        return True

    def save(self):
        try:
            self.s.save()
            self.statusBar().showMessage(f"Scoring saved to {self.s.file.name}", 4000)
            return True
        except OSError:
            return self.save_as()

    def save_as(self):
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save scoring", str(self.s.file), "Scoring (*.json)")
        if not p:
            return False
        try:
            self.s.save(p)
            return True
        except OSError as e:
            self.error("Could not save the scoring", str(e))
            return False

    def autosave(self):
        if self.s and self.s.dirty:
            try:
                self.s.save()
            except OSError:
                self.statusBar().showMessage("This folder cannot be written to. Use File > Save scoring as.", 0)

    def imported(self, r):
        ev, st, skip = r
        t = f"Imported {len(ev)} events and {len(st)} sleep epochs."
        n = skip.pop("already imported", 0)
        if n:
            t += f"\n\n{n} events were already imported and were not added again."
        if skip:
            names = ", ".join(list(skip)[:8])
            t += f"\n\nNot recognised and left out: {sum(skip.values())} marks ({names})."
        QtWidgets.QMessageBox.information(self, "Import finished", t)

    def import_edf(self):
        a = self.s.rec.annotations()
        if not a:
            return self.error("Nothing to import", "This EDF file has no annotations inside it.")
        self.imported(self.s.import_marks([(o, d, t, "") for o, d, t in a], "EDF+ annotations"))

    def import_csv(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Import scoring", "", "CSV (*.csv)")
        if p:
            try:
                self.imported(self.s.import_csv(p))
            except (ValueError, OSError) as e:
                self.error("Could not import this file", str(e))

    def import_domino(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Choose the folder with the exported .txt files", str(self.s.rec.path.parent))
        if d:
            self.load_domino(d)

    def load_domino(self, folder):
        """Shows what the export holds, and imports it after the doctor confirms."""
        s = self.s
        try:
            x = domino.read(folder, s.rec.start, s.rec.duration)
        except (ValueError, OSError) as e:
            return self.error("Could not import this folder", str(e))
        t = [f"{x.stages} sleep epochs" + (f" ({x.empty} without a stage are left as not staged)" if x.empty else "")]
        t += [f"{n} x {k}" for k, n in x.counts.most_common()] + ([f"{x.markers} markers, as notes"] if x.markers else [])
        for n, w in ((x.outside, "outside the recording"), (x.unread, "that could not be read")):
            if n:
                t.append(f"{n} line{'s' * (n > 1)} {w} left out")
        t = "<br>".join(html.escape(q) for q in t)
        if abs(x.shift) > .5:
            t += (f"<p>The epochs of the export start {abs(x.shift):.0f} s {'before' if x.shift > 0 else 'after'} the ones here. Each stage goes to "
                  "the nearest epoch here, so stage changes can be off by that much. Events keep their exact time.</p>")
        for w in x.warnings:
            t += f"<p><b>{html.escape(w)}</b></p>"
        n = sum(v != "?" for v in s.stages)
        t += "<p>These become your scoring" + (f", and <b>replace the stages you have set</b> ({n} epochs are staged now)" if n and x.stages else "") + ". Undo takes the import back.</p>"
        if self.confirm("Import this scoring?", t):
            self.imported(s.import_marks(x.marks, "DOMINO export"))

    def confirm(self, title, text):
        b = QtWidgets.QMessageBox.StandardButton
        return QtWidgets.QMessageBox.question(self, title, text, b.Yes | b.Cancel) == b.Yes

    def ask_path(self, title, suffix, kind):
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, title, str(self.s.rec.path.with_suffix("")) + suffix, kind)
        return p

    def export_csv(self):
        p = self.ask_path("Export events", " events.csv", "CSV (*.csv)")
        if p:
            try:
                self.s.export_csv(p)
            except OSError as e:
                self.error("Could not export", str(e))

    def export_epochs(self):
        p = self.ask_path("Export epochs", " epochs.csv", "CSV (*.csv)")
        if p:
            try:
                self.s.export_epochs_csv(p)
            except OSError as e:
                self.error("Could not export", str(e))

    def save_version(self):
        t, ok = QtWidgets.QInputDialog.getText(self, "Save version", "What is this version? (for example: first pass, "
                                               "after second read, signed off)")
        if ok:
            self.versions_panel.msg.setText(t)
            self.versions_panel.commit()

    def save_case(self):
        if not self.s or self.busy():
            return
        self.epoch_panel.save_note()
        folder = self.settings.value("case_dir", "") or str(self.s.rec.path.parent / "Shared cases")
        d = CaseDialog(self, self.s, folder)
        if d.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.finish_case(d.values(), d.sharing())

    def finish_case(self, values, share):
        """Saves the scoring and a version of it, then the de-identified copy if share is given."""
        s = self.s
        s.set_case(**values)
        try:
            v = s.commit("Case saved")
        except OSError as e:
            return self.error("Could not save the case", str(e))
        if not self.save():
            return
        self.refresh_panels()
        if not share:
            return self.statusBar().showMessage(f"Case saved as version {v.n}, next to the recording.", 10000)
        self.settings.setValue("case_dir", str(share["folder"]))
        z, path = casefile.freeze(s), share["folder"] / f"{s.case['id']}.zip"

        def done(p):
            s.touched(f"Made a de-identified copy ({s.case['id']}), signals {'in' if share['signals'] else 'ex'}cluded, "
                      f"notes {'in' if share['notes'] else 'ex'}cluded")
            self.statusBar().showMessage(f"Case saved as version {v.n}. Copy for the algorithms: {p}", 20000)
        self.start(lambda pr: casefile.export(s.rec, z, path, share["signals"], share["notes"], pr), done, "Making the de-identified copy")

    def save_pdf(self):
        p = self.ask_path("Save report", " leg report.pdf", "PDF (*.pdf)")
        if p:
            report.save_pdf(self.s, p)

    def ask_reviewer(self):
        n, ok = QtWidgets.QInputDialog.getText(self, "Reviewer", "Name written into the change history and report:",
                                               text=self.settings.value("reviewer", ""))
        if ok:
            self.settings.setValue("reviewer", n.strip())
            if self.s:
                self.s.reviewer = n.strip()
                self.refresh_panels()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.open(e.mimeData().urls()[0].toLocalFile())

    def closeEvent(self, e):
        if self.job:
            self.job.wait()
        if self.close_session():
            e.accept()
        else:
            q = QtWidgets.QMessageBox.question(self, "Close without saving?", "The scoring has not been saved.")
            e.accept() if q == QtWidgets.QMessageBox.StandardButton.Yes else e.ignore()

    # --- signals panel --------------------------------------------------------------------
    def fill_tree(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        for c in self.s.rec.channels:
            it = QtWidgets.QTreeWidgetItem([c.label, c.role])
            it.setCheckState(0, Qt.CheckState.Checked if c.label in self.canvas.visible else Qt.CheckState.Unchecked)
            it.setToolTip(0, f"{c.fs:g} Hz, {c.unit or 'no unit'}")
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)

    def items(self):
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def on_tick(self, *_):
        self.canvas.set_visible([i.text(0) for i in self.items() if i.checkState(0) == Qt.CheckState.Checked])
        self.refresh_panels()

    def apply_view(self):
        want = VIEWS[self.view.currentText()]
        eeg = {c.label for c in pick_eeg(self.s.rec)} if self.view.currentText() == "Leg movement cause" else None
        self.canvas.visible = [c.label for c in self.s.rec.channels if (want is None or c.role in want)
                               and (eeg is None or c.role != "EEG" or c.label in eeg)]
        self.fill_tree()
        self.canvas.fit()
        self.refresh_panels()

    def show_leg_context(self, t):
        """Legs, breathing, oxygen and EEG on a 2 minute page around time t."""
        self.view.setCurrentText("Leg movement cause"); self.apply_view()
        self.win.setCurrentIndex(self.win.findData(120))
        self.canvas.goto(t - 60)

    def pick_role(self, item, col):
        c = self.s.rec.by_label[item.text(0)]
        r, ok = QtWidgets.QInputDialog.getItem(self, "Signal role", f"What does {c.label} record?", ROLES, ROLES.index(c.role), False)
        if ok and r != c.role:
            self.s.set_role(c, r)
            self.canvas.ranges.pop(c.label, None)
            self.fill_tree(); self.canvas.refresh(); self.refresh_panels()

    def show_channel(self, row, _):
        lab = self.link.item(row, 0).text()
        self.canvas.channel = lab
        if lab in self.canvas.visible:
            self.canvas.verticalScrollBar().setValue(self.canvas.visible.index(lab) * self.canvas.lane - 100)
        self.canvas.viewport().update()

    # --- moving and scoring ------------------------------------------------------------------
    def flag(self, k, v):
        setattr(self.canvas, k, v)
        self.canvas.refresh()

    def on_zoom(self):
        """Keeps the page length box in step with zooming: a listed length, or the length itself."""
        w = self.canvas.win
        self.win.blockSignals(True)
        self.win.setPlaceholderText(f"{w:.1f} s" if w < 60 else f"{w / 60:.1f} min")
        self.win.setCurrentIndex(next((i for i in range(self.win.count()) if abs(self.win.itemData(i) - w) < 1e-6), -1))
        self.win.blockSignals(False)

    def zoom_reset(self):
        c = self.canvas
        t = c.sel.start if c.sel and c.t0 <= c.sel.start < c.t0 + c.win else c.t0 + c.win / 2
        c.show_window(t // EPOCH * EPOCH, EPOCH)

    def zoom_event(self):
        e = self.canvas.sel
        if e:
            self.canvas.show_span(e.start - max(2, e.duration), e.end + max(2, e.duration), e.channel)
        else:
            self.statusBar().showMessage("Select an event first.", 4000)

    def set_zoom_tool(self, on):
        self.canvas.zoom_tool = on
        self.statusBar().showMessage("Drag across the signals to zoom in. Press Z to go back to marking." if on else "Dragging marks events again.", 8000)

    def page(self, d): self.canvas.goto(self.canvas.t0 + d * self.canvas.win)

    def goto_epoch(self, i):
        self.canvas.goto(i * EPOCH if self.canvas.win <= EPOCH else i * EPOCH - (self.canvas.win - EPOCH) / 2 // EPOCH * EPOCH)
        self.epoch_panel.refresh()

    def step_disagreement(self, d):
        st = self.s.algo_staging() if self.s else None
        if not st:
            return self.statusBar().showMessage("Run the sleep stager first.", 4000)
        here = int(self.canvas.t0 // EPOCH)
        diff = compare.stage_agreement(self.s.stages, st.stages).disagreements
        nxt = [i for i in diff if (i > here if d > 0 else i < here)]
        if nxt:
            self.goto_epoch(nxt[0] if d > 0 else nxt[-1])
        else:
            self.statusBar().showMessage("No more disagreements in this direction.", 4000)

    def edit_epoch_note(self):
        self.show_tab(self.epoch_panel)
        self.epoch_panel.note.setFocus()

    def copy_stages(self):
        n = self.s.copy_algo_stages() if self.s else 0
        self.statusBar().showMessage(f"{n} unscored epochs filled from the algorithm. Your own stages were not changed.", 8000)

    def stage(self, s):
        k = int(self.canvas.t0 // 30)
        self.s.set_stages({k: s})
        if self.canvas.win <= 30:
            self.canvas.goto((k + 1) * 30)

    def step_event(self, d, waiting=False):
        ev = [e for e in self.s.sorted() if (e.status == "auto" if waiting else e.status != "rejected")]
        sel = self.canvas.sel
        at = (sel.start, sel.end) if sel else (self.canvas.t0, -1) if d > 0 else (self.canvas.t0 + self.canvas.win, 1e12)
        ev = [e for e in ev if ((e.start, e.end) > at if d > 0 else (e.start, e.end) < at)]
        if ev:
            self.canvas.select(ev[0 if d > 0 else -1], show=True)
        else:
            self.statusBar().showMessage("No more events in this direction.", 4000)

    def chosen(self):
        if self.on_tab(self.events_page):
            ids = {self.list.item(i.row(), 0).data(Qt.ItemDataRole.UserRole) for i in self.list.selectionModel().selectedRows()}
            es = [self.s.events[i] for i in ids if i in self.s.events]
            if len(es) > 1:
                return es
        return [self.canvas.sel] if self.canvas.sel else []

    def review(self, status):
        es = self.chosen()
        if not es:
            return self.statusBar().showMessage("Select an event first.", 4000)
        one = es[0] if len(es) == 1 else None
        self.s.set_status(es, status)
        if one and one.status == "auto":
            self.canvas.sel = one
            self.step_event(1, True)

    def delete(self):
        es = self.chosen()
        if es:
            self.s.delete(es)

    def accept_page(self):
        a, b = self.canvas.t0, self.canvas.t0 + self.canvas.win
        es = [e for e in self.s.events.values() if e.status == "auto" and e.end > a and e.start < b]
        if es:
            self.s.set_status(es, "accepted")

    def note(self):
        e = self.canvas.sel
        if e:
            t, ok = QtWidgets.QInputDialog.getText(self, "Note", "Note for this event:", text=e.note)
            if ok and t != e.note:
                self.s.edit(e, "Edit note", note=t, status=e.status)

    def event_menu(self, e, pos):
        m = QtWidgets.QMenu(self)
        m.addAction("Accept", lambda: self.review("accepted")); m.addAction("Reject", lambda: self.review("rejected"))
        c = m.addMenu("Change type")
        for t, (lab, grp, _) in TYPES.items():
            if t != e.type:
                a = c.addAction(lab, lambda t=t: self.change_type(e, t))
                a.setEnabled(t != "LM" or self.s.rec.by_label.get(e.channel) is not None
                             and self.s.rec.by_label[e.channel].role.startswith("Leg"))
        m.addAction("Add note…", self.note); m.addSeparator(); m.addAction("Delete", self.delete)
        m.exec(pos)

    def change_type(self, e, t):
        side = {"Leg L": "L", "Leg R": "R", "Leg L+R": "B"}.get(self.s.rec.by_label[e.channel].role, "") if t == "LM" else ""
        if self.s.clash(e.edit(type=t, side=side)):
            return self.statusBar().showMessage("There is already an event of that kind here.", 6000)
        self.s.edit(e, f"Change to {TYPES[t][0]}", type=t, side=side)

    # --- background work ----------------------------------------------------------------------
    def busy(self):
        if self.job:
            self.statusBar().showMessage("Please wait for the running task to finish.", 4000)
        return self.job is not None

    def job_buttons(self):
        return (self.run_btn, self.cmp_btn, self.avg_btn, self.compare_panel.run_btn, self.ai_panel.explain_btn,
                self.ai_panel.report_btn)

    def after_job(self, fn):
        """Runs fn when the running task has ended."""
        if fn not in self._after:
            self._after.append(fn)

    def start(self, fn, done, text):
        if self.busy():
            return
        self.bar.setValue(0); self.bar.show()
        self.statusBar().showMessage(text + "…")
        for b in self.job_buttons():
            b.setEnabled(False)
        j = self.job = Job(fn, self)
        out = {}
        j.step.connect(self.bar.setValue)
        j.done.connect(lambda r: out.update(ok=r)); j.failed.connect(lambda t: out.update(bad=t))

        def end():
            self.job = None
            self.bar.hide(); self.statusBar().clearMessage()
            for b in self.job_buttons():
                b.setEnabled(self.s is not None)
            if "bad" in out:
                self.error("This did not finish", out["bad"])
            elif "ok" in out:
                done(out["ok"])
            waiting, self._after = self._after, []
            for f in waiting:
                f()
            j.deleteLater()
        j.finished.connect(end)
        j.start()

    # --- algorithms ------------------------------------------------------------------------------
    def folder(self):
        f = data_dir() / "algorithms"
        f.mkdir(parents=True, exist_ok=True)
        ex = f / "_example.py"
        if not ex.exists():
            ex.write_text(EXAMPLE, encoding="utf-8")
        return f

    def open_folder(self):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self.folder())))

    def load_algorithms(self):
        self.algos, bad = algorithms.load_all(self.folder())
        self.algo.blockSignals(True); self.algo.clear()
        for k, a in self.algos.items():
            self.algo.addItem(a.name, k)
        self.algo.blockSignals(False)
        self.show_algo()
        if bad:
            self.error("Some algorithms could not be loaded", "\n".join(bad))

    def show_algo(self, *_):
        a = self.algos[self.algo.currentData()]
        self.about.setText(a.about)
        while self.form.rowCount():
            self.form.removeRow(0)
        self.boxes = {}
        for p in a.params:
            b = QtWidgets.QDoubleSpinBox(); b.setRange(p.lo, p.hi); b.setSingleStep(p.step)
            b.setDecimals(2 if p.step < .1 else 1 if p.step < 1 else 0)
            b.setValue(p.default); b.setSuffix(f" {p.unit}" if p.unit else "")
            self.form.addRow(p.label, b); self.boxes[p.key] = b

    def run_algo(self):
        if not self.s:
            return
        a, p, s = self.algos[self.algo.currentData()], {k: b.value() for k, b in self.boxes.items()}, self.s

        if a.kind == "STAGE":
            return self.start(lambda pr: a.run(s.rec, p, pr), self.staged, f"Running {a.name}")

        def done(found):
            n, kept = s.apply_algorithm(a, found)
            s.algo_params[a.id] = p
            t = f"{a.name}: {n} events added for review."
            if kept:
                t += f" {kept} were left out because you already reviewed that spot."
            self.statusBar().showMessage(t, 10000)
        self.start(lambda pr: a.run(s.rec, p, pr), done, f"Running {a.name}")

    def run_stager(self):
        if not self.s:
            return
        a = self.algos["stage_aasm"]
        p = ({k: b.value() for k, b in self.boxes.items()} if self.algo.currentData() == a.id
             else {q.key: q.default for q in a.params})
        s = self.s
        self.start(lambda pr: a.run(s.rec, p, pr), self.staged, f"Running {a.name}")

    def staged(self, st):
        self.s.set_algo_staging(st)
        g = compare.stage_agreement(self.s.stages, st.stages)
        if not self.on_tab(self.stage_panel):
            self.show_tab(self.compare_panel)
        self.refresh_panels()
        self.statusBar().showMessage(f"{st.name}: {len(st.stages)} epochs staged, each with its reason. "
                                     f"{len(g.disagreements)} differ from yours.", 10000)

    def run_all(self):
        s, use = self.s, [self.algos[k] for k in ("lm_envelope", "resp_amplitude", "desat", "arousal_eeg", "stage_aasm")]

        def work(pr):
            out = []
            for i, a in enumerate(use):
                try:
                    out.append((a, a.run(s.rec, {q.key: q.default for q in a.params}, lambda f: pr((i + f) / len(use))), None))
                except ValueError as e:
                    out.append((a, [], str(e)))
            return out

        def done(res):
            s.undo.beginMacro("Run all algorithms")
            n = sum(s.apply_algorithm(a, f)[0] for a, f, e in res if e is None and a.kind != "STAGE")
            s.undo.endMacro()
            s.algo_params.update({a.id: {q.key: q.default for q in a.params} for a, _, e in res if e is None and a.kind != "STAGE"})
            for a, f, e in res:
                if e is None and a.kind == "STAGE":
                    s.set_algo_staging(f)
            bad = [f"{a.name}: {e}" for a, _, e in res if e]
            self.statusBar().showMessage(f"{n} events added for review.", 10000)
            if bad:
                self.error("Some algorithms could not run", "\n\n".join(bad))
        self.start(work, done, "Running algorithms")

    KIND_TYPES = {"LM": {"LM"}, "RESP": {"OA", "CA", "MA", "HYP"}, "SPO2": {"DESAT"}, "AROUSAL": {"AROUSAL"}}

    def compare(self):
        """Runs each event detector afresh and checks it against the marks the doctor drew or accepted."""
        s = self.s
        doctor = [e for e in s.events.values() if e.status in ("manual", "accepted")]
        builtin = not doctor and self.reference
        if builtin:
            doctor = list(self.reference)
        use = [(a, self.KIND_TYPES.get(a.kind, {"LM"})) for a in self.algos.values() if a.kind != "STAGE"]
        use = [(a, t) for a, t in use if any(e.type in t for e in doctor)]
        if not use:
            return self.error("Nothing to compare with", "Mark or accept events first. They are the reference "
                                                         "that each algorithm is checked against.")
        cur, vals = self.algo.currentData(), {k: b.value() for k, b in self.boxes.items()}

        def work(pr):
            out = []
            for i, (a, types) in enumerate(use):
                p = vals if a.id == cur else {q.key: q.default for q in a.params}
                try:
                    found = [e for e in a.run(s.rec, p) if e.type in types]
                except ValueError:
                    continue
                out.append((a.name.split(": ")[-1], algorithms.agreement(found, [e for e in doctor if e.type in types])))
                pr((i + 1) / len(use))
            return out

        def done(res):
            what = ("built-in marks of the synthetic demo, which is far easier than a real night" if builtin
                    else "marks the doctor drew or accepted")
            self.compare_panel.show_events(res, f"Compared with the {what}.")
            self.show_tab(self.compare_panel)
        self.start(work, done, "Comparing")

    def average(self):
        s, k = self.s, self.avg.currentIndex()
        mv = s.result().moves
        live = [e for e in s.events.values() if e.status != "rejected"]
        on = [[m.start for m in mv if m.plm_excl or m.plm_incl], [m.start for m in mv if m.rr],
              [m.start for m in mv if not (m.plm_excl or m.plm_incl or m.rr)], [m.start for m in mv],
              [e.end for e in live if e.type in RESP], [e.start for e in live if e.type == "AROUSAL"],
              [e.start for e in live if e.type == "RLS"]][k]
        if not on:
            return self.error("No events of this kind", "Mark events or run an algorithm first.")
        labs = list(self.canvas.visible)

        def done(r):
            m, t, n = r
            what = "end" if k == 4 else "start"
            self.heat.show_data(m, t, labs, f"{n} events lined up at their {what}. Red: larger than the 10 to 2 s before. Blue: smaller. "
                                            "Full colour is 4 times, 8 % oxygen or 20 bpm.")
        self.start(lambda pr: linked.response_map(s.rec, on, labs, pr), done, "Averaging signals")

    # --- panels ------------------------------------------------------------------------------------
    def on_change(self):
        self.overview.update()
        self.timer.start()
        self.redraw.start()

    def on_move(self):
        if self.on_tab(self.epoch_panel) or self.on_tab(self.maths_panel) or self.on_tab(self.stage_panel):
            self.redraw.start()

    def on_select(self, e):
        if e and not any(map(self.on_tab, (self.events_page, self.linked_page, self.maths_panel, self.legs_panel, self.stage_panel))):
            self.show_tab(self.linked_page)
        elif self.on_tab(self.events_page):
            self.mark_row()
        else:
            self.redraw.start()

    def refresh_panels(self):
        if not self.s:
            return
        w = self.tabs.currentWidget()
        if w is self.events_page:
            self.fill_events()
        elif w is self.linked_page:
            self.fill_linked()
        elif hasattr(w, "refresh"):
            w.refresh()
        elif w is self.report_page:
            pos = self.rep.verticalScrollBar().value()
            self._doc = report.document(self.s)
            self.rep.setDocument(self._doc)
            self.rep.verticalScrollBar().setValue(pos)

    def fill_events(self):
        f = self.filter.currentIndex()
        test = [lambda e: e.status != "rejected", lambda e: e.status == "auto", lambda e: e.type == "LM" and e.status != "rejected",
                lambda e: TYPES[e.type][1] in ("resp", "spo2") and e.status != "rejected",
                lambda e: e.type == "AROUSAL" and e.status != "rejected",
                lambda e: TYPES[e.type][1] in ("motor", "other") and e.status != "rejected", lambda e: e.status == "rejected"][f]
        cls = {p.id: m.label() for m in self.s.result().moves for p in m.parts}
        ev = [e for e in self.s.sorted() if test(e)]
        self.list.blockSignals(True)
        rows, last = [], None               # a heading row before the events of each epoch
        for e in ev:
            k = int(e.start // EPOCH)
            if k != last:
                rows.append(k); last = k
            rows.append(e)
        self.list.clearSpans(); self.list.setRowCount(len(rows))
        number, STAGE = self.s.event_numbers(), {"W": "Wake", "R": "REM", "?": "not staged"}
        words = {"auto": "to review", "manual": "doctor", "accepted": "accepted", "rejected": "rejected"}
        for i, e in enumerate(rows):
            if isinstance(e, int):
                st, n = self.s.stages[e], sum(int(x.start // EPOCH) == e for x in ev)
                it = QtWidgets.QTableWidgetItem(f"Epoch {e + 1}  ·  {STAGE.get(st, st)}  ·  {self.s.rec.clock(e * EPOCH)}  ·  {n} event{'s' * (n > 1)}")
                it.setFlags(Qt.ItemFlag.ItemIsEnabled); it.setData(Qt.ItemDataRole.UserRole + 1, e)
                it.setBackground(QtGui.QColor(STAGE_BACK.get(st, "#dfe4ea"))); it.setForeground(QtGui.QColor("#1d2733"))
                f = it.font(); f.setBold(True); it.setFont(f)
                self.list.setItem(i, 0, it); self.list.setSpan(i, 0, 1, 5)
                continue
            for j, t in enumerate((f"{e.type}{' ' + e.side if e.side else ''} {number.get(e.id, '')}".strip(), self.s.rec.clock(e.start),
                                   f"{e.duration:.1f} s", cls.get(e.id, ""), e.note if e.type == "NOTE" and e.note else "imported" if e.source == "import" and e.status == "manual" else words[e.status])):
                it = QtWidgets.QTableWidgetItem(t)
                if j == 0:
                    it.setData(Qt.ItemDataRole.UserRole, e.id)
                it.setToolTip(TYPES[e.type][0] + (f"\n{e.note}" if e.note else ""))
                self.list.setItem(i, j, it)
        for j, w in enumerate((92, 64, 54, 66)):
            self.list.setColumnWidth(j, w)
        self.list.blockSignals(False)
        self.mark_row()

    def mark_row(self):
        self.list.blockSignals(True)
        if len(self.list.selectionModel().selectedRows()) <= 1:
            self.list.clearSelection()
            if self.canvas.sel:
                for i in range(self.list.rowCount()):
                    if self.list.item(i, 0).data(Qt.ItemDataRole.UserRole) == self.canvas.sel.id:
                        self.list.selectRow(i)
                        break
        self.list.blockSignals(False)

    def on_epoch_row(self, row, _):
        k = self.list.item(row, 0).data(Qt.ItemDataRole.UserRole + 1) if self.list.item(row, 0) else None
        if k is not None:
            self.goto_epoch(k)

    def on_row(self):
        r = self.list.selectionModel().selectedRows()
        if len(r) == 1:
            e = self.s.events.get(self.list.item(r[0].row(), 0).data(Qt.ItemDataRole.UserRole))
            if e:
                self.canvas.select(e, show=True)

    def fill_linked(self):
        e = self.canvas.sel
        if not e:
            self.sel_info.setText("Select an event to see what every other signal does around it.")
            self.link.setRowCount(0)
            return
        self.sel_info.setText(self.describe(e))
        rows = linked.event_table(self.s.rec, e, self.canvas.visible)
        num = lambda v: "-" if v is None or np.isnan(v) else f"{v:.3g}"
        self.link.setRowCount(len(rows))
        for i, (lab, b, d, a, txt, unit, k) in enumerate(rows):
            for j, t in enumerate((lab, num(b), num(d), num(a), txt)):
                it = QtWidgets.QTableWidgetItem(t)
                if j == 4 and abs(k) >= .2:
                    c = QtGui.QColor("#a3283a" if k > 0 else "#1c5a8c"); c.setAlpha(int(25 + 75 * min(1, abs(k) / 2)))
                    it.setBackground(c)
                if j in (1, 2, 3):
                    it.setToolTip(unit)
                self.link.setItem(i, j, it)
        for j, w in enumerate((104, 52, 52, 52)):
            self.link.setColumnWidth(j, w)

    def describe(self, e):
        s, r = self.s, self.s.result()
        t = [f"<b>{TYPES[e.type][0]} {s.event_numbers().get(e.id, '')}</b>, epoch {int(e.start // EPOCH) + 1}, on {e.channel or 'no signal'}, {s.rec.clock(e.start)}, {e.duration:.2f} s"]
        m = next((m for m in r.moves if any(p.id == e.id for p in m.parts)), None)
        if m:
            t.append(f"Class: <b>{m.label()}</b>" + (", bilateral" if m.bilateral else ", one leg")
                     + (f" ({m.why_not})" if m.why_not else ""))
            t.append(f"PLM with respiratory-related movements excluded: {'yes' if m.plm_excl else 'no'}; included: {'yes' if m.plm_incl else 'no'}")
            if m.imi_incl is not None:
                t.append(f"Interval since the previous candidate movement: {m.imi_incl:.1f} s")
        a, b = (m.start, m.end) if m else (e.start, e.end)
        near = []
        for o in s.sorted():
            if o.id == e.id or o.status == "rejected" or (m and any(p.id == o.id for p in m.parts)):
                continue
            if o.type in RESP and e.type not in RESP and -10.25 <= o.end - b + (b - a) and o.end - b <= 2:
                near.append(f"{TYPES[o.type][0]} ends {abs(o.end - a):.1f} s {'after' if o.end > a else 'before'} this starts")
            elif TYPES[o.type][1] in ("arousal", "leg", "motor") and o.start < b + 10.25 and o.end > a - 5:
                near.append(f"{TYPES[o.type][0]}{' ' + o.side if o.side else ''} starts {abs(o.start - a):.1f} s {'after' if o.start >= a else 'before'}")
        t += near[:5]
        if e.note:
            t.append("Note: " + e.note)
        return "<br>".join(t)

    def browse(self, url):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))

    def feedback(self, kind):
        """Opens the form in the browser. Only the app and macOS version are filled in."""
        q = QtWidgets.QMessageBox.information(
            self, "Feedback", "This opens a form on GitHub in your browser. You need a free GitHub account.\n\nThe form is public: do not "
            "write patient names, dates or IDs, and do not attach recordings, case files or screenshots of real patients.",
            QtWidgets.QMessageBox.StandardButton.Ok | QtWidgets.QMessageBox.StandardButton.Cancel)
        if q == QtWidgets.QMessageBox.StandardButton.Ok:
            self.browse(online.feedback_url(kind))

    def check_updates(self, quiet=False):
        """quiet: at the start of the app, say nothing unless there is a new version."""
        def done(tag, error):
            if tag and online.newer(tag):
                q = QtWidgets.QMessageBox.question(self, "New version", f"PSG Leg Studio {tag.lstrip('v')} is available. You have "
                                                   f"{__version__}.\n\nOpen the download page? Your scoring files stay where they are.")
                if q == QtWidgets.QMessageBox.StandardButton.Yes:
                    self.browse(f"{online.HOME}/releases/latest")
            elif not quiet:
                self.error("Could not check for updates", error) if error else self.statusBar().showMessage(
                    f"You have the newest version ({__version__}).", 8000)
        online.check(self, done)

    def about_box(self):
        QtWidgets.QMessageBox.about(self, APP_NAME, f"<b>{APP_NAME} {__version__}</b><p>Polysomnography review for doctors: parallel "
                                    "signals, epoch staging, labels and notes, human vs algorithm comparison, versions and local AI. "
                                    "Leg movements follow the 2026 IRLSSG/EURLSSG/WSS standards (Fulda et al., "
                                    "doi 10.1016/j.sleep.2026.109429, page proofs).</p>"
                                    "<p>For research and software evaluation. Not a medical device.</p>"
                                    f"<p>Free software under the GNU GPL v3, without warranty. Source: {online.HOME}</p>")


EXAMPLE = '''"""Template for your own detector. Copy it to a name without the leading underscore,
then choose Algorithms > Reload algorithms. Files here run as code, so only add ones you trust."""
from psgleg.algorithms import Param
from psgleg.events import Event


class MyDetector:
    id, name, kind = "my_detector", "Leg movement: my detector", "LM"
    about = "Marks every stretch where the signal stays over a limit."
    params = [Param("limit", "Limit", 20, 1, 500, 1, "uV")]

    def run(self, rec, p, progress=lambda f: None):
        found = []
        for c in rec.roles("Leg L", "Leg R"):
            t0, x = rec.read(c.label)          # whole night as a numpy array, sampled at c.fs
            # ... your model here: append Event("LM", start_s, end_s, c.label, "L" or "R", "auto", self.id)
        return found


ALGORITHMS = [MyDetector]
'''


def selftest(app, w):
    """Runs the packaged app end to end without a person: exit code 0 means it works."""
    def wait():
        while w.job:
            app.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, 50)
        app.processEvents()

    def fail(title, text):
        raise SystemExit(f"selftest failed: {title}: {text}")
    w.error = fail
    w.open_demo(); wait()
    assert w.s and len(w.s.rec.channels) == 64
    w.run_all(); wait()
    n = len(w.s.events)
    assert n > 50, n
    w.s.undo.undo(); assert not w.s.events
    w.s.undo.redo(); assert len(w.s.events) == n
    assert w.s.result().summary["PLMSI-rr"] > 0
    assert w.s.algo_staging() and len(w.s.algo_staging().stages) == len(w.s.stages)
    w.s.set_epoch_labels(3, ["Uncertain"]); w.s.set_epoch_note(3, "selftest")
    v = w.s.commit("selftest"); assert w.s.versions()[-1].ok and v.n >= 1
    print("selftest passed:", n, "events,", len(w.s.stages), "epochs staged")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("file", nargs="?")
    ap.add_argument("--selftest", action="store_true")
    a, _ = ap.parse_known_args(argv)
    if a.selftest:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        QtCore.QStandardPaths.setTestModeEnabled(True)
    app = QtWidgets.QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME); app.setOrganizationName("PSGLegStudio")
    w = Main()
    w.show()
    if a.selftest:
        import shutil
        shutil.rmtree(data_dir() / "demo", ignore_errors=True)
        selftest(app, w)
        return 0
    if w.auto_update.isChecked():
        w.check_updates(quiet=True)
    if a.file:
        w.open(a.file)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
