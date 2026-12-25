import numpy as np
import pytest
from digitizer.calibrate import Calibration
from digitizer.extract import (background_color, color_distance, color_mask, find_frame, find_markers, ink_depth,
                               pick_color, trace_line)
from figures import Plot, rgb_of

X = np.linspace(0.3, 9.7, 24)


def trace(plot, color, tolerance=25, region="frame", step=1):
    region = find_frame(plot.rgb) if region == "frame" else region
    mask, distance, origin = color_mask(plot.rgb, rgb_of(color), tolerance, region)
    return Calibration(*plot.corners(), (plot.ax.get_xscale(), plot.ax.get_yscale())).to_data(
        trace_line(mask, distance, tolerance, origin, step))


def markers(plot, color, tolerance=25):
    mask, _d, origin = color_mask(plot.rgb, rgb_of(color), tolerance, find_frame(plot.rgb))
    return find_markers(mask, origin)


def scatter(ax, x, y, marker, color, size, **options):
    """matplotlib は同じ大きさの印を画素の格子に丸めて描くので(最大 1 画素ずれる)、大きさを少しだけ変えて避ける。"""
    ax.scatter(x, y, marker=marker, color=color, s=size ** 2 * np.linspace(0.99, 1.01, len(x)), snap=False, **options)


def assert_points(plot, found, x, y, within=0.6):
    """どの答えにも1つずつ、画素で within 以内の点がある。"""
    truth = plot.to_pixel(x, y)
    assert len(found.points) == len(truth)
    far = np.hypot(*(truth[:, None] - found.points[None]).transpose(2, 0, 1))
    assert sorted(far.argmin(axis=1)) == list(range(len(truth)))
    assert far.min(axis=1).max() < within


def test_color_distance_and_background():
    image = np.full((50, 50, 3), 250, np.uint8)
    image[10:20, 10:20] = (200, 30, 30)
    assert background_color(image) == (250, 250, 250)
    assert color_distance(image[12, 12], (200, 30, 30)) == pytest.approx(0, abs=1e-3)
    assert color_distance(np.array([255, 255, 255], np.uint8), (0, 0, 0)) == pytest.approx(100, abs=0.1)


def test_pick_color_takes_the_core_of_a_thin_line():
    plot = Plot(lambda ax: ax.plot([0, 10], [2, 8], color="tab:red", lw=1.5))
    x, y = plot.to_pixel(5, 5)[0]
    for shift in (-1.5, 0, 1.5):
        assert color_distance(np.array(pick_color(plot.rgb, x, y + shift), np.uint8), rgb_of("tab:red")) < 12


def test_find_frame():
    plot = Plot(lambda ax: ax.plot([0, 10], [2, 8]))
    left, top, right, bottom = find_frame(plot.rgb)
    (x0, y0), (x1, y1) = plot.to_pixel([0, 10], [0, 10])
    assert 0 < left - x0 < 4 and 0 < x1 - right < 4 and 0 < y0 - bottom < 4 and 0 < top - y1 < 4


def test_find_frame_with_only_two_axes_and_without_any():
    def draw(ax):
        ax.plot([0, 10], [2, 8])
        ax.spines[["top", "right"]].set_visible(False)
    plot = Plot(draw)
    left, top, right, bottom = find_frame(plot.rgb)
    assert left > 50 and top == 0 and right == plot.rgb.shape[1] and bottom < plot.rgb.shape[0] - 20
    assert find_frame(np.full((100, 100, 3), 255, np.uint8)) is None


@pytest.mark.parametrize("width", [0.8, 1.5, 4])
def test_trace_line_is_within_a_pixel(width):
    x = np.linspace(0, 10, 400)
    plot = Plot(lambda ax: ax.plot(x, 5 + 3 * np.sin(x), color="tab:blue", lw=width))
    found = trace(plot, "tab:blue", 35)
    assert len(found) > 440
    error = np.abs(found[:, 1] - (5 + 3 * np.sin(found[:, 0])))
    assert error.max() < 1.2 * 10 / 308         # 軸の高さは 308 画素


def test_trace_black_line_inside_a_black_frame():
    x = np.linspace(0, 10, 400)
    plot = Plot(lambda ax: ax.plot(x, 2 + 0.5 * x, color="black", lw=1.5))
    found = trace(plot, "black", 40)
    inner = found[(found[:, 0] > 0.3) & (found[:, 0] < 9.7)]
    assert np.abs(inner[:, 1] - (2 + 0.5 * inner[:, 0])).max() < 0.06


def test_trace_keeps_the_height_of_sharp_peaks():
    x = np.linspace(0, 10, 4000)
    y = 1 + sum(h * np.exp(-((x - c) / 0.035) ** 2) for c, h in ((2, 8), (5, 5), (8, 3)))
    plot = Plot(lambda ax: ax.plot(x, y, color="tab:green", lw=1.2), dpi=150)
    found = trace(plot, "tab:green", 35)
    for center, height in ((2, 9), (5, 6), (8, 4)):
        near = np.abs(found[:, 0] - center) < 0.1
        assert found[near, 1].max() == pytest.approx(height, abs=0.12)


def test_trace_ignores_the_legend_and_crossings():
    x = np.linspace(0, 10, 400)

    def draw(ax):
        ax.plot(x, 3 + 0.2 * x, color="tab:red", lw=1.5, label="A")
        ax.plot(x, 8 - 0.6 * x, color="tab:blue", lw=1.5, label="B")
        ax.legend(loc="upper right")
    found = trace(Plot(draw), "tab:red", 30)
    assert np.abs(found[:, 1] - (3 + 0.2 * found[:, 0])).max() < 0.08


def trace_clicked(plot, spot, tolerance=25):
    """画面と同じように、画像の spot をクリックして線を拾う。"""
    left, top, right, bottom = region = find_frame(plot.rgb)
    mask, distance, origin = color_mask(plot.rgb, pick_color(plot.rgb, *spot), tolerance, region)
    ink = ink_depth(plot.rgb[top:bottom, left:right], mask, background_color(plot.rgb))
    return Calibration(*plot.corners()).to_data(trace_line(mask, distance, tolerance, origin, 1, ink, spot))


PIXEL = 10 / 308            # 軸の高さは 308 画素
CURVES = {
    "parallel": (lambda x: 3 + 0.2 * x, lambda x: 4.6 + 0.2 * x),
    "flat": (lambda x: 5 + 2 * np.sin(x), lambda x: 1 + 0 * x),
    "waves": (lambda x: 3 + 1.5 * np.sin(2 * x), lambda x: 7 + 1.5 * np.sin(2 * x + 1)),
}


@pytest.mark.parametrize("curves", CURVES)
@pytest.mark.parametrize("colors", [("#1f77b4", "#4a90c4"), ("#d62728", "#e8595a"), ("#1f77b4", "#1f77b4")])
@pytest.mark.parametrize("style, count", [("-", 455), ("--", 280)])
def test_the_clicked_one_of_similar_lines(curves, colors, style, count):
    """許容幅に入る色の線が2本あっても、クリックした方だけを拾う。"""
    x = np.linspace(0, 10, 500)

    def draw(ax):
        for f, color in zip(CURVES[curves], colors):
            ax.plot(x, f(x), style, color=color, lw=1.5)
    plot = Plot(draw)
    for f in CURVES[curves]:
        # 破線の切れ目でない所をクリックする
        near = [plot.to_pixel(u, f(u))[0] for u in np.linspace(3, 3.3, 15)]
        spot = max(near, key=lambda p: color_distance(plot.rgb[int(p[1]), int(p[0])], (255, 255, 255)))
        found = trace_clicked(plot, tuple(spot))
        assert len(found) > count
        assert np.abs(found[:, 1] - f(found[:, 0])).max() < 3 * PIXEL       # 2本は 40 画素より離れている


def test_similar_lines_that_cross():
    x = np.linspace(0, 10, 500)
    lines = ((lambda x: 2 + 0.6 * x, "#1f77b4"), (lambda x: 8 - 0.6 * x, "#4a90c4"))
    plot = Plot(lambda ax: [ax.plot(x, f(x), color=c, lw=1.5) for f, c in lines])
    for f, _color in lines:
        found = trace_clicked(plot, tuple(plot.to_pixel(3, f(3))[0]))
        error = np.abs(found[:, 1] - f(found[:, 0]))
        assert len(found) > 455 and error.max() < 5 * PIXEL     # 交点では、2本の塗りが1つになる
        assert error[np.abs(found[:, 0] - 5) > 0.3].max() < 1.5 * PIXEL


def test_a_click_on_the_legend_only_picks_the_color():
    x = np.linspace(0, 10, 500)

    def draw(ax):
        ax.plot(x, 3 + 0.2 * x, color="tab:red", lw=1.5, label="A")
        ax.legend(loc="upper right")
    plot = Plot(draw)
    (x0, y0), (x1, y1) = plot.ax.get_legend().get_lines()[0].get_window_extent().get_points()
    found = trace_clicked(plot, ((x0 + x1) / 2, plot.rgb.shape[0] - (y0 + y1) / 2))
    assert len(found) > 455 and np.abs(found[:, 1] - (3 + 0.2 * found[:, 0])).max() < 0.08


def test_a_line_cut_in_two_is_kept_whole():
    """文字などで途切れた線の、クリックしていない側も同じ線として拾う。"""
    x = np.linspace(0, 10, 500)

    def draw(ax):
        ax.plot(x, 3 + 0.2 * x, color="tab:blue", lw=1.5)
        ax.axvspan(4.5, 6, color="white", zorder=5)
    plot = Plot(draw)
    found = trace_clicked(plot, tuple(plot.to_pixel(2, 3.4)[0]))
    assert found[:, 0].min() < 0.1 and found[:, 0].max() > 9.9
    assert np.abs(found[:, 1] - (3 + 0.2 * found[:, 0])).max() < 0.08


def test_trace_log_axis_and_step():
    x = np.logspace(0, 3, 200)
    plot = Plot(lambda ax: ax.plot(x, 1e-2 * x, color="tab:blue", lw=1.5), xlim=(1, 1000), ylim=(1e-3, 100),
                scales=("log", "log"))
    found = trace(plot, "tab:blue", 30)
    assert np.abs(np.log10(found[:, 1] / (1e-2 * found[:, 0]))).max() < 0.03
    assert len(trace(plot, "tab:blue", 30, step=5)) == -(-len(found) // 5)


def test_nothing_of_that_color():
    plot = Plot(lambda ax: ax.plot([0, 10], [2, 8], color="tab:blue"))
    assert len(trace(plot, "tab:red", 5)) == 0
    assert len(markers(plot, "tab:red", 5).points) == 0


@pytest.mark.parametrize("marker", ["o", "s", "^", "D", "+", "x", "."])
@pytest.mark.parametrize("size", [6, 10])
def test_markers(marker, size):
    y = 5 + 4 * np.sin(X)
    plot = Plot(lambda ax: scatter(ax, X, y, marker, "tab:orange", size))
    # 三角は、重心が印の基準の位置より下にある(大きさの 1/6 ほど)
    assert_points(plot, markers(plot, "tab:orange"), X, y, 0.6 if marker != "^" else 0.25 * size * 100 / 72)


@pytest.mark.parametrize("marker", ["o", "s"])
def test_open_markers(marker):
    y = 5 + 4 * np.sin(X)
    plot = Plot(lambda ax: scatter(ax, X, y, marker, "tab:purple", 8, facecolor="white", linewidth=1.5))
    assert_points(plot, markers(plot, "tab:purple", 35), X, y)


def test_markers_joined_by_a_line():
    y = 5 + 4 * np.sin(X)

    def draw(ax):
        scatter(ax, X, y, "o", "tab:blue", 8)
        ax.plot(X, y, color="tab:blue", lw=1.5)
    plot = Plot(draw)
    assert_points(plot, markers(plot, "tab:blue"), X, y, 1.0)


def test_overlapping_markers_are_separated():
    x, y = np.array([2, 2.17, 5, 7, 7.1]), np.array([5, 5, 5, 5, 5.25])
    plot = Plot(lambda ax: scatter(ax, x, y, "o", "tab:blue", 9))
    assert_points(plot, markers(plot, "tab:blue"), x, y, 2.0)


@pytest.mark.parametrize("quality", [50, 80])
def test_jpeg_images(quality):
    """論文の図に多い JPEG は、線の周りの色がにじむ。"""
    from digitizer.images import decode, to_array
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage
    x = np.linspace(0, 10, 400)
    y = 5 + 3 * np.sin(x)

    def draw(ax):
        ax.plot(x, y, color="tab:blue", lw=1.5)
        scatter(ax, X, 1 + 0.1 * X, "o", "tab:red", 7)
    plot = Plot(draw)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    height, width = plot.rgb.shape[:2]
    QImage(plot.rgb.tobytes(), width, height, 3 * width, QImage.Format.Format_RGB888).save(buffer, "JPG", quality)
    plot.rgb = to_array(decode(bytes(data))[0])
    found = trace(plot, "tab:blue", 30)
    assert len(found) > 440 and np.abs(found[:, 1] - (5 + 3 * np.sin(found[:, 0]))).max() < 1.5 * 10 / 308
    assert_points(plot, markers(plot, "tab:red", 30), X, 1 + 0.1 * X)


def test_dashed_line_and_grid():
    x = np.linspace(0, 10, 400)

    def draw(ax):
        ax.plot(x, 5 + 3 * np.sin(x), "--", color="tab:green", lw=1.5)
        ax.grid(True)
    plot = Plot(draw)
    found = trace(plot, "tab:green", 30)
    assert 200 < len(found) < 440
    # 切れ端の列は線の一部しか塗られないので、急な所では縦の差が大きく出る。線からの距離で測る
    curve = np.linspace(0, 10, 5000)
    curve = plot.to_pixel(curve, 5 + 3 * np.sin(curve))
    far = np.hypot(*(plot.to_pixel(*found.T)[:, None] - curve[None]).transpose(2, 0, 1)).min(axis=1)
    assert far.max() < 1.0
