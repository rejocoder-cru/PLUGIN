"""Editor state shared by all GUI widgets: project, selection, undo history, media cache."""
from __future__ import annotations

import copy
from typing import Optional

from PySide6.QtCore import QObject, Signal

from .. import ffmpeg as ff
from ..project import Clip, Project, Transition
from ..render import timeline_layout


class EditorState(QObject):
    changed = Signal()            # project content changed
    selection_changed = Signal()
    playhead_changed = Signal(float)

    def __init__(self):
        super().__init__()
        self.project = Project()
        self.path: Optional[str] = None
        self.selection: Optional[tuple[str, int]] = None  # ("clip"|"text"|"audio"|"overlay", index)
        self.playhead = 0.0
        self.dirty = False
        self._infos: dict[str, ff.MediaInfo] = {}
        self._undo: list[dict] = [self.project.to_dict()]
        self._redo: list[dict] = []

    # ---- media ---------------------------------------------------------
    def info(self, path: str) -> ff.MediaInfo:
        if path not in self._infos:
            self._infos[path] = ff.probe(path)
        return self._infos[path]

    def layout(self) -> list[tuple[float, float]]:
        try:
            return timeline_layout(self.project, self.info)
        except ff.FFmpegError:
            return [(0.0, 0.0) for _ in self.project.clips]

    def total(self) -> float:
        lay = self.layout()
        return max((o + d for o, d in lay), default=0.0)

    # ---- history -------------------------------------------------------
    def commit(self) -> None:
        snap = self.project.to_dict()
        if self._undo and self._undo[-1] == snap:
            self.changed.emit()
            return
        self._undo.append(snap)
        self._undo = self._undo[-200:]
        self._redo.clear()
        self.dirty = True
        self.changed.emit()

    def _restore(self, snap: dict) -> None:
        self.project = Project.from_dict(copy.deepcopy(snap))
        if self.selection and not self._valid(self.selection):
            self.selection = None
        self.dirty = True
        self.changed.emit()
        self.selection_changed.emit()

    def undo(self) -> None:
        if len(self._undo) > 1:
            self._redo.append(self._undo.pop())
            self._restore(self._undo[-1])

    def redo(self) -> None:
        if self._redo:
            snap = self._redo.pop()
            self._undo.append(snap)
            self._restore(snap)

    def reset(self, project: Project, path: Optional[str] = None) -> None:
        self.project = project
        self.path = path
        self.selection = None
        self._undo = [project.to_dict()]
        self._redo.clear()
        self.dirty = False
        self.changed.emit()
        self.selection_changed.emit()

    # ---- selection -----------------------------------------------------
    def _list(self, kind: str) -> list:
        return {"clip": self.project.clips, "text": self.project.texts,
                "audio": self.project.audio, "overlay": self.project.overlays}[kind]

    def _valid(self, sel) -> bool:
        kind, idx = sel
        return 0 <= idx < len(self._list(kind))

    def select(self, kind: Optional[str], idx: int = 0) -> None:
        self.selection = (kind, idx) if kind else None
        self.selection_changed.emit()

    def selected(self):
        if self.selection and self._valid(self.selection):
            return self._list(self.selection[0])[self.selection[1]]
        return None

    def set_playhead(self, t: float) -> None:
        self.playhead = max(0.0, min(t, self.total()))
        self.playhead_changed.emit(self.playhead)

    # ---- editing operations ---------------------------------------------
    def delete_selected(self) -> None:
        if not self.selection or not self._valid(self.selection):
            return
        kind, idx = self.selection
        del self._list(kind)[idx]
        self.selection = None
        self.commit()
        self.selection_changed.emit()

    def duplicate_selected(self) -> None:
        if not self.selection or not self._valid(self.selection):
            return
        kind, idx = self.selection
        lst = self._list(kind)
        lst.insert(idx + 1, copy.deepcopy(lst[idx]))
        self.selection = (kind, idx + 1)
        self.commit()
        self.selection_changed.emit()

    def move_clip(self, src: int, dst: int) -> None:
        clips = self.project.clips
        if src == dst or not (0 <= src < len(clips)):
            return
        c = clips.pop(src)
        dst = max(0, min(dst, len(clips)))
        clips.insert(dst, c)
        self.selection = ("clip", dst)
        self.commit()
        self.selection_changed.emit()

    def split_at_playhead(self) -> bool:
        """CapCut/VN 'Split': cut the clip under the playhead into two clips."""
        t = self.playhead
        for i, (off, dur) in enumerate(self.layout()):
            if off + 0.05 < t < off + dur - 0.05:
                c = self.project.clips[i]
                info = self.info(c.src)
                local = t - off
                a, b = copy.deepcopy(c), copy.deepcopy(c)
                if info.is_image:
                    a.duration, b.duration = local, c.duration - local
                else:
                    cut = c.start + local * c.speed
                    a.end, b.start = cut, cut
                a.transition = None
                a.fade_out, b.fade_in = 0.0, 0.0
                self.project.clips[i:i + 1] = [a, b]
                self.selection = ("clip", i + 1)
                self.commit()
                self.selection_changed.emit()
                return True
        return False

    def add_media(self, path: str) -> None:
        info = self.info(path)
        if info.has_video:
            self.project.clips.append(Clip(src=path))
            self.selection = ("clip", len(self.project.clips) - 1)
        else:
            from ..project import AudioTrack
            self.project.audio.append(AudioTrack(src=path, start=self.playhead, volume=0.5,
                                                 fade_in=0.5, fade_out=1.0))
            self.selection = ("audio", len(self.project.audio) - 1)
        self.commit()
        self.selection_changed.emit()

    def add_transition_all(self, kind: str, duration: float) -> None:
        for c in self.project.clips[:-1]:
            c.transition = Transition(kind, duration) if kind != "none" else None
        self.commit()
