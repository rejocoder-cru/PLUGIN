"""Thin, dependency-free wrapper around the ffmpeg / ffprobe binaries."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif", ".tiff"}
AUDIO_EXTS = {".mp3", ".wav", ".aac", ".m4a", ".flac", ".ogg", ".opus", ".wma"}


class FFmpegError(RuntimeError):
    """Raised when ffmpeg/ffprobe fails or is missing."""


def _bundled_dir() -> Optional[Path]:
    """Directory holding a bundled ffmpeg (PyInstaller build or ./bin next to the package)."""
    candidates = []
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        candidates += [base / "ffmpeg", base]
    candidates.append(Path(__file__).resolve().parent.parent / "bin")
    for c in candidates:
        if (c / _exe("ffmpeg")).exists():
            return c
    return None


def _exe(name: str) -> str:
    return name + ".exe" if os.name == "nt" else name


def find_binary(name: str) -> str:
    """Locate ffmpeg/ffprobe: env override, bundled copy, then PATH."""
    env = os.environ.get(f"MONTAJ_{name.upper()}")
    if env:
        return env
    bundled = _bundled_dir()
    if bundled:
        return str(bundled / _exe(name))
    found = shutil.which(name)
    if not found:
        raise FFmpegError(
            f"'{name}' topilmadi. FFmpeg o'rnating yoki MONTAJ_{name.upper()} o'zgaruvchisini belgilang."
        )
    return found


def _no_window_flags() -> dict:
    # Prevent a console window flashing for every ffmpeg call on Windows GUI builds.
    if os.name == "nt":
        return {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
    return {}


@dataclass
class MediaInfo:
    path: str
    duration: float
    width: int = 0
    height: int = 0
    fps: float = 0.0
    has_video: bool = False
    has_audio: bool = False
    is_image: bool = False
    rotation: int = 0

    @property
    def kind(self) -> str:
        if self.is_image:
            return "image"
        if self.has_video:
            return "video"
        return "audio"


def _parse_rate(rate: str) -> float:
    try:
        num, den = rate.split("/")
        return float(num) / float(den) if float(den) else 0.0
    except (ValueError, ZeroDivisionError):
        return 0.0


def probe(path: str | os.PathLike) -> MediaInfo:
    path = str(path)
    if not os.path.exists(path):
        raise FFmpegError(f"Fayl topilmadi: {path}")
    cmd = [find_binary("ffprobe"), "-v", "error", "-print_format", "json",
           "-show_format", "-show_streams", path]
    res = subprocess.run(cmd, capture_output=True, text=True, **_no_window_flags())
    if res.returncode != 0:
        raise FFmpegError(f"ffprobe xatosi ({path}): {res.stderr.strip()}")
    data = json.loads(res.stdout or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    ext = Path(path).suffix.lower()
    info = MediaInfo(path=path, duration=float(fmt.get("duration") or 0.0))
    for s in streams:
        if s.get("codec_type") == "video" and not info.has_video:
            disp = s.get("disposition", {})
            if disp.get("attached_pic"):
                continue  # album art inside an mp3
            info.has_video = True
            info.width = int(s.get("width") or 0)
            info.height = int(s.get("height") or 0)
            info.fps = _parse_rate(s.get("avg_frame_rate") or s.get("r_frame_rate") or "0/1")
            rot = s.get("tags", {}).get("rotate")
            for sd in s.get("side_data_list", []) or []:
                if "rotation" in sd:
                    rot = sd["rotation"]
            if rot is not None:
                info.rotation = int(float(rot)) % 360
                if info.rotation in (90, 270):
                    info.width, info.height = info.height, info.width
            if not info.duration and s.get("duration"):
                info.duration = float(s["duration"])
        elif s.get("codec_type") == "audio":
            info.has_audio = True
    still_ext = ext in IMAGE_EXTS and not (ext in {".gif", ".webp"} and info.duration > 0.05)
    info.is_image = info.has_video and (still_ext or (info.duration <= 0.05 and ext not in AUDIO_EXTS))
    if info.is_image:
        info.duration = 0.0
        info.has_audio = False
    return info


_VERSION_CACHE: dict[str, Optional[int]] = {}


def major_version() -> Optional[int]:
    """Major version of the ffmpeg binary (None for git builds like 'N-12345-g...')."""
    exe = find_binary("ffmpeg")
    if exe not in _VERSION_CACHE:
        import re
        try:
            out = subprocess.run([exe, "-hide_banner", "-version"], capture_output=True,
                                 text=True, **_no_window_flags()).stdout
            m = re.search(r"ffmpeg version n?(\d+)\.", out)
            _VERSION_CACHE[exe] = int(m.group(1)) if m else None
        except OSError:
            _VERSION_CACHE[exe] = None
    return _VERSION_CACHE[exe]


def filter_script_args(path: str) -> list[str]:
    """Read the filter graph from a file.

    ``-filter_complex_script`` was removed in FFmpeg 8; FFmpeg 7+ reads any option's value
    from a file with the ``-/option`` prefix instead. Git builds count as new.
    """
    v = major_version()
    if v is not None and v < 7:
        return ["-filter_complex_script", path]
    return ["-/filter_complex", path]


ProgressCb = Callable[[float], None]


def run(args: Sequence[str], *, total: float = 0.0, progress: Optional[ProgressCb] = None,
        cwd: Optional[str] = None, cancel: Optional[Callable[[], bool]] = None) -> None:
    """Run ffmpeg with the given arguments (without the binary).

    ``progress`` receives a 0..1 fraction parsed from ``-progress pipe:1``.
    ``cancel`` is polled; returning True terminates ffmpeg.
    """
    cmd = [find_binary("ffmpeg"), "-hide_banner", "-nostdin", "-y",
           "-progress", "pipe:1", "-nostats", "-loglevel", "error", *args]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, cwd=cwd, **_no_window_flags())
    stderr_lines: list[str] = []

    import threading

    def _drain():
        assert proc.stderr is not None
        for line in proc.stderr:
            stderr_lines.append(line)

    t = threading.Thread(target=_drain, daemon=True)
    t.start()
    assert proc.stdout is not None
    for line in proc.stdout:
        if cancel and cancel():
            proc.terminate()
            proc.wait()
            raise FFmpegError("Bekor qilindi")
        key, _, val = line.strip().partition("=")
        if progress and total > 0 and key == "out_time_us":
            try:
                progress(min(1.0, max(0.0, int(val) / 1e6 / total)))
            except ValueError:
                pass
    proc.wait()
    t.join(timeout=2)
    if proc.returncode != 0:
        raise FFmpegError("ffmpeg xatosi:\n" + "".join(stderr_lines[-30:]))
    if progress:
        progress(1.0)
