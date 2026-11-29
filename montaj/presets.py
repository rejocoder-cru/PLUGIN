"""Canvas, export, colour-look, effect and transition presets (VN/CapCut style)."""
from __future__ import annotations

# name -> (width, height, label)
ASPECT_PRESETS: dict[str, tuple[int, int, str]] = {
    "tiktok": (1080, 1920, "TikTok / Reels / Shorts 9:16"),
    "reels": (1080, 1920, "Instagram Reels 9:16"),
    "shorts": (1080, 1920, "YouTube Shorts 9:16"),
    "youtube": (1920, 1080, "YouTube 16:9 (1080p)"),
    "youtube_4k": (3840, 2160, "YouTube 16:9 (4K)"),
    "hd720": (1280, 720, "16:9 (720p)"),
    "square": (1080, 1080, "Instagram 1:1"),
    "portrait": (1080, 1350, "Instagram post 4:5"),
    "cinema": (1920, 816, "Kino 2.35:1"),
    "story_720": (720, 1280, "9:16 (720p, yengil)"),
}

# Fit modes when source aspect differs from the canvas
FIT_MODES = {
    "blur": "Xira fon (CapCut uslubi)",
    "contain": "To'liq ko'rinadi, qora chiziqlar",
    "cover": "Ekranni to'ldiradi (kesiladi)",
    "stretch": "Cho'zish",
}

# quality -> encoder settings
QUALITY_PRESETS: dict[str, dict] = {
    "draft": {"preset": "ultrafast", "crf": 30, "audio_bitrate": "128k", "label": "Qoralama (tez)"},
    "standard": {"preset": "medium", "crf": 21, "audio_bitrate": "192k", "label": "Standart"},
    "high": {"preset": "slow", "crf": 17, "audio_bitrate": "256k", "label": "Yuqori sifat"},
}

FORMATS = {
    "mp4": "MP4 (H.264 + AAC)",
    "mp4_hevc": "MP4 (H.265, kichik hajm)",
    "mov": "MOV (H.264)",
    "webm": "WebM (VP9 + Opus)",
    "gif": "GIF animatsiya",
    "mp3": "Faqat audio (MP3)",
}

# Colour looks ("filtrlar" in VN/CapCut). Values are ffmpeg filter chains.
LOOKS: dict[str, str] = {
    "none": "",
    "vivid": "eq=saturation=1.35:contrast=1.08",
    "warm": "colorbalance=rs=0.08:gs=0.02:bs=-0.08:rm=0.05:bm=-0.05,eq=saturation=1.1",
    "cool": "colorbalance=rs=-0.06:bs=0.08:rm=-0.04:bm=0.06",
    "bw": "hue=s=0,eq=contrast=1.12",
    "vintage": "curves=preset=vintage,eq=saturation=0.9",
    "cinematic": "eq=contrast=1.15:saturation=0.85,colorbalance=rs=-0.05:bs=0.06:rh=0.06:bh=-0.04",
    "matte": "curves=all='0/0.08 0.5/0.5 1/0.92',eq=saturation=0.9",
    "sepia": "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131",
    "teal_orange": "colorbalance=rs=-0.08:bs=0.1:rh=0.12:bh=-0.1,eq=saturation=1.15",
    "bright": "eq=brightness=0.06:contrast=1.05:saturation=1.1",
    "moody": "eq=brightness=-0.04:contrast=1.2:saturation=0.75,vignette=PI/5",
    "negative": "negate",
}

LOOK_LABELS = {
    "none": "Yo'q", "vivid": "Yorqin", "warm": "Iliq", "cool": "Sovuq", "bw": "Oq-qora",
    "vintage": "Vintaj", "cinematic": "Kino", "matte": "Mat", "sepia": "Sepiya",
    "teal_orange": "Teal & Orange", "bright": "Yorug'", "moody": "Qorong'i kayfiyat",
    "negative": "Negativ",
}

# Effects that can be stacked on a clip
EFFECTS: dict[str, str] = {
    "vignette": "vignette=PI/4",
    "grain": "noise=alls=14:allf=t",
    "sharpen": "unsharp=5:5:0.9:5:5:0.0",
    "blur": "gblur=sigma=8",
    "denoise": "hqdn3d=3:3:6:6",
    "stabilize": "deshake",
    "mirror": "hflip",
    "flip": "vflip",
    "glow": "split[g0][g1];[g1]gblur=sigma=12[g2];[g0][g2]blend=all_mode=screen:all_opacity=0.35",
}

EFFECT_LABELS = {
    "vignette": "Vinyetka", "grain": "Plyonka donasi", "sharpen": "Tiniqlash", "blur": "Xiralash",
    "denoise": "Shovqinni kamaytirish", "stabilize": "Stabilizatsiya", "mirror": "Ko'zgu (gorizontal)",
    "flip": "Teskari (vertikal)", "glow": "Nur (glow)",
}

# xfade transition names supported by ffmpeg
TRANSITIONS = [
    "fade", "dissolve", "fadeblack", "fadewhite", "wipeleft", "wiperight", "wipeup", "wipedown",
    "slideleft", "slideright", "slideup", "slidedown", "circleopen", "circleclose", "radial",
    "smoothleft", "smoothright", "smoothup", "smoothdown", "pixelize", "zoomin", "distance",
    "hblur", "squeezeh", "squeezev", "diagtl", "diagbr", "hlslice", "hrslice",
]

# Text styles (CapCut "templates")
TEXT_STYLES: dict[str, dict] = {
    "classic": {"color": "white", "border": 3, "border_color": "black", "box": False},
    "box": {"color": "white", "box": True, "box_color": "black@0.55", "border": 0},
    "yellow": {"color": "#FFE600", "border": 4, "border_color": "black", "box": False},
    "neon": {"color": "#39FF14", "border": 2, "border_color": "#003300", "shadow": 4, "box": False},
    "minimal": {"color": "white", "border": 0, "shadow": 2, "box": False},
}


def canvas_size(preset: str, fallback: tuple[int, int] = (1920, 1080)) -> tuple[int, int]:
    if preset in ASPECT_PRESETS:
        w, h, _ = ASPECT_PRESETS[preset]
        return w, h
    if "x" in preset:
        try:
            w, h = preset.lower().split("x")
            return _even(int(w)), _even(int(h))
        except ValueError:
            pass
    return fallback


def _even(v: int) -> int:
    return max(2, v - (v % 2))
