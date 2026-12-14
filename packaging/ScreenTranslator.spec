# PyInstaller spec - one-folder build (faster start than --onefile, which unpacks to %TEMP% on every launch).
# Build:  pyinstaller packaging/ScreenTranslator.spec --noconfirm --clean     (run from the project root, on Windows)
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
datas = collect_data_files("rapidocr_onnxruntime")            # OCR models (*.onnx) + config.yaml MUST be bundled
datas += [(str(ROOT / "assets" / "app.ico"), "assets")]
hidden = collect_submodules("rapidocr_onnxruntime") + ["deep_translator", "onnxruntime"]

# Qt modules this app never imports (they exist only with the full PySide6 wheel, excluded defensively)
EXCLUDE_QT = ["PySide6." + n for n in (
    "QtWebEngineCore", "QtWebEngineWidgets", "QtWebEngineQuick", "QtPdf", "QtPdfWidgets", "QtQml", "QtQuick",
    "QtQuickWidgets", "Qt3DCore", "Qt3DRender", "QtMultimedia", "QtMultimediaWidgets", "QtCharts",
    "QtDataVisualization", "QtBluetooth", "QtSensors", "QtSerialPort", "QtSql", "QtTest", "QtDesigner")]

a = Analysis([str(ROOT / "main.py")], pathex=[str(ROOT)], datas=datas, hiddenimports=hidden,
             excludes=EXCLUDE_QT + ["tkinter", "pytest", "unittest", "matplotlib", "pandas", "scipy"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="ScreenTranslator", console=False,
          icon=str(ROOT / "assets" / "app.ico"), upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="ScreenTranslator", upx=False)
