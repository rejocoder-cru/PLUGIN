import json
import subprocess
import sys
from pathlib import Path

import pytest

from montaj import ffmpeg as ff
from montaj.captions import Cue, Word, build_ass, group_words, parse_srt, write_srt
from montaj.project import (AudioTrack, Captions, Clip, Output, Overlay, Project, TextItem,
                            Transition)
from montaj.render import Renderer, atempo_chain, pos_expr, render_project, timeline_layout


def _gen(args, out):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args, str(out)], check=True)
    return str(out)


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    d = tmp_path_factory.mktemp("media")
    return {
        "a": _gen(["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4", "-f", "lavfi",
                   "-i", "sine=frequency=440:duration=4", "-shortest", "-c:v", "libx264",
                   "-c:a", "aac"], d / "a.mp4"),
        "b": _gen(["-f", "lavfi", "-i", "testsrc=size=360x640:rate=25:duration=3", "-c:v",
                   "libx264"], d / "b_silent.mp4"),
        "music": _gen(["-f", "lavfi", "-i", "sine=frequency=220:duration=10"], d / "m.mp3"),
        "img": _gen(["-f", "lavfi", "-i", "testsrc=size=400x300", "-frames:v", "1"], d / "p.png"),
        "dir": d,
    }


def _dur(path):
    return ff.probe(path).duration


def test_probe(media):
    a = ff.probe(media["a"])
    assert a.kind == "video" and a.has_audio and a.width == 640 and abs(a.duration - 4) < 0.1
    assert ff.probe(media["img"]).is_image
    m = ff.probe(media["music"])
    assert m.kind == "audio" and not m.has_video


def test_atempo_chain():
    assert atempo_chain(1) == []
    assert atempo_chain(0.25) == ["atempo=0.5", "atempo=0.500000"]
    assert atempo_chain(4) == ["atempo=2.0", "atempo=2.000000"]


def test_pos_expr():
    assert pos_expr("center", "x", "w", "text_w") == "(w-text_w)/2"
    assert pos_expr(0.5, "y", "H", "h") == "H*0.5000-h/2"
    assert pos_expr(120, "x", "W", "w") == "120.0"
    with pytest.raises(ValueError):
        pos_expr("nowhere", "x", "W", "w")


def test_validation():
    p = Project(clips=[Clip(src="x.mp4", speed=20, look="nope")])
    errs = p.validate()
    assert any("tezlik" in e for e in errs) and any("filtr" in e for e in errs)
    assert Project().validate()


def test_project_roundtrip(tmp_path, media):
    p = Project(clips=[Clip(src=media["a"], transition=Transition("wipeleft", 0.3))],
                texts=[TextItem(text="Salom")], captions=Captions(srt="x.srt"),
                output=Output(preset="tiktok"))
    f = tmp_path / "p.json"
    p.save(f)
    q = Project.load(f)
    assert q.clips[0].transition.type == "wipeleft"
    assert q.captions.srt == str((tmp_path / "x.srt").resolve())
    with pytest.raises(ValueError):
        Project.from_dict({"clips": [{"src": "a", "bogus": 1}]})


def test_trim_speed_resize(tmp_path, media):
    out = tmp_path / "o.mp4"
    proj = Project(clips=[Clip(src=media["a"], start=1, end=3, speed=2)],
                   output=Output(preset="tiktok", quality="draft"))
    plan = render_project(proj, str(out))
    info = ff.probe(out)
    assert (info.width, info.height) == (1080, 1920)
    assert abs(info.duration - 1.0) < 0.1 and plan.duration == pytest.approx(1.0)
    assert info.has_audio


def test_transitions_and_layout(tmp_path, media):
    clips = [Clip(src=media["a"], transition=Transition("fade", 0.5)),
             Clip(src=media["b"]),  # silent clip gets generated silence
             Clip(src=media["img"], duration=2, ken_burns=True, transition=Transition("slideleft", 0.8)),
             Clip(src=media["a"], start=0, end=1)]
    # clip 2 has no transition -> concat; clip 3 -> xfade
    proj = Project(clips=clips, output=Output(preset="hd720", quality="draft"))
    lay = timeline_layout(proj, ff.probe)
    assert lay[1][0] == pytest.approx(3.5)
    assert lay[3][0] == pytest.approx(3.5 + 3 + 2 - 0.8)
    out = tmp_path / "t.mp4"
    plan = render_project(proj, str(out))
    assert plan.duration == pytest.approx(4 + 3 + 2 + 1 - 0.5 - 0.8)
    assert [c.offset for c in plan.clips] == pytest.approx([o for o, _ in lay])
    assert abs(_dur(out) - plan.duration) < 0.15


def test_everything(tmp_path, media):
    lut = tmp_path / "id.cube"
    lut.write_text("LUT_3D_SIZE 2\n" + "".join(f"{r} {g} {b}\n" for b in (0, 1) for g in (0, 1)
                                                for r in (0, 1)))
    proj = Project(
        clips=[Clip(src=media["a"], look="vivid", effects=["vignette", "glow", "grain"], lut=str(lut),
                    brightness=0.05, rotate=90, zoom=1.2, fade_in=0.3, reverse=True,
                    transition=Transition("circleopen", 0.4)),
               Clip(src=media["b"], speed=0.5, fit="cover", look="bw", fade_out=0.5)],
        texts=[TextItem(text="Salom: 'dunyo' 100% \\ test\nikkinchi qator", style="box",
                        animation="slide_up", start=0.5, end=3),
               TextItem(text="Yuqori", y="top", style="neon", size=40)],
        overlays=[Overlay(src=media["img"], width=0.2, opacity=0.6, x="right", y="top"),
                  Overlay(src=media["a"], start=1, end=2.5, width=200, x=0.3, y=0.7, volume=0.4,
                          chroma_key="0x00FF00")],
        audio=[AudioTrack(src=media["music"], volume=0.3, loop=True, duck=True, fade_in=1, fade_out=1),
               AudioTrack(src=media["music"], start=2, source_start=1, end=3, speed=1.25)],
        output=Output(preset="square", quality="draft", loudnorm=True, master_volume=0.9),
    )
    out = tmp_path / "all.mp4"
    plan = render_project(proj, str(out))
    info = ff.probe(out)
    assert (info.width, info.height) == (1080, 1080)
    assert abs(info.duration - plan.duration) < 0.15
    assert plan.duration == pytest.approx(4 + 6 - 0.4)


@pytest.mark.parametrize("fmt,ext", [("gif", ".gif"), ("mp3", ".mp3"), ("webm", ".webm")])
def test_formats(tmp_path, media, fmt, ext):
    out = tmp_path / f"o{ext}"
    proj = Project(clips=[Clip(src=media["a"], end=1.5)],
                   output=Output(quality="draft", format=fmt))
    render_project(proj, str(out))
    info = ff.probe(out)
    assert info.duration > 1.0
    if fmt == "mp3":
        assert info.has_audio and not info.has_video


def test_srt_captions_burned(tmp_path, media):
    srt = tmp_path / "s.srt"
    srt.write_text("1\n00:00:00,500 --> 00:00:02,000\nSalom do'stlar\n\n"
                   "2\n00:00:02,100 --> 00:00:03,500\n<i>Ikkinchi</i> qator\n", encoding="utf-8")
    cues = parse_srt(str(srt))
    assert [c.text for c in cues] == ["Salom do'stlar", "Ikkinchi qator"]
    out = tmp_path / "c.mp4"
    proj = Project(clips=[Clip(src=media["a"])], captions=Captions(srt=str(srt), uppercase=True),
                   output=Output(quality="draft"))
    render_project(proj, str(out))
    assert ff.probe(out).duration > 3.5


def test_group_words_and_ass(tmp_path):
    words = [Word(i * 0.4, i * 0.4 + 0.35, f"w{i}") for i in range(6)] + [Word(5, 5.3, "oxir.")]
    cues = group_words(words, max_words=4)
    assert [len(c.words) for c in cues] == [4, 2, 1]
    ass = build_ass(cues, 1080, 1920, Captions(highlight="#FF0000"))
    assert "PlayResY: 1920" in ass
    assert "{\\c&H000000FF}w0{\\r}" in ass  # spoken word highlighted
    f = tmp_path / "x.srt"
    write_srt(cues, str(f))
    assert len(parse_srt(str(f))) == 3


def test_cli(tmp_path, media):
    out = tmp_path / "cli.mp4"
    cmd = [sys.executable, "-m", "montaj", "merge", media["a"], media["img"], "--transition",
           "dissolve", "--preset", "portrait", "--quality", "draft", "-o", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    info = ff.probe(out)
    assert (info.width, info.height) == (1080, 1350)
    r = subprocess.run([sys.executable, "-m", "montaj", "probe", str(out)], capture_output=True, text=True)
    assert json.loads(r.stdout)["width"] == 1080
    r = subprocess.run([sys.executable, "-m", "montaj", "trim", "nope.mp4", "-o", str(out)],
                       capture_output=True, text=True)
    assert r.returncode == 1 and "Xato" in r.stderr


def test_cancel(tmp_path, media):
    proj = Project(clips=[Clip(src=media["a"])], output=Output(quality="draft"))
    with pytest.raises(ff.FFmpegError):
        Renderer(proj).render(str(tmp_path / "x.mp4"), cancel=lambda: True)


def test_auto_captions_pipeline(tmp_path, media, monkeypatch):
    """Whisper is mocked; checks timeline mapping (speed + transitions) and burn-in."""
    from montaj import captions as capmod
    calls = []

    def fake_transcribe(wav, model, language, progress=None):
        calls.append((ff.probe(wav).duration, model, language))
        return [Word(0.2, 0.6, "salom"), Word(0.7, 1.0, "dunyo"), Word(1.2, 1.8, "bugun")]

    monkeypatch.setattr(capmod, "transcribe", fake_transcribe)
    proj = Project(clips=[Clip(src=media["a"], start=1, end=3, transition=Transition("fade", 0.5)),
                          Clip(src=media["b"]),  # silent: skipped
                          Clip(src=media["a"], speed=2)],
                   captions=Captions(auto=True, language="uz", max_words=2),
                   output=Output(quality="draft"))
    r = Renderer(proj, workdir=str(tmp_path))
    plan = r.render(str(tmp_path / "cap.mp4"))
    assert len(calls) == 2 and calls[0][2] == "uz" and abs(calls[0][0] - 2.0) < 0.1
    ass = (tmp_path / "captions.ass").read_text(encoding="utf-8")
    third = plan.clips[2].offset
    assert third == pytest.approx(2 + 3 - 0.5)
    # third clip runs at 2x: word at 0.2 s in the source lands at offset + 0.1
    assert capmod._ass_ts(third + 0.1) in ass
    assert ff.probe(tmp_path / "cap.mp4").duration == pytest.approx(plan.duration, abs=0.15)


def test_filter_script_args_by_version(monkeypatch):
    monkeypatch.setattr(ff, "major_version", lambda: 6)
    assert ff.filter_script_args("g.txt") == ["-filter_complex_script", "g.txt"]
    for v in (7, 9, None):  # None = git build
        monkeypatch.setattr(ff, "major_version", lambda v=v: v)
        assert ff.filter_script_args("g.txt") == ["-/filter_complex", "g.txt"]


def test_whisper_falls_back_to_cpu(monkeypatch):
    import types
    from montaj import captions as capmod
    devices = []

    class FakeModel:
        def __init__(self, model, device, compute_type):
            devices.append(device)
            self.device = device

        def transcribe(self, *a, **k):
            def gen():
                if self.device == "auto":
                    raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
                w = types.SimpleNamespace(word=" salom", start=0.1, end=0.5)
                yield types.SimpleNamespace(words=[w], end=0.5)
            return gen(), types.SimpleNamespace(duration=1.0)

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel))
    words = capmod.transcribe("x.wav")
    assert devices == ["auto", "cpu"] and [w.text for w in words] == ["salom"]


def test_normalize_uz():
    from montaj.captions import normalize_uz
    assert normalize_uz("qaytni alışlaringiz") == "qaytni alishlaringiz"
    assert normalize_uz("bügün çiroyli ğalaba ı") == "bugun chiroyli g'alaba i"
