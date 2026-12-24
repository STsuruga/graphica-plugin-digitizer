"""README の画面写真を、合成した図から作る: python scripts/screenshot.py [出力先のフォルダ]"""
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import numpy as np  # noqa: E402
from digitizer.window import DigitizerWindow  # noqa: E402
from figures import Plot  # noqa: E402
from graphica.gui import theme  # noqa: E402  (画面写真のためだけに、本体のテーマを当てる)
from graphica.plugin.testing import FakePluginContext  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def draw(ax):
    t = np.linspace(0, 10, 500)
    ax.plot(t, 8 * (1 - np.exp(-t / 2.2)), color="tab:blue", lw=1.8, label="Model")
    x = np.linspace(0.6, 9.4, 12)
    noise = np.array([0.2, -0.15, 0.1, 0.25, -0.2, 0.05, -0.1, 0.2, -0.05, 0.1, -0.2, 0.1])
    ax.scatter(x, 5.5 * (1 - np.exp(-x / 3)) + noise, s=45, color="tab:red", label="Sample A")
    ax.set(xlabel="Time (h)", ylabel="Uptake (mmol/g)")
    ax.legend(loc="upper left")


def main():
    out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs"
    app = QApplication([])
    folder = tempfile.mkdtemp()
    plot = Plot(draw, size=(7, 5), dpi=130)
    image = pathlib.Path(folder) / "Fig2.png"
    image.write_bytes(plot.png())
    for dark in (False, True):
        theme.apply_theme(app, dark)
        window = DigitizerWindow(FakePluginContext(data_dir=folder))
        window._placed = True
        window.resize(1240, 800)
        window.open()
        window.open_files([str(image)])
        editor, canvas = window.editor, window.canvas

        def shoot(name, at):
            QTest.qWait(80)
            canvas._hover(canvas.to_screen(at))
            QTest.qWait(80)
            window.grab().save(str(out / f"{name}{'-dark' if dark else ''}.png"))
        spots = plot.to_pixel([0, 10, 10, 10], [0, 0, 0, 8])
        for key, spot, text in zip(("x1", "x2", "y1", "y2"), spots, ("0", "10", "0", "8")):
            editor.axis_key = key
            editor.place_axis_point(*spot)
            editor.set_text(key, text)
        editor.change(names=("Time (h)", "Uptake (mmol/g)"))
        shoot("calibrate", spots[1])
        editor.set_mode("auto")
        editor.pick_at(*plot.to_pixel(5, 8 * (1 - np.exp(-5 / 2.2)))[0])
        shoot("auto-line", plot.to_pixel(4, 6.7)[0])
        editor.take_preview("new")
        editor.set_auto(kind="Scatter")
        editor.pick_at(*plot.to_pixel(0.6, 5.5 * (1 - np.exp(-0.2)) + 0.2)[0])
        editor.exclude((*plot.to_pixel(0.1, 9.9)[0], *plot.to_pixel(2.3, 8.6)[0]))
        shoot("auto", plot.to_pixel(5.4, 4.6)[0])
        editor.take_preview("new")
        editor.set_mode("points")
        editor.set_selection({5})
        shoot("points", editor.f.series["points"][5])
        window.close()


if __name__ == "__main__":
    main()
