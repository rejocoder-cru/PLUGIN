"""Property panel for the selected clip / text / audio / overlay, or project settings."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QVBoxLayout,
                               QWidget)

from ..presets import (ASPECT_PRESETS, EFFECT_LABELS, FIT_MODES, LOOK_LABELS, TEXT_STYLES,
                       TRANSITIONS)
from ..project import Captions, Transition
from .state import EditorState

POS_X = {"left": "Chap", "center": "Markaz", "right": "O'ng"}
POS_Y = {"top": "Yuqori", "center": "Markaz", "bottom": "Past"}
ANIMS = {"none": "Yo'q", "fade": "Paydo bo'lish", "slide_up": "Pastdan chiqish"}


class Inspector(QScrollArea):
    def __init__(self, state: EditorState, parent=None):
        super().__init__(parent)
        self.s = state
        self.setWidgetResizable(True)
        self.setMinimumWidth(320)
        self._internal = False
        state.selection_changed.connect(self.rebuild)
        state.changed.connect(self._on_changed)
        self.rebuild()

    def _on_changed(self):
        if not self._internal:
            self.rebuild()

    def _commit(self):
        self._internal = True
        try:
            self.s.commit()
        finally:
            self._internal = False

    # ---- widget factories -------------------------------------------------
    def _float(self, obj, attr, lo, hi, step=0.1, dec=2, suffix=""):
        w = QDoubleSpinBox()
        w.setRange(lo, hi)
        w.setSingleStep(step)
        w.setDecimals(dec)
        w.setSuffix(suffix)
        w.setValue(float(getattr(obj, attr) or 0))
        w.valueChanged.connect(lambda v: (setattr(obj, attr, float(v)), self._commit()))
        return w

    def _int(self, obj, attr, lo, hi, step=1):
        w = QSpinBox()
        w.setRange(lo, hi)
        w.setSingleStep(step)
        w.setValue(int(getattr(obj, attr) or 0))
        w.valueChanged.connect(lambda v: (setattr(obj, attr, int(v)), self._commit()))
        return w

    def _bool(self, obj, attr, label=""):
        w = QCheckBox(label)
        w.setChecked(bool(getattr(obj, attr)))
        w.toggled.connect(lambda v: (setattr(obj, attr, bool(v)), self._commit()))
        return w

    def _choice(self, obj, attr, options: dict, editable=False):
        w = QComboBox()
        w.setEditable(editable)
        keys = list(options)
        for k in keys:
            w.addItem(str(options[k]))
        cur = getattr(obj, attr)
        if cur in keys:
            w.setCurrentIndex(keys.index(cur))
        elif editable:
            w.setEditText(str(cur))

        def on_change(_=None):
            i, txt = w.currentIndex(), w.currentText()
            if 0 <= i < len(keys) and str(options[keys[i]]) == txt:
                val = keys[i]
            elif editable:
                try:
                    val = float(txt)
                except ValueError:
                    return
            else:
                return
            if getattr(obj, attr) != val:
                setattr(obj, attr, val)
                self._commit()

        w.currentIndexChanged.connect(on_change)
        if editable:
            w.lineEdit().editingFinished.connect(on_change)
        return w

    def _opt_end(self, obj, attr, hi, label="Oxirigacha"):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        sp = QDoubleSpinBox()
        sp.setRange(0, max(hi, 0.1))
        sp.setDecimals(2)
        sp.setSingleStep(0.1)
        sp.setSuffix(" s")
        cb = QCheckBox(label)
        val = getattr(obj, attr)
        cb.setChecked(val is None)
        sp.setEnabled(val is not None)
        sp.setValue(val if val is not None else hi)

        def upd():
            sp.setEnabled(not cb.isChecked())
            setattr(obj, attr, None if cb.isChecked() else float(sp.value()))
            self._commit()

        cb.toggled.connect(upd)
        sp.valueChanged.connect(upd)
        h.addWidget(sp)
        h.addWidget(cb)
        return box

    def _color(self, obj, attr, default="white"):
        b = QPushButton(getattr(obj, attr) or default)

        def pick():
            c = QColorDialog.getColor(QColor(getattr(obj, attr) or default), self)
            if c.isValid():
                setattr(obj, attr, c.name())
                b.setText(c.name())
                self._commit()

        b.clicked.connect(pick)
        return b

    def _file(self, obj, attr, filt):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        lab = QLabel(Path(getattr(obj, attr)).name if getattr(obj, attr) else "—")
        b = QPushButton("Tanlash")
        x = QPushButton("×")
        x.setFixedWidth(26)

        def pick():
            f, _ = QFileDialog.getOpenFileName(self, "Fayl", "", filt)
            if f:
                setattr(obj, attr, f)
                lab.setText(Path(f).name)
                self._commit()

        def clear():
            setattr(obj, attr, None)
            lab.setText("—")
            self._commit()

        b.clicked.connect(pick)
        x.clicked.connect(clear)
        h.addWidget(lab, 1)
        h.addWidget(b)
        h.addWidget(x)
        return box

    # ---- panels -----------------------------------------------------------
    def rebuild(self):
        root = QWidget()
        v = QVBoxLayout(root)
        sel = self.s.selection
        item = self.s.selected()
        if item is None:
            self._project_panel(v)
        else:
            {"clip": self._clip_panel, "text": self._text_panel, "audio": self._audio_panel,
             "overlay": self._overlay_panel}[sel[0]](v, item, sel[1])
        v.addStretch(1)
        self.setWidget(root)

    def _group(self, v, title) -> QFormLayout:
        g = QGroupBox(title)
        f = QFormLayout(g)
        f.setLabelAlignment(Qt.AlignRight)
        v.addWidget(g)
        return f

    def _clip_panel(self, v, c, idx):
        info = self.s.info(c.src)
        v.addWidget(QLabel(f"<b>Klip {idx + 1}</b>: {Path(c.src).name}<br>"
                           f"{info.width}x{info.height}, {info.duration:.2f} s"))
        f = self._group(v, "Kesish va tezlik")
        if info.is_image:
            f.addRow("Davomiylik", self._float(c, "duration", 0.2, 600, 0.5, suffix=" s"))
            f.addRow("", self._bool(c, "ken_burns", "Ken Burns (sekin zoom)"))
        else:
            f.addRow("Boshlanish", self._float(c, "start", 0, info.duration, 0.1, suffix=" s"))
            f.addRow("Tugash", self._opt_end(c, "end", info.duration))
            f.addRow("Tezlik", self._float(c, "speed", 0.1, 8, 0.25, suffix=" ×"))
            f.addRow("", self._bool(c, "reverse", "Teskari (reverse)"))
            f.addRow("Ovoz", self._float(c, "volume", 0, 4, 0.1))
            f.addRow("", self._bool(c, "mute", "Ovozsiz"))
        f.addRow("Paydo bo'lish", self._float(c, "fade_in", 0, 10, 0.1, suffix=" s"))
        f.addRow("Yo'qolish", self._float(c, "fade_out", 0, 10, 0.1, suffix=" s"))

        f = self._group(v, "Kadr")
        f.addRow("Joylash", self._choice(c, "fit", {None: "Loyihadagidek", **FIT_MODES}))
        f.addRow("Burish", self._choice(c, "rotate", {0: "0°", 90: "90°", 180: "180°", 270: "270°"}))
        f.addRow("Zoom", self._float(c, "zoom", 1, 4, 0.05))

        f = self._group(v, "Rang")
        f.addRow("Filtr", self._choice(c, "look", LOOK_LABELS))
        f.addRow("Yorqinlik", self._float(c, "brightness", -1, 1, 0.02))
        f.addRow("Kontrast", self._float(c, "contrast", 0, 3, 0.05))
        f.addRow("To'yinganlik", self._float(c, "saturation", 0, 3, 0.05))
        f.addRow("LUT (.cube)", self._file(c, "lut", "LUT (*.cube)"))

        f = self._group(v, "Effektlar")
        for key, label in EFFECT_LABELS.items():
            cb = QCheckBox(label)
            cb.setChecked(key in c.effects)

            def tog(on, key=key):
                if on and key not in c.effects:
                    c.effects.append(key)
                elif not on and key in c.effects:
                    c.effects.remove(key)
                self._commit()

            cb.toggled.connect(tog)
            f.addRow(cb)

        if idx < len(self.s.project.clips) - 1:
            f = self._group(v, "Keyingi klipga o'tish")
            combo = QComboBox()
            combo.addItem("Yo'q", "none")
            for t in TRANSITIONS:
                combo.addItem(t, t)
            combo.setCurrentIndex(max(0, combo.findData(c.transition.type if c.transition else "none")))
            dur = QDoubleSpinBox()
            dur.setRange(0.1, 3)
            dur.setSingleStep(0.1)
            dur.setSuffix(" s")
            dur.setValue(c.transition.duration if c.transition else 0.5)

            def upd_tr(_=None):
                k = combo.currentData()
                c.transition = None if k == "none" else Transition(k, float(dur.value()))
                self._commit()

            combo.currentIndexChanged.connect(upd_tr)
            dur.valueChanged.connect(upd_tr)
            f.addRow("Turi", combo)
            f.addRow("Davomiylik", dur)

    def _text_panel(self, v, t, idx):
        v.addWidget(QLabel(f"<b>Matn {idx + 1}</b>"))
        f = self._group(v, "Matn")
        ed = QPlainTextEdit(t.text)
        ed.setFixedHeight(80)

        def upd():
            t.text = ed.toPlainText()
            self._commit()

        ed.textChanged.connect(upd)
        f.addRow(ed)
        total = max(self.s.total(), 1)
        f.addRow("Boshlanish", self._float(t, "start", 0, 36000, 0.1, suffix=" s"))
        f.addRow("Tugash", self._opt_end(t, "end", total))
        f = self._group(v, "Ko'rinish")
        f.addRow("Uslub", self._choice(t, "style", {k: k for k in TEXT_STYLES}))
        f.addRow("O'lcham", self._int(t, "size", 8, 400, 2))
        f.addRow("Rang", self._color(t, "color"))
        f.addRow("Gorizontal", self._choice(t, "x", POS_X, editable=True))
        f.addRow("Vertikal", self._choice(t, "y", POS_Y, editable=True))
        f.addRow("Animatsiya", self._choice(t, "animation", ANIMS))
        f.addRow("Shrift", self._file(t, "font", "Shrift (*.ttf *.otf)"))

    def _audio_panel(self, v, a, idx):
        info = self.s.info(a.src)
        v.addWidget(QLabel(f"<b>Audio {idx + 1}</b>: {Path(a.src).name} ({info.duration:.1f} s)"))
        f = self._group(v, "Audio")
        f.addRow("Timeline'da", self._float(a, "start", 0, 36000, 0.1, suffix=" s"))
        f.addRow("Fayldan boshlab", self._float(a, "source_start", 0, info.duration, 0.1, suffix=" s"))
        f.addRow("Fayl oxiri", self._opt_end(a, "end", info.duration))
        f.addRow("Ovoz", self._float(a, "volume", 0, 4, 0.05))
        f.addRow("Tezlik", self._float(a, "speed", 0.5, 2, 0.05))
        f.addRow("Paydo bo'lish", self._float(a, "fade_in", 0, 20, 0.5, suffix=" s"))
        f.addRow("Yo'qolish", self._float(a, "fade_out", 0, 20, 0.5, suffix=" s"))
        f.addRow("", self._bool(a, "loop", "Takrorlash (loop)"))
        f.addRow("", self._bool(a, "duck", "Gapirganda pasaytirish (ducking)"))

    def _overlay_panel(self, v, o, idx):
        info = self.s.info(o.src)
        v.addWidget(QLabel(f"<b>Ustma-ust {idx + 1}</b>: {Path(o.src).name}"))
        f = self._group(v, "Joylashuv")
        total = max(self.s.total(), 1)
        f.addRow("Boshlanish", self._float(o, "start", 0, 36000, 0.1, suffix=" s"))
        f.addRow("Tugash", self._opt_end(o, "end", total))
        f.addRow("Gorizontal", self._choice(o, "x", POS_X, editable=True))
        f.addRow("Vertikal", self._choice(o, "y", POS_Y, editable=True))
        f.addRow("Eni (0-1 yoki px)", self._float(o, "width", 0.02, 4000, 0.05))
        f.addRow("Shaffoflik", self._float(o, "opacity", 0, 1, 0.05))
        f = self._group(v, "Xromakey (yashil fon)")
        ck = QCheckBox("Yashil fonni olib tashlash")
        ck.setChecked(bool(o.chroma_key))

        def tog(on):
            o.chroma_key = "0x00FF00" if on else None
            self._commit()

        ck.toggled.connect(tog)
        f.addRow(ck)
        f.addRow("Sezgirlik", self._float(o, "similarity", 0.01, 1, 0.01))
        if info.has_audio and not info.is_image:
            f.addRow("Ovoz", self._float(o, "volume", 0, 4, 0.1))

    def _project_panel(self, v):
        p = self.s.project
        o = p.output
        v.addWidget(QLabel("<b>Loyiha sozlamalari</b><br><small>Element tanlang — uning "
                           "xususiyatlari shu yerda chiqadi.</small>"))
        f = self._group(v, "Kanvas")
        f.addRow("O'lcham", self._choice(o, "preset", {"source": "Asl video o'lchami",
                                                       **{k: lbl for k, (_w, _h, lbl) in ASPECT_PRESETS.items()}}))
        f.addRow("Joylash", self._choice(o, "fit", FIT_MODES))
        f.addRow("FPS", self._choice(o, "fps", {24: "24", 25: "25", 30: "30", 50: "50", 60: "60"}))
        f = self._group(v, "Ovoz")
        f.addRow("Umumiy ovoz", self._float(o, "master_volume", 0, 4, 0.1))
        f.addRow("", self._bool(o, "loudnorm", "Ovozni tenglash (-14 LUFS)"))

        f = self._group(v, "Avto-subtitr")
        on = QCheckBox("Subtitrlarni qo'shish")
        on.setChecked(p.captions is not None)
        f.addRow(on)
        if p.captions is not None:
            c = p.captions
            f.addRow("", self._bool(c, "auto", "Nutqdan avtomatik (Whisper)"))
            f.addRow("SRT fayl", self._file(c, "srt", "Subtitr (*.srt)"))
            lang = QLineEdit(c.language or "")
            lang.setPlaceholderText("uz, ru, en (bo'sh = avto)")
            lang.editingFinished.connect(lambda: (setattr(c, "language", lang.text().strip() or None),
                                                  self._commit()))
            f.addRow("Til", lang)
            f.addRow("Model", self._choice(c, "model", {"tiny": "tiny (tez)", "base": "base",
                                                        "small": "small", "medium": "medium",
                                                        "large-v3": "large-v3 (aniq)"}))
            f.addRow("Joyi", self._choice(c, "position", POS_Y))
            f.addRow("So'z soni", self._int(c, "max_words", 1, 12))
            f.addRow("Rang", self._color(c, "color"))
            f.addRow("Ajratish rangi", self._color(c, "highlight"))
            f.addRow("", self._bool(c, "uppercase", "KATTA HARFLAR"))

        def toggle(state_on):
            p.captions = Captions(auto=True) if state_on else None
            self._commit()
            self.rebuild()

        on.toggled.connect(toggle)
