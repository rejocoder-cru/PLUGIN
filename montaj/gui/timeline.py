"""Multi-track timeline: video clips, picture-in-picture, text and audio rows.

Mouse:  click = select / move playhead (ruler) · drag clip = reorder · drag clip edges = trim ·
        drag text/audio/overlay = move in time, drag right edge = change length ·
        Ctrl + wheel = zoom.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QScrollArea, QWidget

from .state import EditorState

HEADER = 78
RULER = 24
ROW_H = 46
ROWS = [("clip", "Video", QColor("#3d7bfd")), ("overlay", "Ustma-ust", QColor("#a259ff")),
        ("text", "Matn", QColor("#f2994a")), ("audio", "Audio", QColor("#27ae60"))]
EDGE = 7


class TimelineCanvas(QWidget):
    seek = Signal(float)

    def __init__(self, state: EditorState, parent=None):
        super().__init__(parent)
        self.s = state
        self.pps = 60.0  # pixels per second
        self.setMouseTracking(True)
        self.setMinimumHeight(RULER + ROW_H * len(ROWS) + 8)
        self._drag: Optional[dict] = None
        self._items: list[tuple[str, int, QRectF]] = []
        state.changed.connect(self._relayout)
        state.selection_changed.connect(self.update)
        state.playhead_changed.connect(lambda _t: self.update())
        self._relayout()

    # ---- geometry ------------------------------------------------------
    def x_of(self, t: float) -> float:
        return HEADER + t * self.pps

    def t_of(self, x: float) -> float:
        return max(0.0, (x - HEADER) / self.pps)

    def _row_y(self, kind: str) -> float:
        return RULER + [r[0] for r in ROWS].index(kind) * ROW_H

    def _relayout(self) -> None:
        p = self.s.project
        total = self.s.total()
        items: list[tuple[str, int, QRectF]] = []
        for i, (off, dur) in enumerate(self.s.layout()):
            items.append(("clip", i, QRectF(self.x_of(off), self._row_y("clip") + 4,
                                            max(4.0, dur * self.pps), ROW_H - 8)))
        for kind, lst in (("overlay", p.overlays), ("text", p.texts)):
            for i, it in enumerate(lst):
                end = it.end if it.end is not None else max(total, it.start + 1)
                items.append((kind, i, QRectF(self.x_of(it.start), self._row_y(kind) + 4,
                                              max(4.0, (end - it.start) * self.pps), ROW_H - 8)))
        for i, a in enumerate(p.audio):
            try:
                info = self.s.info(a.src)
                ln = (min(a.end, info.duration) if a.end else info.duration) - a.source_start
                ln = ln / a.speed
            except Exception:
                ln = 1.0
            if a.loop:
                ln = max(total - a.start, 1.0)
            items.append(("audio", i, QRectF(self.x_of(a.start), self._row_y("audio") + 4,
                                             max(4.0, min(ln, max(total - a.start, 0.5)) * self.pps),
                                             ROW_H - 8)))
        # stack overlapping items of the same row into lanes
        laned: list[tuple[str, int, QRectF]] = []
        for kind, _l, _c in ROWS:
            row = [it for it in items if it[0] == kind]
            if kind == "clip":
                laned += row
                continue
            lanes: list[float] = []
            assign = []
            for it in sorted(row, key=lambda it: it[2].left()):
                for n, right in enumerate(lanes):
                    if it[2].left() >= right - 0.5:
                        lanes[n] = it[2].right()
                        break
                else:
                    n = len(lanes)
                    lanes.append(it[2].right())
                assign.append((it, n))
            nl = max(1, len(lanes))
            lh = (ROW_H - 8) / nl
            for (k, i, r), n in assign:
                laned.append((k, i, QRectF(r.left(), self._row_y(k) + 4 + n * lh, r.width(), lh - 1)))
        self._items = laned
        self.setMinimumWidth(int(self.x_of(total) + 300))
        self.update()

    # ---- painting --------------------------------------------------------
    def paintEvent(self, _ev):
        g = QPainter(self)
        g.setRenderHint(QPainter.Antialiasing)
        g.fillRect(self.rect(), QColor("#1b1d23"))
        # rows
        for n, (kind, label, color) in enumerate(ROWS):
            y = RULER + n * ROW_H
            g.fillRect(QRectF(0, y, self.width(), ROW_H), QColor("#22252c" if n % 2 else "#1f2228"))
            g.setPen(QColor("#9aa0aa"))
            g.drawText(QRectF(8, y, HEADER - 10, ROW_H), Qt.AlignVCenter, label)
        # ruler
        g.fillRect(QRectF(0, 0, self.width(), RULER), QColor("#14161a"))
        step = 1 if self.pps >= 40 else 5 if self.pps >= 10 else 15
        g.setPen(QColor("#6b717c"))
        f = QFont(g.font())
        f.setPointSize(8)
        g.setFont(f)
        t = 0
        while self.x_of(t) < self.width():
            x = self.x_of(t)
            g.drawLine(QPointF(x, RULER - 8), QPointF(x, RULER))
            g.drawText(QPointF(x + 3, 12), f"{int(t) // 60}:{int(t) % 60:02}")
            t += step
        # items
        colors = {k: c for k, _l, c in ROWS}
        sel = self.s.selection
        p = self.s.project
        for kind, i, r in self._items:
            c = QColor(colors[kind])
            if sel == (kind, i):
                g.setPen(QPen(QColor("white"), 2))
                c = c.lighter(125)
            else:
                g.setPen(QPen(c.darker(150), 1))
            g.setBrush(c)
            g.drawRoundedRect(r, 5, 5)
            g.setPen(QColor("white"))
            g.drawText(r.adjusted(6, 0, -4, 0), Qt.AlignVCenter | Qt.TextSingleLine,
                       self._label(kind, i))
            if kind == "clip" and i < len(p.clips) - 1 and p.clips[i].transition:
                g.setBrush(QColor("#ffd54f"))
                g.setPen(Qt.NoPen)
                cx, cy = r.right(), r.center().y()
                g.drawPolygon([QPointF(cx - 7, cy), QPointF(cx, cy - 7), QPointF(cx + 7, cy),
                               QPointF(cx, cy + 7)])
        # playhead
        x = self.x_of(self.s.playhead)
        g.setPen(QPen(QColor("#ff4757"), 2))
        g.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        g.end()

    def _label(self, kind: str, i: int) -> str:
        p = self.s.project
        if kind == "clip":
            c = p.clips[i]
            extra = f" ×{c.speed:g}" if c.speed != 1 else ""
            return Path(c.src).name + extra
        if kind == "text":
            return p.texts[i].text.replace("\n", " ")
        if kind == "audio":
            return "♪ " + Path(p.audio[i].src).name
        return Path(p.overlays[i].src).name

    # ---- mouse -----------------------------------------------------------
    def _hit(self, pos: QPointF):
        for kind, i, r in reversed(self._items):
            if r.contains(pos):
                if abs(pos.x() - r.right()) <= EDGE:
                    return kind, i, r, "right"
                if abs(pos.x() - r.left()) <= EDGE and kind == "clip":
                    return kind, i, r, "left"
                return kind, i, r, "body"
        return None

    def mousePressEvent(self, ev):
        pos = ev.position()
        if pos.y() < RULER:
            self._drag = {"mode": "seek"}
            self._seek(pos.x())
            return
        hit = self._hit(pos)
        if not hit:
            self.s.select(None)
            self._seek(pos.x())
            return
        kind, i, r, part = hit
        self.s.select(kind, i)
        item = self.s.selected()
        self._drag = {"mode": part, "kind": kind, "i": i, "x0": pos.x(),
                      "orig": {k: getattr(item, k) for k in ("start", "end", "duration")
                               if hasattr(item, k)}, "moved": False}

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if not self._drag:
            hit = self._hit(pos)
            self.setCursor(Qt.SizeHorCursor if hit and hit[3] != "body" else Qt.ArrowCursor)
            return
        d = self._drag
        if d["mode"] == "seek":
            self._seek(pos.x())
            return
        dt = (pos.x() - d["x0"]) / self.pps
        if abs(pos.x() - d["x0"]) > 3:
            d["moved"] = True
        item = self.s.selected()
        if item is None or not d["moved"]:
            return
        o = d["orig"]
        if d["kind"] == "clip":
            info = self.s.info(item.src)
            if d["mode"] == "right":
                if info.is_image:
                    item.duration = max(0.2, o["duration"] + dt)
                else:
                    base_end = o["end"] if o["end"] is not None else info.duration
                    item.end = min(info.duration, max(item.start + 0.1, base_end + dt * item.speed))
            elif d["mode"] == "left" and not info.is_image:
                end = item.end if item.end is not None else info.duration
                item.start = max(0.0, min(end - 0.1, o["start"] + dt * item.speed))
            else:
                return  # reorder handled on release
        else:
            if d["mode"] == "right":
                if d["kind"] == "audio":
                    info = self.s.info(item.src)
                    base_end = o["end"] if o["end"] is not None else info.duration
                    item.end = min(info.duration, max(item.source_start + 0.1, base_end + dt))
                else:
                    base_end = o["end"] if o["end"] is not None else self.s.total()
                    item.end = max(item.start + 0.1, base_end + dt)
            else:
                item.start = max(0.0, o["start"] + dt)
                if d["kind"] != "audio" and o["end"] is not None:
                    item.end = item.start + (o["end"] - o["start"])
        self._relayout()

    def mouseReleaseEvent(self, ev):
        d, self._drag = self._drag, None
        if not d or d["mode"] == "seek":
            return
        if not d["moved"]:
            self._seek(ev.position().x())
            return
        if d["kind"] == "clip" and d["mode"] == "body":
            x = ev.position().x()
            centers = [r.center().x() for k, _i, r in self._items if k == "clip"]
            dst = sum(1 for n, cx in enumerate(centers) if cx < x and n != d["i"])
            self.s.move_clip(d["i"], dst)
        else:
            self.s.commit()

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.ControlModifier:
            factor = 1.15 if ev.angleDelta().y() > 0 else 1 / 1.15
            self.pps = max(4.0, min(400.0, self.pps * factor))
            self._relayout()
            ev.accept()
        else:
            ev.ignore()

    def _seek(self, x: float) -> None:
        self.s.set_playhead(self.t_of(x))
        self.seek.emit(self.s.playhead)


class Timeline(QScrollArea):
    def __init__(self, state: EditorState, parent=None):
        super().__init__(parent)
        self.canvas = TimelineCanvas(state)
        self.setWidget(self.canvas)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setMinimumHeight(self.canvas.minimumHeight() + 20)

    def zoom(self, factor: float) -> None:
        self.canvas.pps = max(4.0, min(400.0, self.canvas.pps * factor))
        self.canvas._relayout()
