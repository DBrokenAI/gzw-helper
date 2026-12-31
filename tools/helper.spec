# Builds "Gray Zone helper.exe":  .venv\Scripts\python.exe -m PyInstaller tools/helper.spec --noconfirm
# Only the program goes in. The guide's data is fetched by each PC itself.
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = Path(SPECPATH).parent
G = ROOT / "gzwhelper"
datas = [(str(G / f), "gzwhelper") for f in ("ui.html", "live.html", "town.js", "app.png", "app.ico")]
datas += [(str(G / "lib"), "gzwhelper/lib"), (str(G / "seed"), "gzwhelper/seed")] + collect_data_files("rapidocr")
binaries, hidden = [], []
for name in ("py_mini_racer", "windows_capture"):
    d, b, h = collect_all(name)
    datas += d; binaries += b; hidden += h
a = Analysis([str(ROOT / "tools" / "exe_start.py")], pathex=[str(ROOT)], binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=["pytest", "_pytest", "tkinter", "matplotlib", "PyQt5", "PyQt6", "PySide6", "torch"])
a.binaries = [b for b in a.binaries if "videoio_ffmpeg" not in b[0]]        # video files are never opened
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, name="Gray Zone helper", icon=str(G / "app.ico"), console=False, upx=False)
