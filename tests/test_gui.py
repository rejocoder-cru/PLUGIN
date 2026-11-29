"""Headless smoke tests of the editor state and window (QT_QPA_PLATFORM=offscreen)."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from montaj.project import Clip, Project, Transition  # noqa: E402
from test_engine import media  # noqa: E402,F401  (fixture)


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_state_split_undo(app, media):
    from montaj.gui.state import EditorState
    s = EditorState()
    s.add_media(media["a"])
    s.add_media(media["img"])
    s.add_media(media["music"])
    assert len(s.project.clips) == 2 and len(s.project.audio) == 1
    s.project.clips[0].speed = 2  # 4 s -> 2 s on the timeline
    s.commit()
    s.set_playhead(1.0)
    assert s.split_at_playhead()
    a, b = s.project.clips[:2]
    assert a.end == pytest.approx(2.0) and b.start == pytest.approx(2.0)
    s.set_playhead(3.0)  # inside the photo (starts at 2.0, 3 s long)
    assert s.split_at_playhead()
    assert [c.duration for c in s.project.clips[2:]] == pytest.approx([1.0, 2.0])
    s.undo()
    s.undo()
    assert len(s.project.clips) == 2
    s.redo()
    assert len(s.project.clips) == 3
    s.move_clip(0, 2)
    assert s.project.clips[2].end == pytest.approx(2.0)
    s.add_transition_all("fade", 0.5)
    assert all(c.transition for c in s.project.clips[:-1])


def test_window_builds(app, media, tmp_path):
    from montaj.gui.app import MainWindow
    p = Project(clips=[Clip(src=media["a"], transition=Transition("fade", 0.5)), Clip(src=media["img"])])
    f = tmp_path / "p.json"
    p.save(f)
    w = MainWindow(str(f))
    w.show()
    app.processEvents()
    for sel in [("clip", 0), ("clip", 1), (None, 0)]:
        w.s.select(*sel)
        app.processEvents()
    w.add_text()
    assert len(w.s.project.texts) == 1
    w.s.dirty = False
    w.close()
