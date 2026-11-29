r"""Compile a :class:`Project` into one ffmpeg filter graph and render it.

Pipeline (one ffmpeg process, one encode — no quality loss between steps):

    clip_i --trim/speed/reverse/rotate/zoom--> fit to canvas --> look/LUT/effects/fades
          \__ audio: speed(atempo)/volume/fades/pad to exact length
    clips --concat / xfade + acrossfade--> base timeline
    base  --picture-in-picture overlays--> --text (drawtext)--> --captions (ASS)--> video out
    base audio + music/voice tracks (delay, loop, fades, ducking) --amix--> loudnorm --> audio out
"""
from __future__ import annotations

import os
import platform
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import ffmpeg as ff
from .presets import EFFECTS, LOOKS, QUALITY_PRESETS, TEXT_STYLES, canvas_size, _even
from .project import AudioTrack, Clip, Overlay, Project, TextItem

ProgressCb = Callable[[float, str], None]


# --------------------------------------------------------------------------- helpers

def atempo_chain(speed: float) -> list[str]:
    """atempo accepts 0.5..100 per instance; chain for slower speeds."""
    if abs(speed - 1.0) < 1e-6:
        return []
    parts, s = [], speed
    while s < 0.5:
        parts.append("atempo=0.5")
        s /= 0.5
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    parts.append(f"atempo={s:.6f}")
    return parts


def pos_expr(v, axis: str, outer: str, inner: str) -> str:
    """Translate a friendly position into an ffmpeg expression.

    ``v`` may be a keyword (left/center/right/top/bottom), a fraction 0..1 (centre of the
    item placed at that fraction of the canvas) or an absolute pixel value.
    """
    if isinstance(v, str):
        key = v.strip().lower()
        table = {
            "x": {"left": f"{outer}*0.05", "center": f"({outer}-{inner})/2",
                  "right": f"{outer}-{inner}-{outer}*0.05"},
            "y": {"top": f"{outer}*0.08", "center": f"({outer}-{inner})/2",
                  "bottom": f"{outer}-{inner}-{outer}*0.14"},
        }[axis]
        if key in table:
            return table[key]
        try:
            v = float(key)
        except ValueError:
            raise ValueError(f"Noto'g'ri joylashuv: {v!r}")
    v = float(v)
    if 0 <= v <= 1:
        return f"{outer}*{v:.4f}-{inner}/2"
    return f"{v:.1f}"


def default_font() -> Optional[str]:
    cands = {
        "Windows": [r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\segoeuib.ttf",
                    r"C:\Windows\Fonts\arial.ttf"],
        "Darwin": ["/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                   "/Library/Fonts/Arial Bold.ttf", "/System/Library/Fonts/Helvetica.ttc"],
    }.get(platform.system(), [])
    cands += ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]
    bundled = Path(__file__).parent / "assets" / "fonts"
    if bundled.is_dir():
        cands = [str(p) for p in sorted(bundled.glob("*.[ot]tf"))] + cands
    for c in cands:
        if os.path.exists(c):
            return c
    return None


def _f(x: float) -> str:
    return f"{x:.3f}"


@dataclass
class ClipPlan:
    clip: Clip
    info: ff.MediaInfo
    input_index: int
    seg: float          # source seconds used
    dur: float          # seconds on the timeline
    offset: float = 0.0  # timeline start


@dataclass
class Plan:
    """Everything needed to run ffmpeg; exposed for tests and the GUI."""
    args: list[str]
    graph: str
    duration: float
    width: int
    height: int
    clips: list[ClipPlan] = field(default_factory=list)


# --------------------------------------------------------------------------- renderer

def clip_duration(clip: Clip, info: ff.MediaInfo) -> float:
    """Length of a clip on the timeline (after trim and speed)."""
    if info.is_image:
        return max(0.1, clip.duration)
    end = min(clip.end, info.duration) if clip.end is not None else info.duration
    return max(0.0, (end - clip.start) / clip.speed)


def timeline_layout(project: Project, probe_fn) -> list[tuple[float, float]]:
    """(offset, duration) of every clip on the timeline, honouring transition overlaps.

    Mirrors :meth:`Renderer._join` so the GUI can place clips without building a graph.
    """
    out: list[tuple[float, float]] = []
    total = 0.0
    for k, c in enumerate(project.clips):
        d = clip_duration(c, probe_fn(c.src))
        if k == 0:
            out.append((0.0, d))
            total = d
            continue
        prev_d = out[-1][1]
        tr = project.clips[k - 1].transition
        td = min(tr.duration, prev_d - 0.05, d - 0.05) if tr and tr.duration > 0 else 0.0
        if td > 0.04:
            out.append((total - td, d))
            total += d - td
        else:
            out.append((total, d))
            total += d
    return out


class Renderer:
    def __init__(self, project: Project, workdir: Optional[str] = None):
        self.p = project
        self._own_workdir = workdir is None
        self.workdir = workdir or tempfile.mkdtemp(prefix="montaj_")
        self._inputs: list[list[str]] = []
        self._stmts: list[str] = []
        self._probe_cache: dict[str, ff.MediaInfo] = {}
        self._font_cache: dict[str, str] = {}

    # ---- low level -------------------------------------------------------
    def probe(self, path: str) -> ff.MediaInfo:
        if path not in self._probe_cache:
            self._probe_cache[path] = ff.probe(path)
        return self._probe_cache[path]

    def _add_input(self, *opts: str) -> int:
        self._inputs.append(list(opts))
        return len(self._inputs) - 1

    def _copy_local(self, src: str, stem: str) -> str:
        """Copy a file into the workdir so filter args only contain safe relative names."""
        ext = Path(src).suffix.lower()
        name = f"{stem}{ext}"
        shutil.copyfile(src, os.path.join(self.workdir, name))
        return name

    def _font(self, path: Optional[str]) -> str:
        path = path or default_font()
        if not path:
            raise ff.FFmpegError("Shrift topilmadi. Matn uchun 'font' ni ko'rsating.")
        if path not in self._font_cache:
            self._font_cache[path] = self._copy_local(path, f"font{len(self._font_cache)}")
        return self._font_cache[path]

    # ---- planning --------------------------------------------------------
    def canvas(self) -> tuple[int, int]:
        o = self.p.output
        if o.preset in ("", "source", None):
            first = self.probe(self.p.clips[0].src)
            w, h = (first.width, first.height) if first.width else (1920, 1080)
            return _even(w), _even(h)
        return canvas_size(o.preset)

    def plan(self, captions_ass: Optional[str] = None,
             output_path: str = "out.mp4") -> Plan:
        errs = self.p.validate()
        if errs:
            raise ValueError("\n".join(errs))
        o = self.p.output
        W, H = self.canvas()
        fps = float(o.fps or 30)

        clip_plans = [self._plan_clip(i, c, W, H, fps) for i, c in enumerate(self.p.clips)]
        v, a, total = self._join(clip_plans)
        v = self._overlays(v, total, W, H, fps)
        v = self._texts(v, total)
        if captions_ass:
            nv = "vcap"
            self._stmts.append(f"[{v}]ass={captions_ass}:fontsdir=.[{nv}]")
            v = nv
        a = self._mix_audio(a, total)

        # final normalisation of streams
        self._stmts.append(f"[{v}]trim=duration={_f(total)},setpts=PTS-STARTPTS,format=yuv420p[vout]")
        aout_chain = [f"volume={o.master_volume:.3f}"] if o.master_volume != 1 else []
        if o.loudnorm:
            aout_chain.append("loudnorm=I=-14:TP=-1.5:LRA=11")
            aout_chain.append("aresample=48000")
        aout_chain += ["alimiter=limit=0.97:level=false", f"atrim=duration={_f(total)}",
                       "asetpts=PTS-STARTPTS"]
        self._stmts.append(f"[{a}]{','.join(aout_chain)}[aout]")

        args, graph = self._output_args(output_path, total, fps, W, H)
        return Plan(args=args, graph=graph, duration=total, width=W, height=H, clips=clip_plans)

    def _plan_clip(self, i: int, c: Clip, W: int, H: int, fps: float) -> ClipPlan:
        info = self.probe(c.src)
        if not info.has_video:
            raise ValueError(f"Klip {i + 1}: '{Path(c.src).name}' video yoki rasm emas.")
        if info.is_image:
            seg = max(0.1, c.duration)
            dur = seg
            idx = self._add_input("-loop", "1", "-framerate", _f(fps), "-t", _f(seg), "-i", c.src)
        else:
            end = min(c.end, info.duration) if c.end is not None else info.duration
            seg = end - c.start
            if seg <= 0.05:
                raise ValueError(f"Klip {i + 1}: kesilgan qism juda qisqa yoki manbadan tashqarida.")
            dur = seg / c.speed
            idx = self._add_input("-ss", _f(c.start), "-t", _f(seg), "-i", c.src)
        cp = ClipPlan(clip=c, info=info, input_index=idx, seg=seg, dur=dur)
        self._video_chain(i, cp, W, H, fps)
        self._audio_chain(i, cp)
        return cp

    def _video_chain(self, i: int, cp: ClipPlan, W: int, H: int, fps: float) -> None:
        c, L = cp.clip, f"c{i}"
        ch: list[str] = []
        if c.reverse and not cp.info.is_image:
            ch.append("reverse")
        ch.append("setpts=PTS-STARTPTS" if c.speed == 1 or cp.info.is_image
                  else f"setpts=(PTS-STARTPTS)/{c.speed:.6f}")
        rot = c.rotate % 360
        ch += {90: ["transpose=1"], 180: ["hflip", "vflip"], 270: ["transpose=2"]}.get(rot, [])
        if c.zoom > 1:
            ch.append(f"crop=iw/{c.zoom:.4f}:ih/{c.zoom:.4f}")
        ch.append(f"fps={fps:g}")
        ch.append(self._fit_chain(c.fit or self.p.output.fit, W, H, L))
        if c.ken_burns:
            frames = max(1, int(cp.dur * fps))
            ch.append(f"zoompan=z='1+0.18*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                      f":d=1:s={W}x{H}:fps={fps:g}")
        if LOOKS.get(c.look):
            ch.append(LOOKS[c.look])
        if (c.brightness, c.contrast, c.saturation) != (0.0, 1.0, 1.0):
            ch.append(f"eq=brightness={c.brightness:.3f}:contrast={c.contrast:.3f}"
                      f":saturation={c.saturation:.3f}")
        if c.lut:
            ch.append(f"lut3d={self._copy_local(c.lut, f'lut{i}')}")
        for e in c.effects:
            ch.append(EFFECTS[e].replace("[g", f"[{L}g"))
        if c.fade_in > 0:
            ch.append(f"fade=t=in:st=0:d={_f(c.fade_in)}")
        if c.fade_out > 0:
            ch.append(f"fade=t=out:st={_f(max(0, cp.dur - c.fade_out))}:d={_f(c.fade_out)}")
        ch += ["format=yuv420p", "setsar=1", f"trim=duration={_f(cp.dur)}", "setpts=PTS-STARTPTS",
               "settb=AVTB"]  # concat outputs AVTB; xfade needs identical timebases
        self._stmts.append(f"[{cp.input_index}:v]{','.join(ch)}[v{i}]")

    @staticmethod
    def _fit_chain(mode: str, W: int, H: int, L: str) -> str:
        if mode == "stretch":
            return f"scale={W}:{H}"
        if mode == "cover":
            return (f"scale={W}:{H}:force_original_aspect_ratio=increase:force_divisible_by=2,"
                    f"crop={W}:{H}")
        if mode == "contain":
            return (f"scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                    f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black")
        # blur: blurred, zoomed copy of the clip behind the fitted clip (CapCut "Blur" canvas)
        bw, bh = _even(W // 4), _even(H // 4)
        return (f"split[{L}bi][{L}fi];"
                f"[{L}bi]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
                f"boxblur=10:2,scale={W}:{H},setsar=1[{L}bg];"
                f"[{L}fi]scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                f"setsar=1[{L}fg];[{L}bg][{L}fg]overlay=(W-w)/2:(H-h)/2")

    def _audio_chain(self, i: int, cp: ClipPlan) -> None:
        c = cp.clip
        tail = ["aresample=48000", "aformat=sample_fmts=fltp:channel_layouts=stereo",
                f"apad=whole_dur={_f(cp.dur)}", f"atrim=duration={_f(cp.dur)}",
                "asetpts=PTS-STARTPTS"]
        if cp.info.has_audio and not c.mute and c.volume > 0:
            ch: list[str] = []
            if c.reverse:
                ch.append("areverse")
            ch += atempo_chain(c.speed)
            if c.volume != 1:
                ch.append(f"volume={c.volume:.3f}")
            if c.fade_in > 0:
                ch.append(f"afade=t=in:st=0:d={_f(c.fade_in)}")
            if c.fade_out > 0:
                ch.append(f"afade=t=out:st={_f(max(0, cp.dur - c.fade_out))}:d={_f(c.fade_out)}")
            self._stmts.append(f"[{cp.input_index}:a]{','.join(ch + tail) if ch else ','.join(tail)}[a{i}]")
        else:
            self._stmts.append(f"anullsrc=r=48000:cl=stereo,{','.join(tail)}[a{i}]")

    def _join(self, cps: list[ClipPlan]) -> tuple[str, str, float]:
        v, a = "v0", "a0"
        total = cps[0].dur
        cps[0].offset = 0.0
        for k in range(1, len(cps)):
            prev, cur = cps[k - 1], cps[k]
            tr = prev.clip.transition
            td = 0.0
            if tr and tr.duration > 0:
                td = min(tr.duration, prev.dur - 0.05, cur.dur - 0.05)
            nv, na = f"vj{k}", f"aj{k}"
            if td > 0.04:
                off = total - td
                self._stmts.append(f"[{v}][v{k}]xfade=transition={tr.type}:duration={_f(td)}"
                                   f":offset={_f(off)}[{nv}]")
                self._stmts.append(f"[{a}][a{k}]acrossfade=d={_f(td)}:c1=tri:c2=tri[{na}]")
                cur.offset = off
                total = total + cur.dur - td
            else:
                self._stmts.append(f"[{v}][{a}][v{k}][a{k}]concat=n=2:v=1:a=1[{nv}][{na}]")
                cur.offset = total
                total += cur.dur
            v, a = nv, na
        return v, a, total

    def _overlays(self, v: str, total: float, W: int, H: int, fps: float) -> str:
        self._ov_audio: list[tuple[str, float]] = []
        for j, o in enumerate(self.p.overlays):
            info = self.probe(o.src)
            end = min(o.end, total) if o.end is not None else total
            if end <= o.start:
                continue
            span = end - o.start
            if info.is_image:
                idx = self._add_input("-loop", "1", "-framerate", _f(fps), "-t", _f(total), "-i", o.src)
                shift = ""
            else:
                idx = self._add_input("-ss", _f(o.source_start), "-t", _f(span), "-i", o.src)
                shift = f",setpts=PTS-STARTPTS+{_f(o.start)}/TB"
            ow = int(o.width * W) if float(o.width) <= 1 else int(o.width)
            ch = [f"fps={fps:g}", f"scale={_even(max(2, ow))}:-2"]
            if o.chroma_key:
                ch.append(f"colorkey={o.chroma_key}:{o.similarity:.3f}:0.08")
            ch.append("format=rgba")
            if o.opacity < 1:
                ch.append(f"colorchannelmixer=aa={o.opacity:.3f}")
            self._stmts.append(f"[{idx}:v]{','.join(ch)}{shift}[ov{j}]")
            x = pos_expr(o.x, "x", "W", "w")
            y = pos_expr(o.y, "y", "H", "h")
            nv = f"vo{j}"
            self._stmts.append(f"[{v}][ov{j}]overlay=x='{x}':y='{y}':eof_action=pass"
                               f":enable='between(t,{_f(o.start)},{_f(end)})'[{nv}]")
            v = nv
            if not info.is_image and info.has_audio and o.volume > 0:
                al = f"ova{j}"
                ms = int(o.start * 1000)
                self._stmts.append(f"[{idx}:a]volume={o.volume:.3f},aresample=48000,"
                                   f"aformat=sample_fmts=fltp:channel_layouts=stereo,"
                                   f"adelay={ms}:all=1[{al}]")
                self._ov_audio.append((al, o.start))
        return v

    def _texts(self, v: str, total: float) -> str:
        for j, t in enumerate(self.p.texts):
            end = min(t.end, total) if t.end is not None else total
            if end <= t.start or not t.text.strip():
                continue
            st = dict(TEXT_STYLES.get(t.style, TEXT_STYLES["classic"]))
            for k in ("color", "box", "box_color", "border", "border_color", "shadow"):
                if getattr(t, k) is not None:
                    st[k] = getattr(t, k)
            tf = f"text{j}.txt"
            with open(os.path.join(self.workdir, tf), "w", encoding="utf-8") as fh:
                fh.write(t.text)
            font = self._font(t.font)
            s, e, fd = t.start, end, max(0.0, min(t.fade, (end - t.start) / 2))
            x = pos_expr(t.x, "x", "w", "text_w")
            y = pos_expr(t.y, "y", "h", "text_h")
            if t.animation == "slide_up" and fd > 0:
                y = f"({y})+40*(1-min(1,(t-{_f(s)})/{_f(fd)}))"
            opts = [f"fontfile={font}", f"textfile={tf}", "expansion=none",
                    f"fontsize={int(t.size)}", f"fontcolor={st.get('color', 'white')}",
                    f"x='{x}'", f"y='{y}'", "line_spacing=8",
                    f"enable='between(t,{_f(s)},{_f(e)})'"]
            if st.get("border"):
                opts += [f"borderw={int(st['border'])}", f"bordercolor={st.get('border_color', 'black')}"]
            if st.get("shadow"):
                opts += [f"shadowx={int(st['shadow'])}", f"shadowy={int(st['shadow'])}",
                         "shadowcolor=black@0.6"]
            if st.get("box"):
                opts += ["box=1", f"boxcolor={st.get('box_color', 'black@0.5')}",
                         f"boxborderw={max(8, int(t.size) // 3)}"]
            if t.animation in ("fade", "slide_up") and fd > 0:
                opts.append(f"alpha='if(lt(t,{_f(s + fd)}),(t-{_f(s)})/{_f(fd)},"
                            f"if(gt(t,{_f(e - fd)}),({_f(e)}-t)/{_f(fd)},1))'")
            nv = f"vt{j}"
            self._stmts.append(f"[{v}]drawtext={':'.join(opts)}[{nv}]")
            v = nv
        return v

    def _mix_audio(self, base: str, total: float) -> str:
        tracks: list[str] = []
        duck_needed = any(a.duck for a in self.p.audio)
        base_key = None
        if duck_needed:
            n_duck = sum(1 for a in self.p.audio if a.duck)
            outs = "".join(f"[bk{k}]" for k in range(n_duck))
            self._stmts.append(f"[{base}]asplit={n_duck + 1}[bmain]{outs}")
            base, base_key = "bmain", iter(f"bk{k}" for k in range(n_duck))
        for j, tr in enumerate(self.p.audio):
            label = self._audio_track(j, tr, total)
            if label is None:
                continue
            if tr.duck and base_key is not None:
                nl = f"tdk{j}"
                self._stmts.append(f"[{label}][{next(base_key)}]sidechaincompress=threshold=0.02"
                                   f":ratio=12:attack=20:release=400:makeup=1[{nl}]")
                label = nl
            tracks.append(label)
        # unused duck keys (tracks skipped) must still be consumed
        if base_key is not None:
            for k in base_key:
                self._stmts.append(f"[{k}]anullsink")
        tracks += [lbl for lbl, _ in getattr(self, "_ov_audio", [])]
        if not tracks:
            return base
        ins = "".join(f"[{x}]" for x in [base, *tracks])
        self._stmts.append(f"{ins}amix=inputs={len(tracks) + 1}:duration=first"
                           f":dropout_transition=0:normalize=0[amix]")
        return "amix"

    def _audio_track(self, j: int, tr: AudioTrack, total: float) -> Optional[str]:
        if tr.start >= total:
            return None
        info = self.probe(tr.src)
        if not info.has_audio:
            raise ValueError(f"'{Path(tr.src).name}' faylida audio yo'q.")
        opts: list[str] = []
        if tr.loop:
            opts += ["-stream_loop", "-1"]
        if tr.source_start:
            opts += ["-ss", _f(tr.source_start)]
        src_len = (min(tr.end, info.duration) if tr.end else info.duration) - tr.source_start
        if tr.end:
            opts += ["-t", _f(src_len)] if not tr.loop else []
        idx = self._add_input(*opts, "-vn", "-i", tr.src)
        room = total - tr.start
        length = room if tr.loop else min(room, src_len / tr.speed)
        ch = atempo_chain(tr.speed) + ["aresample=48000",
                                       "aformat=sample_fmts=fltp:channel_layouts=stereo",
                                       f"atrim=duration={_f(length)}", "asetpts=PTS-STARTPTS"]
        if tr.fade_in > 0:
            ch.append(f"afade=t=in:st=0:d={_f(tr.fade_in)}")
        if tr.fade_out > 0:
            ch.append(f"afade=t=out:st={_f(max(0, length - tr.fade_out))}:d={_f(tr.fade_out)}")
        if tr.volume != 1:
            ch.append(f"volume={tr.volume:.3f}")
        if tr.start > 0:
            ch.append(f"adelay={int(tr.start * 1000)}:all=1")
        self._stmts.append(f"[{idx}:a]{','.join(ch)}[t{j}]")
        return f"t{j}"

    def _output_args(self, out: str, total: float, fps: float, W: int, H: int) -> tuple[list[str], str]:
        o = self.p.output
        q = QUALITY_PRESETS[o.quality]
        fmt = o.format
        maps: list[str]
        if fmt == "gif":
            gw = min(W, 540)
            self._stmts.append(f"[vout]fps=15,scale={gw}:-2:flags=lanczos,split[ga][gb];"
                               f"[ga]palettegen=stats_mode=diff[gp];"
                               f"[gb][gp]paletteuse=dither=bayer:bayer_scale=4[gif]")
            self._stmts.append("[aout]anullsink")
            maps = ["-map", "[gif]", "-loop", "0"]
        elif fmt == "mp3":
            self._stmts.append("[vout]nullsink")
            maps = ["-map", "[aout]", "-c:a", "libmp3lame", "-b:a", q["audio_bitrate"]]
        else:
            maps = ["-map", "[vout]", "-map", "[aout]", "-r", f"{fps:g}"]
            if fmt == "webm":
                maps += ["-c:v", "libvpx-vp9", "-crf", str(q["crf"] + 10), "-b:v", "0",
                         "-row-mt", "1", "-deadline", "good",
                         "-cpu-used", "5" if o.quality == "draft" else "2",
                         "-c:a", "libopus", "-b:a", q["audio_bitrate"]]
            else:
                if fmt == "mp4_hevc":
                    maps += ["-c:v", "libx265", "-preset", q["preset"], "-crf", str(q["crf"] + 4),
                             "-tag:v", "hvc1"]
                else:
                    maps += ["-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"])]
                maps += ["-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", q["audio_bitrate"],
                         "-movflags", "+faststart"]
        graph = ";\n".join(self._stmts)
        gpath = os.path.join(self.workdir, "graph.txt")
        with open(gpath, "w", encoding="utf-8") as fh:
            fh.write(graph)
        args: list[str] = []
        for inp in self._inputs:
            args += inp
        args += ["-filter_complex_script", "graph.txt", *maps, "-t", _f(total),
                 os.path.abspath(out)]
        return args, graph

    # ---- running ---------------------------------------------------------
    def render(self, output_path: str, progress: Optional[ProgressCb] = None,
               cancel: Optional[Callable[[], bool]] = None) -> Plan:
        def report(frac: float, msg: str):
            if progress:
                progress(frac, msg)

        try:
            ass = None
            cap = self.p.captions
            if cap and (cap.auto or cap.srt):
                # plan once without captions to learn each clip's timeline position
                pre = Renderer(self.p, workdir=self.workdir)
                pre_plan = pre.plan(output_path=output_path)
                from . import captions as capmod
                report(0.0, "Subtitrlar tayyorlanmoqda...")
                ass = capmod.build_for_project(
                    self.p, pre_plan, self.workdir,
                    progress=lambda f: report(0.25 * f, "Nutq aniqlanmoqda (Whisper)..."),
                )
                self._inputs, self._stmts = [], []
            plan = self.plan(captions_ass=ass, output_path=output_path)
            base = 0.25 if ass and cap and cap.auto else 0.0
            ff.run(plan.args, total=plan.duration, cwd=self.workdir, cancel=cancel,
                   progress=lambda f: report(base + (1 - base) * f, "Eksport qilinmoqda..."))
            report(1.0, "Tayyor")
            return plan
        finally:
            if self._own_workdir:
                shutil.rmtree(self.workdir, ignore_errors=True)


def render_project(project: Project, output_path: str, progress: Optional[ProgressCb] = None,
                   cancel: Optional[Callable[[], bool]] = None) -> Plan:
    return Renderer(project).render(output_path, progress=progress, cancel=cancel)
