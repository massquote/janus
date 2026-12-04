# PyInstaller build: uv run pyinstaller janus.spec --noconfirm
# Output: dist\Janus\Janus.exe (no console) and dist\Janus\janus-hook.exe (the Claude Code hook)
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

QT_UNUSED = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtQuickWidgets",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.Qt3DCore", "PySide6.Qt3DRender",
    "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtSql", "PySide6.QtTest",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtSerialPort", "PySide6.QtSpatialAudio",
]
OTHER_UNUSED = ["tkinter", "numpy", "matplotlib", "IPython", "pytest"]

app = Analysis(
    ["launcher.py"],
    pathex=["."],
    datas=[("janus/overlay/cube.frag", "janus/overlay"), ("assets/janus.ico", "assets"),
           ("docs/janus-remote.html", "docs")]
          + copy_metadata("mcp"),
    hiddenimports=collect_submodules("janus") + collect_submodules("pywinauto")
                  + collect_submodules("comtypes") + collect_submodules("uvicorn")
                  + ["win32timezone", "OpenGL.platform.win32"],
    excludes=QT_UNUSED + OTHER_UNUSED,
)
app_exe = EXE(
    PYZ(app.pure), app.scripts, [], exclude_binaries=True,
    name="Janus", console=False, icon="assets/janus.ico",
)

hook = Analysis(["janus/hook.py"], excludes=["PySide6", "mcp"] + OTHER_UNUSED)
hook_exe = EXE(
    PYZ(hook.pure), hook.scripts, hook.binaries, hook.datas,
    name="janus-hook", console=True, icon="assets/janus.ico",
)

COLLECT(app_exe, app.binaries, app.datas, hook_exe, name="Janus")
