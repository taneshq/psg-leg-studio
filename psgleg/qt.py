"""Uses PyQt6, or PySide6 (LGPL) if PyQt6 is not installed."""
try:
    from PyQt6 import QtCore, QtGui, QtWidgets
    from PyQt6.QtCore import pyqtSignal as Signal, Qt
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Signal, Qt
__all__ = ["QtCore", "QtGui", "QtWidgets", "Signal", "Qt"]
