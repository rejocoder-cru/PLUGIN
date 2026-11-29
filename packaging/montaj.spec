# PyInstaller spec: pyinstaller packaging/montaj.spec
# Expects ffmpeg.exe and ffprobe.exe in ./bin (packaging/build_windows.ps1 downloads them).
import os
from PyInstaller.utils.hooks import collect_all

root = os.path.abspath(os.path.join(SPECPATH, ".."))
datas, binaries, hidden = [], [], []
for exe in ("ffmpeg.exe", "ffprobe.exe", "ffmpeg", "ffprobe"):
    p = os.path.join(root, "bin", exe)
    if os.path.exists(p):
        binaries.append((p, "ffmpeg"))

# Optional auto-captions (faster-whisper) — bundled only if installed in the build env.
for pkg in ("faster_whisper", "ctranslate2", "onnxruntime", "tokenizers"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass

a = Analysis([os.path.join(SPECPATH, "montaj_launcher.pyw")], pathex=[root], binaries=binaries,
             datas=datas, hiddenimports=hidden + ["PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets"],
             excludes=["tkinter"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Montaj", console=False,
          icon=None)
coll = COLLECT(exe, a.binaries, a.datas, name="Montaj")
