"""画面をマウスとキーで動かす。"""
import json

import numpy as np
import pytest
from conftest import requires_graphica

pytestmark = requires_graphica
pytest.importorskip("graphica.plugin.testing")

from digitizer import images  # noqa: E402
from digitizer.window import DigitizerWindow  # noqa: E402
from figures import Plot  # noqa: E402
from graphica.plugin.testing import FakePluginContext  # noqa: E402
from PySide6.QtCore import QEvent, QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent, QImage, QKeyEvent, QMouseEvent, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

LEFT, RIGHT = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
NONE, SHIFT = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier
X = np.linspace(0.5, 9.5, 12)


def draw(ax):
    line = np.linspace(0, 10, 500)
    ax.plot(line, 5 + 3 * np.sin(line), color="tab:blue", lw=1.5)
    ax.scatter(X, 1 + 0.5 * X, s=40 * np.linspace(0.99, 1.01, 12), color="tab:red", snap=False)


@pytest.fixture(scope="module")
def plot():
    return Plot(draw)


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "settings").mkdir()
    return FakePluginContext(data_dir=str(tmp_path / "settings"))


@pytest.fixture
def path(plot, tmp_path):
    target = tmp_path / "Fig3.png"
    target.write_bytes(plot.png())
    return target


@pytest.fixture
def window(ctx, path):
    window = DigitizerWindow(ctx)
    window.resize(1200, 800)
    window.open()
    window.setGeometry(0, 0, 1200, 800)
    window.open_files([str(path)])
    QApplication.processEvents()
    window.canvas.fit()
    yield window
    window.close()
    window.deleteLater()


def mouse(widget, kind, at, button=LEFT, modifiers=NONE):
    held = button if kind != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
    QApplication.sendEvent(widget, QMouseEvent(kind, at, widget.mapToGlobal(at), button, held, modifiers))


def drag(window, start, end, button=LEFT, modifiers=NONE):
    """start と end は画像の位置。"""
    canvas = window.canvas
    a, b = canvas.to_screen(start), canvas.to_screen(end)
    mouse(canvas, QEvent.Type.MouseButtonPress, a, button, modifiers)
    for point in ((a + b) / 2, b):
        mouse(canvas, QEvent.Type.MouseMove, point, button, modifiers)
    mouse(canvas, QEvent.Type.MouseButtonRelease, b, button, modifiers)


def click(window, at, modifiers=NONE):
    drag(window, at, at, modifiers=modifiers)


def key(widget, code, modifiers=NONE):
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(widget, QKeyEvent(kind, code, modifiers))


def type_text(field, text):
    field.clear()
    field.insert(text)
    field.textEdited.emit(text)


def calibrate(window, plot):
    points, values = plot.corners()
    for k in ("x1", "x2", "y1", "y2"):
        # X1 と Y1 は同じ角なので、Y の点は枠の右の辺で取る
        at = (points["x2"][0], points[k][1]) if k[0] == "y" else points[k]
        if k == "y1":
            at = (at[0] - 30, at[1])
        click(window, at)
        type_text(window.side.calibrate.values[k], f"{values[k]:g}")
    assert window.editor.calibration()[0] is not None


def answer(monkeypatch, text):
    """確認の画面で、text のボタンを押したことにする。"""
    def pressed(box):
        monkeypatch.setattr(box, "clickedButton", lambda: next(b for b in box.buttons() if b.text() == text),
                            raising=False)
    monkeypatch.setattr(QMessageBox, "exec", pressed)


def test_calibration_by_clicks(window, plot):
    editor, page = window.editor, window.side.calibrate
    assert editor.mode == "calibrate" and editor.axis_key == "x1"
    points, _values = plot.corners()
    click(window, points["x1"])
    assert editor.axis_key == "x2" and page.values["x1"].hasFocus()
    page.values["x1"].returnPressed.emit()
    assert window.canvas.hasFocus()
    editor.undo()
    assert editor.axis_key == "x1"
    calibrate(window, plot)
    truth = plot.to_pixel(3, 7)[0]
    assert editor.calibration()[0].to_data([truth])[0] == pytest.approx([3, 7], abs=0.02)
    assert "較正できました" in page.status.text()
    window.canvas._hover(window.canvas.to_screen(truth))
    assert window.readout.text() == "X = 3.000、Y = 7.000"


def test_move_and_nudge_the_axis_points(window):
    editor = window.editor
    click(window, (100, 200))
    drag(window, (100, 200), (130, 210))
    assert editor.f.state["points"]["x1"] == pytest.approx((130, 210))
    assert editor.axis_key == "x1"
    key(window.canvas, Qt.Key.Key_Right)
    key(window.canvas, Qt.Key.Key_Up, SHIFT)
    assert editor.f.state["points"]["x1"] == pytest.approx((131, 209.9))
    editor.undo()       # 矢印キー2回で1回分
    assert editor.f.state["points"]["x1"] == pytest.approx((130, 210))
    editor.undo()
    assert editor.f.state["points"]["x1"] == pytest.approx((100, 200))


def test_axis_settings(window, plot):
    editor, page = window.editor, window.side.calibrate
    calibrate(window, plot)
    page.scales["y"].buttons[1].click()
    assert "0 より大きい" in page.status.text()
    type_text(page.values["y1"], "10^-2")
    assert editor.calibration()[0].logs == (False, True)
    type_text(page.names["x"], "Time (s)")
    assert editor.f.state["names"] == ("Time (s)", "Y")
    page.tilted.setChecked(True)
    assert editor.f.state["tilted"] and "傾き" in page.tilt_note.text()


def test_points_add_move_select_delete(window):
    editor = window.editor
    editor.set_mode("points")
    for at in ((100, 100), (200, 100), (300, 200)):
        click(window, at)
    assert len(editor.f.series["points"]) == 3 and editor.selection == {2}
    drag(window, (200, 100), (220, 130))
    assert editor.f.series["points"][1] == pytest.approx((220, 130)) and editor.selection == {1}
    drag(window, (80, 80), (240, 150))
    assert editor.selection == {0, 1}
    click(window, (300, 200), SHIFT)
    assert editor.selection == {0, 1, 2}
    click(window, (100, 100), SHIFT)
    assert editor.selection == {1, 2}
    drag(window, (220, 130), (230, 130))        # 選んだ2点が一緒に動く
    assert np.allclose(editor.f.series["points"], [(100, 100), (230, 130), (310, 200)])
    editor.remove_selected()
    assert len(editor.f.series["points"]) == 1
    editor.undo()
    editor.undo()
    assert np.allclose(editor.f.series["points"], [(100, 100), (220, 130), (300, 200)])


def test_clicks_outside_the_image_do_nothing(window):
    editor = window.editor
    editor.set_mode("points")
    click(window, (-5, 50))
    assert editor.f.series["points"] == ()


def test_zoom_and_pan(window):
    canvas = window.canvas
    before, scale = canvas.to_image(QPointF(300, 300)), canvas.scale
    wheel = QWheelEvent(QPointF(300, 300), canvas.mapToGlobal(QPointF(300, 300)), QPointF(0, 0).toPoint(),
                        QPointF(0, 360).toPoint(), Qt.MouseButton.NoButton, NONE, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(canvas, wheel)
    assert canvas.scale > 1.5 * scale and canvas.to_image(QPointF(300, 300)) == pytest.approx(before)
    drag(window, before, (before[0] + 20, before[1]), RIGHT)
    assert canvas.to_image(QPointF(300, 300))[0] == pytest.approx(before[0] - 20)
    canvas.fit()
    assert canvas.scale == pytest.approx(scale)


def test_auto_line_and_markers_then_send(window, plot, ctx):
    editor = window.editor
    calibrate(window, plot)
    editor.set_mode("auto")
    assert editor.f.auto["region"] is not None
    click(window, plot.to_pixel(8, 5 + 3 * np.sin(8))[0])
    assert editor.preview is not None and len(editor.preview.points) > 400
    window.side.auto.take.click()
    assert editor.preview is None and editor.f.series["kind"] == "Line"
    window.side.auto.kind.buttons[1].click()
    click(window, plot.to_pixel(X[8], 1 + 0.5 * X[8])[0])
    assert len(editor.preview.points) == 12
    assert window.side.auto.take.text() == "新しい系列にする"
    window.side.auto.take.click()
    assert [s["kind"] for s in editor.f.state["series"]] == ["Line", "Scatter"]
    window.send()
    assert not ctx.messages and len(ctx.undo_descriptions) == 1
    line, dots = ctx.datasets()
    assert (line.plot_type, dots.plot_type, line.name) == ("Line", "Scatter", "Fig3 1")
    assert np.abs(line.y_data - (5 + 3 * np.sin(line.x_data))).max() < 0.05
    assert np.allclose(dots.x_data, X, atol=0.03) and np.allclose(dots.y_data, 1 + 0.5 * X, atol=0.04)
    assert "Fig3.png" in line.provenance["operation"] and "近似" in line.provenance["operation"]
    from graphica.core.methods_text import describe_operation     # 本体の履歴に、そのまま文として出る
    assert describe_operation(line.provenance) == line.provenance["operation"]


def test_region_replace_and_add(window, plot):
    editor = window.editor
    editor.set_mode("auto")
    a, b = plot.to_pixel([1, 5], [9, 0.2])
    drag(window, a, b)
    assert editor.f.auto["region"] == pytest.approx((a[0], a[1], b[0], b[1]))
    at = plot.to_pixel(3, 5 + 3 * np.sin(3))[0]
    click(window, at)
    half = len(editor.preview.points)
    assert 150 < half < 220
    editor.take_preview("new")
    click(window, at)
    window.side.auto.append.click()
    assert len(editor.f.series["points"]) == 2 * half
    click(window, at)
    window.side.auto.replace.click()
    assert len(editor.f.series["points"]) == half and len(editor.f.state["series"]) == 1


def test_exclude_the_legend(window, plot):
    editor = window.editor
    editor.set_mode("auto")
    editor.set_auto(kind="Scatter")
    click(window, plot.to_pixel(X[0], 1 + 0.5 * X[0])[0])
    assert len(editor.preview.points) == 12
    a, b = plot.to_pixel([0.2, 1.7], [2.3, 0.7])        # 左の2個を囲む
    drag(window, a, b, modifiers=SHIFT)
    assert len(editor.preview.points) == 10
    window.side.auto._frame()
    assert editor.f.auto["exclude"] == () and len(editor.preview.points) == 12


def test_the_clicked_one_of_similar_lines(window, ctx, tmp_path):
    x = np.linspace(0, 10, 500)
    lines = ((lambda x: 3 + 0.2 * x, "#1f77b4"), (lambda x: 4.6 + 0.2 * x, "#4a90c4"))
    plot = Plot(lambda ax: [ax.plot(x, f(x), color=c, lw=1.5) for f, c in lines])
    (tmp_path / "two.png").write_bytes(plot.png())
    window.open_files([str(tmp_path / "two.png")])
    window.canvas.fit()
    calibrate(window, plot)
    editor = window.editor
    editor.set_mode("auto")
    for f, _color in lines:
        click(window, plot.to_pixel(5, f(5))[0])
        found = editor.calibration()[0].to_data(editor.preview.points)
        assert len(found) > 455 and np.abs(found[:, 1] - f(found[:, 0])).max() < 0.1
    data = json.loads(json.dumps(ctx.save_project()))
    assert editor.f.auto["at"] is not None
    window.side.auto.take.click()
    assert editor.f.auto["at"] is None
    del data["figures"][1]["auto"]["at"]        # 1.0.0 で保存したもの
    ctx.load_project(data)
    editor.set_mode("auto")
    editor.update_preview()
    assert len(editor.preview.points) > 455


def test_background_click_is_refused(window, plot):
    window.editor.set_mode("auto")
    notes = []
    window.editor.notice.connect(notes.append)
    click(window, plot.to_pixel(1, 9.5)[0])
    assert window.editor.f.auto["color"] is None and "背景" in notes[0]


def test_send_needs_calibration_and_points(window, plot, ctx):
    window.editor.set_mode("points")
    window.send()
    assert "較正" in ctx.messages[-1][2] and window.editor.mode == "calibrate"
    calibrate(window, plot)
    window.send()
    assert "点がありません" in ctx.messages[-1][2] and not ctx.datasets()


def test_send_again_updates_or_adds(window, plot, ctx, monkeypatch):
    editor = window.editor
    calibrate(window, plot)
    editor.set_mode("points")
    for at in plot.to_pixel([6, 2], [3, 4]):
        click(window, at)
    window.send()
    ds = ctx.datasets()[0]
    assert list(ds.x_data) == pytest.approx([2, 6], abs=0.02)       # X の小さい順
    ctx.set_dataset_properties(ds, {"color": "#123456"})
    editor.set_series(sort=False)
    editor.change(names=("t", "t"))
    answer(monkeypatch, "更新する")
    window.send()
    assert len(ctx.datasets()) == 1 and list(ds.x_data) == pytest.approx([6, 2], abs=0.02)
    assert ds.color == "#123456" and (ds.x_col_name, ds.y_col_name) == ("t", "t (Y)")
    answer(monkeypatch, "キャンセル")
    window.send()
    assert len(ctx.datasets()) == 1
    answer(monkeypatch, "別に追加する")
    window.send()
    assert len(ctx.datasets()) == 2


def test_unchecked_series_are_not_sent(window, plot, ctx):
    calibrate(window, plot)
    window.editor.set_mode("points")
    click(window, (200, 200))
    window.editor.add_series()
    click(window, (300, 200))
    box = window.side.series.list
    box.item(0).setCheckState(Qt.CheckState.Unchecked)
    box.item(1).setText("文献値")
    window.send()
    assert [d.name for d in ctx.datasets()] == ["文献値"]


def test_save_and_reopen(window, plot, ctx, tmp_path):
    calibrate(window, plot)
    window.editor.set_mode("points")
    click(window, (200, 200))
    data = json.loads(json.dumps(ctx.save_project()))
    revision = window._saved_revision
    ctx.save_project()
    assert window._saved_revision == revision
    ctx.load_project(None)
    assert window.editor.f is None and window.welcome.isVisible() and ctx.save_project() is None
    ctx.load_project(data)
    f = window.editor.f
    assert f.name == "Fig3" and len(f.series["points"]) == 1 and window.editor.mode == "points"
    assert f.calibration().to_data([(200, 200)]).shape == (1, 2)
    fresh = DigitizerWindow(FakePluginContext(project_data=data, data_dir=str(tmp_path)))
    assert len(fresh.editor.figures) == 1
    fresh.deleteLater()


def test_misread_values_of_1_0_0_are_told(window, plot, ctx):
    """1.0.0 は 10³ を 103 と読んでいた。黙って値を変えず、どれがどう変わったかを知らせる。"""
    calibrate(window, plot)
    type_text(window.side.calibrate.values["x2"], "10³")
    window.editor.set_mode("points")
    click(window, plot.to_pixel(5, 5)[0])
    window.send()
    data = json.loads(json.dumps(ctx.save_project()))
    ctx.load_project(data)
    assert not ctx.messages                 # この版で保存したものは、何も言わない
    del data["figures"][0]["reading"]
    ctx.load_project(data)
    text = ctx.messages[-1][2]
    assert "「Fig3」の X2「10³」: 103 → 1000" in text and "更新する" in text and len(ctx.messages) == 1
    assert window.editor.calibration()[0].to_data(plot.to_pixel(5, 5))[0] == pytest.approx([500, 5], abs=2)
    data["figures"][0]["state"]["texts"]["x2"], data["figures"][0]["sent"] = "10 3", {}
    ctx.load_project(data)
    assert "103 → 読めません" in ctx.messages[-1][2] and "更新する" not in ctx.messages[-1][2]
    assert window.editor.mode == "calibrate" and "「10 3」" in window.side.calibrate.status.text()
    assert len(window.editor.f.series["points"]) == 1


def test_newer_data_is_kept(window, ctx, path):
    newer = {"format": 99, "figures": [{"something": 1}]}
    ctx.load_project(newer)
    assert "新しい版" in ctx.messages[-1][2] and window.editor.f is None
    window.open_files([str(path)])
    assert ctx.save_project() == newer


def test_broken_figures_are_reported(window, ctx):
    ctx.load_project({"format": 1, "figures": [{"name": "A", "image": "xx"}, 3, {"name": "B", "image": "AAAA"}]})
    assert ctx.messages[-1][2].endswith("A、名前の無い図、B") and window.editor.f is None


def test_paste_and_drop(window, ctx, path):
    image = QImage(300, 200, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    QApplication.clipboard().setImage(image)
    window.paste()
    assert window.editor.f.name == "貼り付けた図" and tuple(window.editor.rgb[0, 0]) == (255, 255, 255)
    files = QMimeData()
    files.setUrls([QUrl.fromLocalFile(str(path))])
    event = QDropEvent(QPointF(50, 50), Qt.DropAction.CopyAction, files, LEFT, NONE)
    window.dropEvent(event)
    assert [f.name for f in window.editor.figures] == ["Fig3", "貼り付けた図", "Fig3 (2)"]
    window.figures.activated.emit(1)
    assert window.editor.current == 1
    empty = QMimeData()
    empty.setText("abc")
    window.take_mime(empty, "x")
    assert ctx.messages[-1][0] == "error" and len(window.editor.figures) == 3


def test_open_dialog_remembers_the_folder(window, path, monkeypatch, ctx):
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a: ([str(path)], ""))
    window.choose_files()
    assert len(window.editor.figures) == 2
    other = DigitizerWindow(FakePluginContext(data_dir=ctx.data_dir))
    assert other.settings["last_folder"] == str(path.parent).replace("\\", "/") or \
        other.settings["last_folder"] == str(path.parent)
    other.deleteLater()


def test_unreadable_file(window, ctx, tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_text("not an image")
    window.open_files([str(bad), str(tmp_path / "missing.png")])
    assert "bad.png" in ctx.messages[-1][2] and "missing.png" in ctx.messages[-1][2]
    assert len(window.editor.figures) == 1


def test_large_images_are_reduced(tmp_path):
    big = QImage(6000, 1500, QImage.Format.Format_RGB32)
    big.fill(Qt.GlobalColor.white)
    big.save(str(tmp_path / "big.png"))
    data, scaled = images.read_file(str(tmp_path / "big.png"))
    assert scaled and images.decode(data)[0].width() == images.MAX_SIDE
    assert images.decode(images.from_image(big)[0])[0].height() == 1000


def test_jpeg_is_kept_as_it_is(tmp_path):
    image = QImage(100, 80, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.red)
    image.save(str(tmp_path / "a.jpg"))
    data, scaled = images.read_file(str(tmp_path / "a.jpg"))
    assert data == (tmp_path / "a.jpg").read_bytes() and not scaled


def test_close_figure_asks_only_when_there_is_work(window, monkeypatch):
    window.editor.set_mode("points")
    click(window, (200, 200))
    answer(monkeypatch, "キャンセル")
    window.remove_figure()
    assert window.editor.f is not None
    answer(monkeypatch, "閉じる")
    window.remove_figure()
    assert window.editor.f is None and window.welcome.isVisible()
