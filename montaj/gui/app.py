"""Montaj desktop application (PySide6)."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPalette, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressDialog,
                               QPushButton, QSlider, QSplitter, QToolBar, QVBoxLayout, QWidget,
                               QCheckBox)

from .. import __version__
from .. import ffmpeg as ff
from ..presets import FORMATS, QUALITY_PRESETS, TRANSITIONS
from ..project import Overlay, Project, TextItem
from ..render import Renderer
from .inspector import Inspector
from .state import EditorState
from .timeline import Timeline

try:  # multimedia is optional (e.g. minimal Qt builds)
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
    HAS_MM = True
except Exception:  # pragma: no cover
    HAS_MM = False

MEDIA_FILTER = ("Media (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.3gp *.mp3 *.wav *.m4a *.aac *.flac "
                "*.ogg *.png *.jpg *.jpeg *.webp *.bmp *.gif);;Barcha fayllar (*)")


def fmt_time(t: float) -> str:
    return f"{int(t) // 60:02}:{t % 60:05.2f}"


# --------------------------------------------------------------------------- background render

class RenderWorker(QObject):
    progress = Signal(float, str)
    finished = Signal(str)
    failed = Signal(str)

    def __init__(self, project_dict: dict, output: str):
        super().__init__()
        self.project_dict = project_dict
        self.output = output
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            proj = Project.from_dict(self.project_dict)
            Renderer(proj).render(self.output, progress=lambda f, m: self.progress.emit(f, m),
                                  cancel=lambda: self._cancel)
            self.finished.emit(self.output)
        except Exception as e:  # noqa: BLE001 - surface every error to the user
            self.failed.emit(str(e) if isinstance(e, (ff.FFmpegError, ValueError, RuntimeError))
                             else traceback.format_exc())


# --------------------------------------------------------------------------- dialogs

class ExportDialog(QDialog):
    def __init__(self, project: Project, default_path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Eksport")
        f = QFormLayout(self)
        self.path = QLineEdit(default_path)
        b = QPushButton("…")
        b.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.path)
        row.addWidget(b)
        f.addRow("Fayl", row)
        self.fmt = QComboBox()
        for k, v in FORMATS.items():
            self.fmt.addItem(v, k)
        self.fmt.setCurrentIndex(self.fmt.findData(project.output.format))
        self.fmt.currentIndexChanged.connect(self._fix_ext)
        f.addRow("Format", self.fmt)
        self.quality = QComboBox()
        for k, v in QUALITY_PRESETS.items():
            self.quality.addItem(v["label"], k)
        self.quality.setCurrentIndex(self.quality.findData(project.output.quality))
        f.addRow("Sifat", self.quality)
        self.loud = QCheckBox("Ovozni tenglash (TikTok/YouTube -14 LUFS)")
        self.loud.setChecked(project.output.loudnorm)
        f.addRow("", self.loud)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Eksport")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        self._fix_ext()

    def _ext(self) -> str:
        return {"mp4": ".mp4", "mp4_hevc": ".mp4", "mov": ".mov", "webm": ".webm", "gif": ".gif",
                "mp3": ".mp3"}[self.fmt.currentData()]

    def _fix_ext(self):
        p = Path(self.path.text())
        self.path.setText(str(p.with_suffix(self._ext())))

    def _browse(self):
        f, _ = QFileDialog.getSaveFileName(self, "Saqlash", self.path.text())
        if f:
            self.path.setText(f)
            self._fix_ext()


# --------------------------------------------------------------------------- main window

class MainWindow(QMainWindow):
    def __init__(self, project_path: Optional[str] = None):
        super().__init__()
        self.s = EditorState()
        self.setWindowTitle("Montaj")
        self.resize(1400, 860)
        self.setAcceptDrops(True)
        self._thread: Optional[QThread] = None
        self._worker: Optional[RenderWorker] = None
        self._preview_file: Optional[str] = None
        self._preview_mode = False  # True while playing a rendered project preview
        self._progress: Optional[QProgressDialog] = None
        self._render_is_preview = False
        self._tmpdir = tempfile.mkdtemp(prefix="montaj_gui_")

        self._build_ui()
        self._build_actions()
        self.s.changed.connect(self._on_changed)
        self.s.selection_changed.connect(self._on_selection)
        self._on_changed()
        if project_path:
            self.open_project(project_path)

    # ---- UI ------------------------------------------------------------------
    def _build_ui(self):
        # media bin
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(4, 4, 4, 4)
        lv.addWidget(QLabel("<b>Media</b>"))
        self.media = QListWidget()
        self.media.setViewMode(QListWidget.IconMode)
        self.media.setIconSize(QSize(120, 68))
        self.media.setGridSize(QSize(136, 100))
        self.media.setResizeMode(QListWidget.Adjust)
        self.media.setWordWrap(True)
        self.media.itemDoubleClicked.connect(lambda it: self.s.add_media(it.data(Qt.UserRole)))
        self.media.setContextMenuPolicy(Qt.CustomContextMenu)
        self.media.customContextMenuRequested.connect(self._media_menu)
        lv.addWidget(self.media, 1)
        bimp = QPushButton("+ Import")
        bimp.clicked.connect(self.import_media)
        badd = QPushButton("Timeline'ga qo'shish")
        badd.clicked.connect(self._add_selected_media)
        lv.addWidget(bimp)
        lv.addWidget(badd)
        lv.addWidget(QLabel("<small>Ikki marta bosing yoki fayllarni oynaga tashlang.</small>"))

        # preview
        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(4, 4, 4, 4)
        self.preview_label = QLabel("Ko'rish")
        mv.addWidget(self.preview_label)
        # Audio output can crash on machines without any audio device (e.g. headless CI),
        # so multimedia is skipped there; rendering and export still work.
        use_mm = (HAS_MM and not os.environ.get("MONTAJ_NO_MULTIMEDIA")
                  and QApplication.platformName() != "offscreen")
        if use_mm:
            self.video = QVideoWidget()
            self.video.setMinimumSize(360, 240)
            self.player = QMediaPlayer(self)
            self.audio_out = QAudioOutput(self)
            self.player.setAudioOutput(self.audio_out)
            self.player.setVideoOutput(self.video)
            self.player.positionChanged.connect(self._on_player_pos)
            self.player.durationChanged.connect(lambda d: self.seek_slider.setRange(0, int(d)))
            mv.addWidget(self.video, 1)
        else:
            self.player = None
            ph = QLabel("Qt Multimedia mavjud emas — eksport ishlaydi, preview yo'q.")
            ph.setAlignment(Qt.AlignCenter)
            mv.addWidget(ph, 1)
        ctl = QHBoxLayout()
        self.btn_play = QPushButton("▶")
        self.btn_play.setFixedWidth(44)
        self.btn_play.clicked.connect(self.toggle_play)
        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.sliderMoved.connect(lambda v: self.player and self.player.setPosition(v))
        self.time_label = QLabel("00:00.00")
        self.btn_preview = QPushButton("Loyihani ko'rish (F5)")
        self.btn_preview.clicked.connect(self.preview_project)
        ctl.addWidget(self.btn_play)
        ctl.addWidget(self.seek_slider, 1)
        ctl.addWidget(self.time_label)
        ctl.addWidget(self.btn_preview)
        mv.addLayout(ctl)

        self.inspector = Inspector(self.s)

        top = QSplitter(Qt.Horizontal)
        top.addWidget(left)
        top.addWidget(mid)
        top.addWidget(self.inspector)
        top.setSizes([260, 760, 380])

        self.timeline = Timeline(self.s)
        self.timeline.canvas.seek.connect(self._on_timeline_seek)

        vs = QSplitter(Qt.Vertical)
        vs.addWidget(top)
        vs.addWidget(self.timeline)
        vs.setSizes([600, 240])
        self.setCentralWidget(vs)
        self.status = self.statusBar()

    def _build_actions(self):
        tb = QToolBar("Asosiy")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)
        menu_file = self.menuBar().addMenu("&Fayl")
        menu_edit = self.menuBar().addMenu("&Tahrir")
        menu_add = self.menuBar().addMenu("&Qo'shish")
        menu_help = self.menuBar().addMenu("&Yordam")

        def act(text, slot, key=None, menu=None, toolbar=True):
            a = QAction(text, self)
            if key:
                a.setShortcut(QKeySequence(key))
            a.triggered.connect(slot)
            if menu is not None:
                menu.addAction(a)
            if toolbar:
                tb.addAction(a)
            self.addAction(a)
            return a

        act("Yangi", self.new_project, "Ctrl+N", menu_file, False)
        act("Ochish", lambda: self.open_project(), "Ctrl+O", menu_file)
        act("Saqlash", self.save_project, "Ctrl+S", menu_file)
        act("Boshqacha saqlash", lambda: self.save_project(as_new=True), "Ctrl+Shift+S", menu_file, False)
        menu_file.addSeparator()
        act("Import", self.import_media, "Ctrl+I", menu_file)
        act("Eksport", self.export, "Ctrl+E", menu_file)
        tb.addSeparator()
        act("Bekor (Undo)", self.s.undo, "Ctrl+Z", menu_edit, False)
        act("Qaytarish (Redo)", self.s.redo, "Ctrl+Y", menu_edit, False)
        act("Bo'lish", self.split, "Ctrl+B", menu_edit)
        act("Nusxa", self.s.duplicate_selected, "Ctrl+D", menu_edit)
        act("O'chirish", self.s.delete_selected, "Delete", menu_edit)
        tb.addSeparator()
        act("Matn", self.add_text, "T", menu_add)
        act("Musiqa", self.add_music, "M", menu_add)
        act("Ustma-ust (PiP/logo)", self.add_overlay, "O", menu_add)
        tr_menu = QMenu("Hammasiga o'tish", self)
        for t in ["none", "fade", "dissolve", "slideleft", "circleopen", "zoomin", "wipeleft",
                  "fadeblack", "pixelize"]:
            a = QAction("Yo'q" if t == "none" else t, self)
            a.triggered.connect(lambda _=False, t=t: self.s.add_transition_all(t, 0.5))
            tr_menu.addAction(a)
        more = QMenu("Boshqa o'tishlar", self)
        for t in TRANSITIONS:
            a = QAction(t, self)
            a.triggered.connect(lambda _=False, t=t: self.s.add_transition_all(t, 0.5))
            more.addAction(a)
        tr_menu.addMenu(more)
        menu_add.addMenu(tr_menu)
        tb.addAction(tr_menu.menuAction())
        tb.addSeparator()
        act("Ko'rish", self.preview_project, "F5", None, False)
        act("Play/Pauza", self.toggle_play, "Space", None, False)
        act("Kattalashtirish", lambda: self.timeline.zoom(1.25), "Ctrl+=", menu_edit, False)
        act("Kichraytirish", lambda: self.timeline.zoom(0.8), "Ctrl+-", menu_edit, False)
        act("Dastur haqida", self.about, None, menu_help, False)

    # ---- media bin -------------------------------------------------------------
    def import_media(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Media import", "", MEDIA_FILTER)
        for f in files:
            self._add_to_bin(f)

    def _add_to_bin(self, path: str) -> Optional[ff.MediaInfo]:
        try:
            info = self.s.info(path)
        except ff.FFmpegError as e:
            QMessageBox.warning(self, "Import", str(e))
            return None
        for i in range(self.media.count()):
            if self.media.item(i).data(Qt.UserRole) == path:
                return info
        it = QListWidgetItem(f"{Path(path).name}\n{info.kind} {fmt_time(info.duration) if info.duration else ''}")
        it.setData(Qt.UserRole, path)
        icon = self._thumb(path, info)
        if icon:
            it.setIcon(icon)
        self.media.addItem(it)
        return info

    def _thumb(self, path: str, info: ff.MediaInfo) -> Optional[QIcon]:
        if not info.has_video:
            pm = QPixmap(120, 68)
            pm.fill(QColor("#27ae60"))
            return QIcon(pm)
        out = os.path.join(self._tmpdir, f"thumb{abs(hash(path))}.jpg")
        try:
            seek = [] if info.is_image else ["-ss", f"{min(1.0, info.duration / 3):.2f}"]
            ff.run([*seek, "-i", path, "-frames:v", "1", "-vf", "scale=240:-2", out])
            return QIcon(QPixmap(out))
        except ff.FFmpegError:
            return None

    def _add_selected_media(self):
        for it in self.media.selectedItems():
            self.s.add_media(it.data(Qt.UserRole))

    def _media_menu(self, pos):
        it = self.media.itemAt(pos)
        if not it:
            return
        path = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction("Timeline'ga qo'shish", lambda: self.s.add_media(path))
        m.addAction("Ustma-ust (PiP) qilib qo'shish", lambda: self._overlay_from(path))
        m.addAction("Musiqa qilib qo'shish", lambda: self._audio_from(path))
        m.addAction("Ko'rish", lambda: self._play_source(path, 0))
        m.exec(self.media.mapToGlobal(pos))

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for url in ev.mimeData().urls():
            p = url.toLocalFile()
            if p and os.path.isfile(p):
                if self._add_to_bin(p):
                    self.s.add_media(p)

    # ---- editing --------------------------------------------------------------
    def split(self):
        if not self.s.split_at_playhead():
            self.status.showMessage("Bo'lish uchun kursorni (qizil chiziq) klip ustiga qo'ying.", 4000)

    def add_text(self):
        t = self.s.playhead
        self.s.project.texts.append(TextItem(text="Matn kiriting", start=t, end=t + 3))
        self.s.selection = ("text", len(self.s.project.texts) - 1)
        self.s.commit()
        self.s.selection_changed.emit()

    def add_music(self):
        f, _ = QFileDialog.getOpenFileName(self, "Musiqa", "", MEDIA_FILTER)
        if f:
            self._audio_from(f)

    def _audio_from(self, f: str):
        from ..project import AudioTrack
        info = self._add_to_bin(f)
        if not info or not info.has_audio:
            QMessageBox.warning(self, "Musiqa", "Bu faylda audio yo'q.")
            return
        self.s.project.audio.append(AudioTrack(src=f, start=self.s.playhead, volume=0.5,
                                               fade_in=0.5, fade_out=1.5, duck=True))
        self.s.selection = ("audio", len(self.s.project.audio) - 1)
        self.s.commit()
        self.s.selection_changed.emit()

    def add_overlay(self):
        f, _ = QFileDialog.getOpenFileName(self, "Rasm yoki video", "", MEDIA_FILTER)
        if f:
            self._overlay_from(f)

    def _overlay_from(self, f: str):
        info = self._add_to_bin(f)
        if not info or not info.has_video:
            return
        t = self.s.playhead
        end = None if info.is_image else t + info.duration
        self.s.project.overlays.append(Overlay(src=f, start=t, end=end, width=0.35))
        self.s.selection = ("overlay", len(self.s.project.overlays) - 1)
        self.s.commit()
        self.s.selection_changed.emit()

    # ---- preview ----------------------------------------------------------------
    def _on_selection(self):
        item = self.s.selected()
        if self.s.selection and self.s.selection[0] == "clip" and item is not None:
            if not self.s.info(item.src).is_image:
                self._play_source(item.src, item.start, autoplay=False)

    def _play_source(self, path: str, start: float, autoplay=True):
        if not self.player:
            return
        self._preview_mode = False
        self.preview_label.setText(f"Manba: {Path(path).name}")
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.setPosition(int(start * 1000))
        if autoplay:
            self.player.play()

    def _on_player_pos(self, ms: int):
        if not self.seek_slider.isSliderDown():
            self.seek_slider.setValue(ms)
        self.time_label.setText(fmt_time(ms / 1000))
        if self._preview_mode:
            self.s.set_playhead(ms / 1000)

    def _on_timeline_seek(self, t: float):
        if self._preview_mode and self.player:
            self.player.setPosition(int(t * 1000))
        self.time_label.setText(fmt_time(t))

    def toggle_play(self):
        if not self.player:
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
            self.btn_play.setText("▶")
        else:
            self.player.play()
            self.btn_play.setText("⏸")

    def preview_project(self):
        if not self.s.project.clips:
            self.status.showMessage("Avval klip qo'shing.", 3000)
            return
        d = self.s.project.to_dict()
        d["output"]["quality"] = "draft"
        d["output"]["format"] = "mp4"
        if d.get("captions") and d["captions"].get("auto"):
            d["captions"]["model"] = "tiny"
        out = os.path.join(self._tmpdir, f"preview_{os.getpid()}_{id(d)}.mp4")
        self._start_render(d, out, preview=True)

    # ---- rendering ----------------------------------------------------------------
    def export(self):
        if not self.s.project.clips:
            QMessageBox.information(self, "Eksport", "Avval timeline'ga klip qo'shing.")
            return
        base = Path(self.s.path).with_suffix(".mp4") if self.s.path else \
            Path.home() / "Videos" / "montaj_video.mp4"
        dlg = ExportDialog(self.s.project, str(base), self)
        if dlg.exec() != QDialog.Accepted:
            return
        p = self.s.project
        p.output.format = dlg.fmt.currentData()
        p.output.quality = dlg.quality.currentData()
        p.output.loudnorm = dlg.loud.isChecked()
        self.s.commit()
        out = dlg.path.text()
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        self._start_render(p.to_dict(), out, preview=False)

    def _start_render(self, project_dict: dict, out: str, preview: bool):
        if self._thread is not None:
            self.status.showMessage("Render davom etmoqda...", 3000)
            return
        if self.player:
            self.player.stop()
            self.player.setSource(QUrl())
        self._render_is_preview = preview
        self._worker = RenderWorker(project_dict, out)
        self._thread = QThread(self)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._progress = dlg = QProgressDialog("Tayyorlanmoqda...", "Bekor qilish", 0, 1000, self)
        dlg.setWindowTitle("Ko'rish uchun tayyorlash" if preview else "Eksport")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.canceled.connect(self._worker.cancel, Qt.DirectConnection)
        # bound methods of this QObject -> queued into the GUI thread
        self._worker.progress.connect(self._on_render_progress)
        self._worker.finished.connect(self._on_render_done)
        self._worker.failed.connect(self._on_render_failed)
        self._thread.start()

    def _on_render_progress(self, frac: float, msg: str):
        dlg = self._progress
        if dlg is not None:
            dlg.setLabelText(msg)
            dlg.setValue(min(999, int(frac * 1000)))  # setValue may process events

    def _render_cleanup(self):
        if self._progress:
            self._progress.reset()
            self._progress = None
        if self._thread:
            self._thread.quit()
            self._thread.wait()
        self._thread = None
        self._worker = None

    def _on_render_done(self, path: str):
        self._render_cleanup()
        if self._render_is_preview:
            self._show_preview(path)
            return
        self.status.showMessage(f"Saqlandi: {path}", 10000)
        r = QMessageBox.question(self, "Tayyor", f"Video saqlandi:\n{path}\n\nPapkani ochaymi?")
        if r == QMessageBox.Yes:
            self._reveal(path)

    def _on_render_failed(self, msg: str):
        self._render_cleanup()
        if "Bekor qilindi" not in msg:
            QMessageBox.critical(self, "Xato", msg[-3000:])

    def _show_preview(self, path: str):
        if not self.player:
            return
        self._preview_mode = True
        self._preview_file = path
        self.preview_label.setText("Loyiha ko'rinishi (qoralama sifat)")
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.setPosition(int(self.s.playhead * 1000))
        self.player.play()
        self.btn_play.setText("⏸")

    @staticmethod
    def _reveal(path: str):
        folder = str(Path(path).parent)
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", path])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", folder])

    # ---- project files ---------------------------------------------------------------
    def _on_changed(self):
        total = self.s.total()
        n = len(self.s.project.clips)
        name = Path(self.s.path).name if self.s.path else "Yangi loyiha"
        self.setWindowTitle(f"{'*' if self.s.dirty else ''}{name} — Montaj")
        self.status.showMessage(f"{n} ta klip · davomiylik {fmt_time(total)}")
        for c in self.s.project.clips:
            self._add_to_bin(c.src)

    def _confirm_discard(self) -> bool:
        if not self.s.dirty:
            return True
        r = QMessageBox.question(self, "Saqlanmagan o'zgarishlar", "O'zgarishlarni saqlaysizmi?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save_project()
        return r == QMessageBox.Discard

    def new_project(self):
        if self._confirm_discard():
            self.s.reset(Project())
            self.media.clear()

    def open_project(self, path: Optional[str] = None):
        if path is None:
            if not self._confirm_discard():
                return
            path, _ = QFileDialog.getOpenFileName(self, "Loyiha", "", "Montaj loyiha (*.json)")
            if not path:
                return
        try:
            proj = Project.load(path)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Ochib bo'lmadi", str(e))
            return
        self.media.clear()
        self.s.reset(proj, path)

    def save_project(self, as_new=False) -> bool:
        path = self.s.path
        if as_new or not path:
            path, _ = QFileDialog.getSaveFileName(self, "Loyihani saqlash", "loyiha.json",
                                                  "Montaj loyiha (*.json)")
            if not path:
                return False
        self.s.project.save(path)
        self.s.path = path
        self.s.dirty = False
        self._on_changed()
        return True

    def about(self):
        QMessageBox.about(self, "Montaj", f"<b>Montaj {__version__}</b><br>FFmpeg asosidagi video "
                          "montaj dasturi: kesish, bo'lish, birlashtirish, o'tishlar, matn, musiqa, "
                          "tezlik, filtrlar/LUT, avto-subtitr, Reels/TikTok/YouTube formatlari.")

    def closeEvent(self, ev):
        if not self._confirm_discard():
            ev.ignore()
            return
        if self._worker:
            self._worker.cancel()
        ev.accept()


def apply_dark_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    base, alt, text = QColor("#1e2026"), QColor("#2a2d35"), QColor("#e6e6e6")
    pal.setColor(QPalette.Window, base)
    pal.setColor(QPalette.WindowText, text)
    pal.setColor(QPalette.Base, QColor("#16181d"))
    pal.setColor(QPalette.AlternateBase, alt)
    pal.setColor(QPalette.Text, text)
    pal.setColor(QPalette.Button, alt)
    pal.setColor(QPalette.ButtonText, text)
    pal.setColor(QPalette.Highlight, QColor("#3d7bfd"))
    pal.setColor(QPalette.HighlightedText, QColor("white"))
    pal.setColor(QPalette.ToolTipBase, alt)
    pal.setColor(QPalette.ToolTipText, text)
    app.setPalette(pal)


def main(project_path: Optional[str] = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Montaj")
    apply_dark_theme(app)
    try:
        ff.find_binary("ffmpeg")
    except ff.FFmpegError as e:
        QMessageBox.critical(None, "FFmpeg topilmadi", str(e))
        return 1
    if project_path is None and len(sys.argv) > 1 and sys.argv[1].endswith(".json"):
        project_path = sys.argv[1]
    w = MainWindow(project_path)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
