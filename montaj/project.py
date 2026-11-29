"""Project / timeline model. A project is plain JSON so it can be saved, shared and diffed."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Optional


def _from_dict(cls, data: dict[str, Any]):
    names = {f.name for f in fields(cls)}
    unknown = set(data) - names
    if unknown:
        raise ValueError(f"{cls.__name__}: noma'lum maydon(lar): {', '.join(sorted(unknown))}")
    return cls(**data)


@dataclass
class Transition:
    type: str = "fade"
    duration: float = 0.5


@dataclass
class Clip:
    src: str
    start: float = 0.0            # trim in (seconds, source time)
    end: Optional[float] = None   # trim out; None = until end of source
    duration: float = 3.0         # used for still images only
    speed: float = 1.0            # 0.1 .. 8
    volume: float = 1.0
    mute: bool = False
    reverse: bool = False
    look: str = "none"
    brightness: float = 0.0       # -1..1
    contrast: float = 1.0         # 0..3
    saturation: float = 1.0       # 0..3
    lut: Optional[str] = None     # .cube file
    effects: list[str] = field(default_factory=list)
    rotate: int = 0               # 0/90/180/270
    fit: Optional[str] = None     # override project fit
    zoom: float = 1.0             # static zoom (crop-in) >= 1
    ken_burns: bool = False       # slow zoom (photos)
    fade_in: float = 0.0
    fade_out: float = 0.0
    transition: Optional[Transition] = None  # transition into the NEXT clip

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Clip":
        d = dict(d)
        if isinstance(d.get("transition"), dict):
            d["transition"] = _from_dict(Transition, d["transition"])
        elif isinstance(d.get("transition"), str):
            d["transition"] = Transition(type=d["transition"])
        return _from_dict(cls, d)


@dataclass
class TextItem:
    text: str
    start: float = 0.0
    end: Optional[float] = None
    x: Any = "center"             # left/center/right, pixels, or 0..1 fraction
    y: Any = "bottom"             # top/center/bottom, pixels, or 0..1 fraction
    size: int = 64
    style: str = "classic"
    color: Optional[str] = None
    font: Optional[str] = None    # path to .ttf/.otf
    box: Optional[bool] = None
    box_color: Optional[str] = None
    border: Optional[int] = None
    border_color: Optional[str] = None
    shadow: Optional[int] = None
    fade: float = 0.25
    animation: str = "fade"       # none / fade / slide_up / typewriter

    @classmethod
    def from_dict(cls, d):
        return _from_dict(cls, d)


@dataclass
class Overlay:
    """Picture-in-picture: image/sticker/logo or a second video."""
    src: str
    start: float = 0.0
    end: Optional[float] = None
    x: Any = "right"
    y: Any = "top"
    width: Any = 0.25             # pixels or fraction of canvas width
    opacity: float = 1.0
    source_start: float = 0.0     # for video overlays
    volume: float = 0.0           # overlay video audio volume (0 = silent)
    chroma_key: Optional[str] = None  # e.g. "0x00FF00" for green screen
    similarity: float = 0.15

    @classmethod
    def from_dict(cls, d):
        return _from_dict(cls, d)


@dataclass
class AudioTrack:
    """Music, voice-over or sound effect."""
    src: str
    start: float = 0.0            # position on the timeline
    source_start: float = 0.0     # trim in
    end: Optional[float] = None   # trim out (source time)
    volume: float = 1.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    loop: bool = False
    duck: bool = False            # lower this track when clips' own audio is loud
    speed: float = 1.0

    @classmethod
    def from_dict(cls, d):
        return _from_dict(cls, d)


@dataclass
class Captions:
    srt: Optional[str] = None     # existing .srt file
    auto: bool = False            # transcribe with Whisper
    language: Optional[str] = None
    model: str = "small"
    size: int = 0                 # 0 = automatic from canvas
    color: str = "white"
    highlight: str = "#FFE600"
    position: str = "bottom"      # bottom / center / top
    uppercase: bool = False
    max_words: int = 4            # words per caption line (CapCut-style short captions)
    font: Optional[str] = None

    @classmethod
    def from_dict(cls, d):
        return _from_dict(cls, d)


@dataclass
class Output:
    preset: str = "source"        # aspect preset name, "WIDTHxHEIGHT" or "source"
    fps: float = 30
    fit: str = "blur"
    background: str = "black"
    quality: str = "standard"
    format: str = "mp4"
    loudnorm: bool = False        # normalise loudness for social media (-14 LUFS)
    master_volume: float = 1.0

    @classmethod
    def from_dict(cls, d):
        return _from_dict(cls, d)


@dataclass
class Project:
    clips: list[Clip] = field(default_factory=list)
    texts: list[TextItem] = field(default_factory=list)
    overlays: list[Overlay] = field(default_factory=list)
    audio: list[AudioTrack] = field(default_factory=list)
    captions: Optional[Captions] = None
    output: Output = field(default_factory=Output)
    version: int = 1

    # ---- (de)serialisation -------------------------------------------------
    @classmethod
    def from_dict(cls, d: dict[str, Any], base_dir: Optional[Path] = None) -> "Project":
        p = cls(
            clips=[Clip.from_dict(c) for c in d.get("clips", [])],
            texts=[TextItem.from_dict(t) for t in d.get("texts", [])],
            overlays=[Overlay.from_dict(o) for o in d.get("overlays", [])],
            audio=[AudioTrack.from_dict(a) for a in d.get("audio", [])],
            captions=Captions.from_dict(d["captions"]) if d.get("captions") else None,
            output=Output.from_dict(d.get("output", {})),
            version=d.get("version", 1),
        )
        if base_dir is not None:
            p.resolve_paths(base_dir)
        return p

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def load(cls, path: str | Path) -> "Project":
        path = Path(path)
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f), base_dir=path.parent)

    def save(self, path: str | Path) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    def resolve_paths(self, base: Path) -> None:
        def r(p: Optional[str]) -> Optional[str]:
            if not p:
                return p
            pp = Path(p).expanduser()
            return str(pp if pp.is_absolute() else (base / pp).resolve())

        for c in self.clips:
            c.src = r(c.src)
            c.lut = r(c.lut)
        for o in self.overlays:
            o.src = r(o.src)
        for a in self.audio:
            a.src = r(a.src)
        for t in self.texts:
            t.font = r(t.font)
        if self.captions:
            self.captions.srt = r(self.captions.srt)
            self.captions.font = r(self.captions.font)

    def validate(self) -> list[str]:
        """Return a list of human-readable problems (empty if OK)."""
        from .presets import EFFECTS, FIT_MODES, FORMATS, LOOKS, QUALITY_PRESETS, TRANSITIONS

        errs: list[str] = []
        if not self.clips:
            errs.append("Kamida bitta klip kerak.")
        for i, c in enumerate(self.clips, 1):
            if not (0.1 <= c.speed <= 8):
                errs.append(f"Klip {i}: tezlik 0.1..8 oralig'ida bo'lishi kerak.")
            if c.end is not None and c.end <= c.start:
                errs.append(f"Klip {i}: tugash vaqti boshlanishdan katta bo'lishi kerak.")
            if c.look not in LOOKS:
                errs.append(f"Klip {i}: noma'lum filtr '{c.look}'.")
            for e in c.effects:
                if e not in EFFECTS:
                    errs.append(f"Klip {i}: noma'lum effekt '{e}'.")
            if c.rotate % 90:
                errs.append(f"Klip {i}: burish 0/90/180/270 bo'lishi kerak.")
            if c.fit and c.fit not in FIT_MODES:
                errs.append(f"Klip {i}: noma'lum joylash rejimi '{c.fit}'.")
            if c.transition and c.transition.type not in TRANSITIONS:
                errs.append(f"Klip {i}: noma'lum o'tish '{c.transition.type}'.")
            if c.zoom < 1:
                errs.append(f"Klip {i}: zoom 1 dan kichik bo'lmasligi kerak.")
        if self.output.fit not in FIT_MODES:
            errs.append(f"Noma'lum joylash rejimi '{self.output.fit}'.")
        if self.output.quality not in QUALITY_PRESETS:
            errs.append(f"Noma'lum sifat '{self.output.quality}'.")
        if self.output.format not in FORMATS:
            errs.append(f"Noma'lum format '{self.output.format}'.")
        for a in self.audio:
            if not (0.5 <= a.speed <= 2.0 or a.speed == 1):
                errs.append("Audio tezligi 0.5..2 oralig'ida bo'lishi kerak.")
        return errs
