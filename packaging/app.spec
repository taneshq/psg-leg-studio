# PyInstaller recipe. On a Mac this makes "PSG Leg Studio.app".
import os, sys
root = os.path.dirname(SPECPATH)
sys.path.insert(0, root)
from psgleg import __version__, APP_NAME
mac = sys.platform == "darwin"
sign = os.environ.get("CODESIGN_IDENTITY") or None
a = Analysis([os.path.join(root, "run.py")], pathex=[root],
             datas=[(os.path.join(root, "LICENSE"), ".")],
             hiddenimports=["PyQt6.QtNetwork", "psgleg.algorithms", "psgleg.events", "scipy.signal", "scipy.ndimage"],
             excludes=["tkinter", "matplotlib", "PyQt6.QtWebEngineCore", "PyQt6.QtQml", "PyQt6.QtQuick", "pytest", "pyedflib", "pyqtgraph"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=APP_NAME, console=False, upx=False,
          icon=os.path.join(SPECPATH, "icon.png") if mac else None, codesign_identity=sign,
          entitlements_file=os.path.join(SPECPATH, "entitlements.plist") if sign else None)
coll = COLLECT(exe, a.binaries, a.datas, name=APP_NAME, upx=False)
if mac:
    app = BUNDLE(coll, name=APP_NAME + ".app", icon=os.path.join(SPECPATH, "icon.png"),
                 bundle_identifier=os.environ.get("BUNDLE_ID", "ai.somnalab.psglegstudio"), version=__version__,
                 info_plist={"NSHighResolutionCapable": True, "LSMinimumSystemVersion": "14.4",      # bundled numpy and scipy need it
                              "LSApplicationCategoryType": "public.app-category.medical"})
