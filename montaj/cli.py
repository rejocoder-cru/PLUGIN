"""Command line interface: `montaj <command> ...`.

Every quick command builds a Project and renders it with the same engine the GUI uses.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from . import ffmpeg as ff
from .presets import (ASPECT_PRESETS, EFFECTS, FIT_MODES, FORMATS, LOOKS, QUALITY_PRESETS,
                      TRANSITIONS)
from .project import AudioTrack, Captions, Clip, Output, Project, TextItem, Transition
from .render import render_project


def _progress(frac: float, msg: str) -> None:
    bar = "#" * int(frac * 30)
    sys.stderr.write(f"\r[{bar:<30}] {frac * 100:5.1f}%  {msg:<40}")
    sys.stderr.flush()
    if frac >= 1:
        sys.stderr.write("\n")


def _output_from(a) -> Output:
    return Output(preset=a.preset, fps=a.fps, fit=a.fit, quality=a.quality, format=a.format or "mp4",
                  loudnorm=a.loudnorm)


def _out_opts(p: argparse.ArgumentParser) -> None:
    p.add_argument("-o", "--output", required=True, help="natija fayli")
    p.add_argument("--preset", default="source",
                   help=f"kanvas: source, WxH yoki {', '.join(ASPECT_PRESETS)}")
    p.add_argument("--fit", default="blur", choices=list(FIT_MODES))
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--quality", default="standard", choices=list(QUALITY_PRESETS))
    p.add_argument("--format", default=None, choices=list(FORMATS),
                   help="ko'rsatilmasa fayl kengaytmasidan aniqlanadi")
    p.add_argument("--loudnorm", action="store_true", help="ovozni ijtimoiy tarmoq darajasiga tenglash")


def _fmt_from_ext(path: str, fmt: str | None) -> str:
    if fmt:
        return fmt
    ext = Path(path).suffix.lower().lstrip(".")
    return {"mp4": "mp4", "m4v": "mp4", "mov": "mov", "webm": "webm", "gif": "gif",
            "mp3": "mp3"}.get(ext, "mp4")


def _render(proj: Project, a) -> None:
    proj.output.format = _fmt_from_ext(a.output, getattr(a, "format", None))
    plan = render_project(proj, a.output, progress=_progress)
    print(f"Saqlandi: {a.output}  ({plan.width}x{plan.height}, {plan.duration:.2f} s)")


def _parse_time(s: str | None) -> float | None:
    if s is None:
        return None
    parts = [float(x) for x in s.split(":")]
    t = 0.0
    for x in parts:
        t = t * 60 + x
    return t


# ---------------------------------------------------------------------------- commands

def cmd_probe(a):
    for f in a.files:
        i = ff.probe(f)
        print(json.dumps({"file": f, "kind": i.kind, "duration": round(i.duration, 3),
                          "width": i.width, "height": i.height, "fps": round(i.fps, 3),
                          "audio": i.has_audio}, ensure_ascii=False))


def cmd_render(a):
    proj = Project.load(a.project)
    if a.output_preset:
        proj.output.preset = a.output_preset
    plan = render_project(proj, a.output, progress=_progress)
    print(f"Saqlandi: {a.output}  ({plan.width}x{plan.height}, {plan.duration:.2f} s)")


def cmd_trim(a):
    clip = Clip(src=a.input, start=_parse_time(a.start) or 0, end=_parse_time(a.end))
    _render(Project(clips=[clip], output=_output_from(a)), a)


def cmd_cut(a):
    """Remove a section from the middle (VN 'delete segment')."""
    s, e = _parse_time(a.start), _parse_time(a.end)
    clips = []
    if s and s > 0:
        clips.append(Clip(src=a.input, start=0, end=s))
    clips.append(Clip(src=a.input, start=e))
    _render(Project(clips=clips, output=_output_from(a)), a)


def cmd_merge(a):
    tr = Transition(a.transition, a.transition_duration) if a.transition else None
    clips = [Clip(src=f, duration=a.image_duration, transition=tr) for f in a.inputs]
    _render(Project(clips=clips, output=_output_from(a)), a)


def cmd_speed(a):
    clip = Clip(src=a.input, speed=a.factor, reverse=a.reverse)
    _render(Project(clips=[clip], output=_output_from(a)), a)


def cmd_resize(a):
    a.preset = a.to
    _render(Project(clips=[Clip(src=a.input)], output=_output_from(a)), a)


def cmd_filter(a):
    clip = Clip(src=a.input, look=a.look, effects=a.effect or [], brightness=a.brightness,
                contrast=a.contrast, saturation=a.saturation, lut=a.lut)
    _render(Project(clips=[clip], output=_output_from(a)), a)


def cmd_text(a):
    t = TextItem(text=a.text.replace("\\n", "\n"), start=a.start, end=a.end, x=a.x, y=a.y,
                 size=a.size, style=a.style, color=a.color, font=a.font, animation=a.animation)
    _render(Project(clips=[Clip(src=a.input)], texts=[t], output=_output_from(a)), a)


def cmd_music(a):
    tr = AudioTrack(src=a.music, start=a.start, volume=a.volume, fade_in=a.fade_in,
                    fade_out=a.fade_out, loop=a.loop, duck=a.duck)
    clip = Clip(src=a.input, volume=a.original_volume, mute=a.mute_original)
    _render(Project(clips=[clip], audio=[tr], output=_output_from(a)), a)


def cmd_captions(a):
    cap = Captions(auto=not a.srt, srt=a.srt, language=a.language, model=a.model,
                   position=a.position, uppercase=a.uppercase, max_words=a.max_words,
                   color=a.color, highlight=a.highlight)
    proj = Project(clips=[Clip(src=a.input)], captions=cap, output=_output_from(a))
    _render(proj, a)


def cmd_transcribe(a):
    """Write an .srt without rendering video."""
    import tempfile
    from . import captions as capmod
    with tempfile.TemporaryDirectory() as td:
        wav = str(Path(td) / "a.wav")
        ff.run(["-i", a.input, "-vn", "-ac", "1", "-ar", "16000", wav])
        words = capmod.transcribe(wav, a.model, a.language)
    if (a.language or "").lower() == "uz":
        words = [capmod.Word(w.start, w.end, capmod.normalize_uz(w.text)) for w in words]
    cues = capmod.group_words(words, a.max_words)
    capmod.write_srt(cues, a.output)
    print(f"Saqlandi: {a.output} ({len(cues)} ta subtitr)")


def cmd_thumbnail(a):
    ff.run(["-ss", str(_parse_time(a.time) or 0), "-i", a.input, "-frames:v", "1", "-q:v", "2",
            a.output])
    print(f"Saqlandi: {a.output}")


def cmd_extract_audio(a):
    ext = Path(a.output).suffix.lower()
    codec = {".mp3": ["-c:a", "libmp3lame", "-b:a", "192k"], ".wav": ["-c:a", "pcm_s16le"],
             ".m4a": ["-c:a", "aac", "-b:a", "192k"]}.get(ext, [])
    ff.run(["-i", a.input, "-vn", *codec, a.output])
    print(f"Saqlandi: {a.output}")


def cmd_presets(a):
    print("Kanvas presetlari:")
    for k, (w, h, label) in ASPECT_PRESETS.items():
        print(f"  {k:<12} {w}x{h:<6} {label}")
    print("Joylash:", ", ".join(FIT_MODES))
    print("Filtrlar:", ", ".join(LOOKS))
    print("Effektlar:", ", ".join(EFFECTS))
    print("O'tishlar:", ", ".join(TRANSITIONS))
    print("Sifat:", ", ".join(QUALITY_PRESETS))
    print("Formatlar:", ", ".join(FORMATS))


def cmd_gui(a):
    from .gui.app import main as gui_main
    gui_main(a.project)


# ---------------------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="montaj", description="FFmpeg asosidagi kuchli video montaj vositasi")
    p.add_argument("--version", action="version", version=f"montaj {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("gui", help="oynali dasturni ochish")
    s.add_argument("project", nargs="?")
    s.set_defaults(fn=cmd_gui)

    s = sub.add_parser("probe", help="media haqida ma'lumot")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_probe)

    s = sub.add_parser("render", help="loyiha (.json) ni eksport qilish")
    s.add_argument("project")
    s.add_argument("-o", "--output", required=True)
    s.add_argument("--output-preset", help="kanvas presetini almashtirish")
    s.set_defaults(fn=cmd_render)

    s = sub.add_parser("trim", help="videoni kesib olish (boshi/oxiri)")
    s.add_argument("input")
    s.add_argument("--start", help="soniya yoki MM:SS")
    s.add_argument("--end")
    _out_opts(s)
    s.set_defaults(fn=cmd_trim)

    s = sub.add_parser("cut", help="o'rtadagi bo'lakni o'chirish")
    s.add_argument("input")
    s.add_argument("--start", required=True)
    s.add_argument("--end", required=True)
    _out_opts(s)
    s.set_defaults(fn=cmd_cut)

    s = sub.add_parser("merge", help="videolar/rasmlarni birlashtirish")
    s.add_argument("inputs", nargs="+")
    s.add_argument("--transition", choices=TRANSITIONS)
    s.add_argument("--transition-duration", type=float, default=0.5)
    s.add_argument("--image-duration", type=float, default=3.0)
    _out_opts(s)
    s.set_defaults(fn=cmd_merge)

    s = sub.add_parser("speed", help="tezlikni o'zgartirish / teskari qo'yish")
    s.add_argument("input")
    s.add_argument("factor", type=float, help="0.25 = sekin, 2 = tez")
    s.add_argument("--reverse", action="store_true")
    _out_opts(s)
    s.set_defaults(fn=cmd_speed)

    s = sub.add_parser("resize", help="Reels/TikTok/YouTube formatiga o'tkazish")
    s.add_argument("input")
    s.add_argument("--to", required=True, help=", ".join(ASPECT_PRESETS))
    _out_opts(s)
    s.set_defaults(fn=cmd_resize)

    s = sub.add_parser("filter", help="rang filtri, LUT va effektlar")
    s.add_argument("input")
    s.add_argument("--look", default="none", choices=list(LOOKS))
    s.add_argument("--effect", action="append", choices=list(EFFECTS))
    s.add_argument("--brightness", type=float, default=0.0)
    s.add_argument("--contrast", type=float, default=1.0)
    s.add_argument("--saturation", type=float, default=1.0)
    s.add_argument("--lut", help=".cube fayl")
    _out_opts(s)
    s.set_defaults(fn=cmd_filter)

    s = sub.add_parser("text", help="matn qo'shish")
    s.add_argument("input")
    s.add_argument("text")
    s.add_argument("--start", type=float, default=0)
    s.add_argument("--end", type=float)
    s.add_argument("--x", default="center")
    s.add_argument("--y", default="bottom")
    s.add_argument("--size", type=int, default=64)
    s.add_argument("--style", default="classic")
    s.add_argument("--color")
    s.add_argument("--font")
    s.add_argument("--animation", default="fade", choices=["none", "fade", "slide_up"])
    _out_opts(s)
    s.set_defaults(fn=cmd_text)

    s = sub.add_parser("music", help="musiqa / ovoz qo'shish")
    s.add_argument("input")
    s.add_argument("music")
    s.add_argument("--start", type=float, default=0)
    s.add_argument("--volume", type=float, default=0.4)
    s.add_argument("--original-volume", type=float, default=1.0)
    s.add_argument("--mute-original", action="store_true")
    s.add_argument("--fade-in", type=float, default=1.0)
    s.add_argument("--fade-out", type=float, default=2.0)
    s.add_argument("--loop", action="store_true")
    s.add_argument("--duck", action="store_true", help="gapirganda musiqani pasaytirish")
    _out_opts(s)
    s.set_defaults(fn=cmd_music)

    s = sub.add_parser("captions", help="avto-subtitr (Whisper) yoki SRT ni yozib qo'yish")
    s.add_argument("input")
    s.add_argument("--srt")
    s.add_argument("--language", help="uz, ru, en ... (bo'sh = avtomatik)")
    s.add_argument("--model", default="small")
    s.add_argument("--position", default="bottom", choices=["bottom", "center", "top"])
    s.add_argument("--uppercase", action="store_true")
    s.add_argument("--max-words", type=int, default=4)
    s.add_argument("--color", default="white")
    s.add_argument("--highlight", default="#FFE600")
    _out_opts(s)
    s.set_defaults(fn=cmd_captions)

    s = sub.add_parser("transcribe", help="nutqni .srt faylga yozish")
    s.add_argument("input")
    s.add_argument("-o", "--output", required=True)
    s.add_argument("--language")
    s.add_argument("--model", default="small")
    s.add_argument("--max-words", type=int, default=7)
    s.set_defaults(fn=cmd_transcribe)

    s = sub.add_parser("thumbnail", help="kadrni rasm qilib olish")
    s.add_argument("input")
    s.add_argument("--time", default="0")
    s.add_argument("-o", "--output", required=True)
    s.set_defaults(fn=cmd_thumbnail)

    s = sub.add_parser("extract-audio", help="videodan audioni ajratish")
    s.add_argument("input")
    s.add_argument("-o", "--output", required=True)
    s.set_defaults(fn=cmd_extract_audio)

    s = sub.add_parser("presets", help="barcha presetlar ro'yxati")
    s.set_defaults(fn=cmd_presets)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except (ff.FFmpegError, ValueError, RuntimeError, FileNotFoundError) as e:
        sys.stderr.write(f"\nXato: {e}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
