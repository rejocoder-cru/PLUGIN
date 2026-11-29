"""Auto-captions (Whisper) and SRT import, rendered as CapCut-style ASS subtitles."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Callable, Optional

from . import ffmpeg as ff
from .project import Captions, Project


@dataclass
class Word:
    start: float
    end: float
    text: str


@dataclass
class Cue:
    start: float
    end: float
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


# --------------------------------------------------------------------------- SRT

_TS = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)")


def _ts(s: str) -> float:
    m = _TS.search(s)
    if not m:
        raise ValueError(f"Noto'g'ri SRT vaqti: {s}")
    h, mi, se, ms = m.groups()
    return int(h) * 3600 + int(mi) * 60 + int(se) + int(ms.ljust(3, "0")[:3]) / 1000


def parse_srt(path: str) -> list[Cue]:
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        blocks = re.split(r"\n\s*\n", fh.read().replace("\r\n", "\n").strip())
    cues = []
    for b in blocks:
        lines = [l for l in b.split("\n") if l.strip()]
        idx = next((k for k, l in enumerate(lines) if "-->" in l), None)
        if idx is None:
            continue
        a, b2 = lines[idx].split("-->")
        text = " ".join(lines[idx + 1:]).strip()
        text = re.sub(r"<[^>]+>", "", text)
        if text:
            cues.append(Cue(_ts(a), _ts(b2), [Word(_ts(a), _ts(b2), text)]))
    return cues


def _srt_ts(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def write_srt(cues: list[Cue], path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        for i, c in enumerate(cues, 1):
            fh.write(f"{i}\n{_srt_ts(c.start)} --> {_srt_ts(c.end)}\n{c.text}\n\n")


# --------------------------------------------------------------------------- Whisper

def transcribe(audio_path: str, model: str = "small", language: Optional[str] = None,
               progress: Optional[Callable[[float], None]] = None) -> list[Word]:
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as e:  # pragma: no cover - optional dependency
        raise RuntimeError(
            "Avto-subtitr uchun 'faster-whisper' kerak: pip install \"montaj[captions]\""
        ) from e
    try:
        return _run_whisper(WhisperModel, "auto", audio_path, model, language, progress)
    except RuntimeError as e:
        # device="auto" picks CUDA whenever a GPU is visible, but fails later if the CUDA
        # libraries (cuBLAS/cuDNN) are missing. Fall back to the CPU.
        if not any(k in str(e).lower() for k in ("cuda", "cublas", "cudnn")):
            raise
        return _run_whisper(WhisperModel, "cpu", audio_path, model, language, progress)


def _run_whisper(WhisperModel, device, audio_path, model, language, progress) -> list[Word]:
    wm = WhisperModel(model, device=device, compute_type="int8")
    segments, info = wm.transcribe(audio_path, language=language or None,
                                   word_timestamps=True, vad_filter=True)
    words: list[Word] = []
    dur = getattr(info, "duration", 0) or 0
    for seg in segments:
        for w in seg.words or []:
            txt = w.word.strip()
            if txt:
                words.append(Word(float(w.start), float(w.end), txt))
        if progress and dur:
            progress(min(1.0, seg.end / dur))
    return words


_UZ_MAP = str.maketrans({"ş": "sh", "Ş": "Sh", "ç": "ch", "Ç": "Ch", "ğ": "g'", "Ğ": "G'",
                         "ı": "i", "İ": "I", "ü": "u", "Ü": "U", "ö": "o'", "Ö": "O'",
                         "ä": "a", "Ä": "A", "ə": "a", "Ə": "A"})


def normalize_uz(text: str) -> str:
    """Whisper often writes Uzbek with Turkish/Azerbaijani letters (ş, ü, ı...).

    Map them to the official Uzbek Latin alphabet (sh, u, i...).
    """
    return text.translate(_UZ_MAP)


def group_words(words: list[Word], max_words: int = 4, max_gap: float = 0.8) -> list[Cue]:
    cues: list[Cue] = []
    cur: list[Word] = []
    for w in words:
        if cur and (len(cur) >= max_words or w.start - cur[-1].end > max_gap
                    or cur[-1].text.endswith((".", "!", "?"))):
            cues.append(Cue(cur[0].start, cur[-1].end, cur))
            cur = []
        cur.append(w)
    if cur:
        cues.append(Cue(cur[0].start, cur[-1].end, cur))
    return cues


# --------------------------------------------------------------------------- ASS

_NAMED = {"white": "FFFFFF", "black": "000000", "yellow": "FFFF00", "red": "FF0000",
          "green": "00FF00", "blue": "0000FF", "cyan": "00FFFF", "magenta": "FF00FF",
          "orange": "FFA500"}


def ass_color(c: str, alpha: int = 0) -> str:
    c = c.strip().lower()
    hexv = _NAMED.get(c) or c.lstrip("#").replace("0x", "")
    if not re.fullmatch(r"[0-9a-f]{6}", hexv):
        hexv = "FFFFFF"
    r, g, b = hexv[0:2], hexv[2:4], hexv[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ass_ts(t: float) -> str:
    cs = int(round(max(0.0, t) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"


def _esc(t: str) -> str:
    return t.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def build_ass(cues: list[Cue], W: int, H: int, style: Captions) -> str:
    size = style.size or int(min(W, H) * 0.075)
    align = {"bottom": 2, "center": 5, "top": 8}.get(style.position, 2)
    margin_v = int(H * (0.18 if style.position == "bottom" else 0.08))
    font = style.font or "Arial"
    hdr = (
        "[Script Info]\nScriptType: v4.00+\nWrapStyle: 0\nScaledBorderAndShadow: yes\n"
        f"PlayResX: {W}\nPlayResY: {H}\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour,"
        " Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline,"
        " Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{font},{size},{ass_color(style.color)},{ass_color(style.highlight)},"
        f"&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{max(2, size // 14)},{max(1, size // 30)},"
        f"{align},{int(W * 0.06)},{int(W * 0.06)},{margin_v},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    hl = ass_color(style.highlight)
    lines = []
    for cue in cues:
        words = [w.text.upper() if style.uppercase else w.text for w in cue.words]
        if len(cue.words) == 1:
            lines.append(f"Dialogue: 0,{_ass_ts(cue.start)},{_ass_ts(cue.end)},Default,,0,0,0,,"
                         f"{_esc(words[0])}")
            continue
        # one event per word, the spoken word highlighted (CapCut "karaoke" captions)
        for k, w in enumerate(cue.words):
            st = w.start if k else cue.start
            en = cue.words[k + 1].start if k + 1 < len(cue.words) else cue.end
            if en <= st:
                continue
            parts = [(f"{{\\c{hl}}}{_esc(t)}{{\\r}}" if n == k else _esc(t))
                     for n, t in enumerate(words)]
            lines.append(f"Dialogue: 0,{_ass_ts(st)},{_ass_ts(en)},Default,,0,0,0,,{' '.join(parts)}")
    return hdr + "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- project glue

def project_cues(project: Project, plan, workdir: str,
                 progress: Optional[Callable[[float], None]] = None) -> list[Cue]:
    cap = project.captions
    assert cap is not None
    if cap.srt:
        return parse_srt(cap.srt)
    words: list[Word] = []
    usable = [cp for cp in plan.clips
              if cp.info.has_audio and not cp.clip.mute and not cp.clip.reverse and not cp.info.is_image]
    for n, cp in enumerate(usable):
        wav = os.path.join(workdir, f"asr{n}.wav")
        ff.run(["-ss", f"{cp.clip.start:.3f}", "-t", f"{cp.seg:.3f}", "-i", cp.clip.src,
                "-vn", "-ac", "1", "-ar", "16000", wav])
        part = transcribe(wav, cap.model, cap.language,
                          progress=(lambda f, n=n: progress((n + f) / len(usable))) if progress else None)
        sp = cp.clip.speed
        if (cap.language or "").lower() == "uz":
            part = [Word(w.start, w.end, normalize_uz(w.text)) for w in part]
        for w in part:
            s, e = cp.offset + w.start / sp, cp.offset + w.end / sp
            if s < cp.offset + cp.dur:
                words.append(Word(s, min(e, cp.offset + cp.dur), w.text))
    return group_words(words, cap.max_words)


def build_for_project(project: Project, plan, workdir: str,
                      progress: Optional[Callable[[float], None]] = None) -> str:
    cues = project_cues(project, plan, workdir, progress)
    name = "captions.ass"
    with open(os.path.join(workdir, name), "w", encoding="utf-8") as fh:
        fh.write(build_ass(cues, plan.width, plan.height, project.captions))
    return name
