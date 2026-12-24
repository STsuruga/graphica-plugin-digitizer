"""matplotlib で、答えの分かっている図の画像を作る。"""
import io

import matplotlib
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

matplotlib.rcParams["axes.unicode_minus"] = False


class Plot:
    """draw(ax) で描いた図。rgb は画像、to_pixel は図の座標から画像の位置。"""

    def __init__(self, draw, size=(6, 4), dpi=100, xlim=(0, 10), ylim=(0, 10), scales=("linear", "linear")):
        figure = Figure(figsize=size, dpi=dpi)
        canvas = FigureCanvasAgg(figure)
        self.ax = figure.add_subplot()
        draw(self.ax)
        self.ax.set(xscale=scales[0], yscale=scales[1], xlim=xlim, ylim=ylim)
        canvas.draw()
        self.rgb = np.asarray(canvas.buffer_rgba())[..., :3].copy()
        self.figure = figure

    def to_pixel(self, x, y):
        points = self.ax.transData.transform(np.column_stack([np.atleast_1d(x), np.atleast_1d(y)]))
        return np.column_stack([points[:, 0], self.rgb.shape[0] - points[:, 1]])

    def corners(self):
        """較正の4点: 軸の両端。(points, values)"""
        (x1, x2), (y1, y2) = self.ax.get_xlim(), self.ax.get_ylim()
        spots = {"x1": (x1, y1), "x2": (x2, y1), "y1": (x1, y1), "y2": (x1, y2)}
        points = {k: tuple(self.to_pixel(*v)[0]) for k, v in spots.items()}
        return points, {"x1": x1, "x2": x2, "y1": y1, "y2": y2}

    def png(self):
        buffer = io.BytesIO()
        self.figure.savefig(buffer, format="png", dpi=self.figure.dpi)
        return buffer.getvalue()


def rgb_of(name):
    return tuple(round(255 * c) for c in matplotlib.colors.to_rgb(name))
