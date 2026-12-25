"""開いている図、モード、選択、自動抽出の途中の結果。画面の部品はこれだけを見る。"""
import binascii
from collections import namedtuple

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from .calibrate import KEYS, CalibrationError
from .extract import (background_color, clip_region, color_distance, find_frame, find_markers, ink_depth, pick_color,
                      trace_line)
from .figure import FORMAT, LINE, SCATTER, Figure
from .images import ImageError, decode, to_array

MODES = ("calibrate", "points", "auto")
PREVIEW_DELAY_MS = 40
Preview = namedtuple("Preview", "points mask origin diameter")


def hex_color(rgb):
    return "#{:02x}{:02x}{:02x}".format(*rgb)


class Editor(QObject):
    changed = Signal()              # 何かが変わった(画面を描き直す)
    figure_changed = Signal()       # 見ている図が替わった
    notice = Signal(str)

    def __init__(self, next_color, parent=None):
        super().__init__(parent)
        self._next_color = next_color       # 使った色の一覧を渡すと、次の系列の色を返す
        self.figures, self.current, self.mode = [], -1, MODES[0]
        self.selection = set()              # いまの系列の点の番号
        self.axis_key = None                # 較正で、次にクリックする(選んでいる)点
        self.image = self.rgb = None        # いまの図の QImage と配列
        self.preview = None
        self.revision = 0                   # 保存する中身が変わるたびに増える
        self._distance = self._distance_key = None
        self._timer = QTimer(self, singleShot=True, interval=PREVIEW_DELAY_MS)
        self._timer.timeout.connect(self.update_preview)

    @property
    def f(self):
        return self.figures[self.current] if 0 <= self.current < len(self.figures) else None

    def touch(self):
        self.revision += 1
        self.changed.emit()

    # ---------------------------------------------------------------- 図
    def add_figure(self, name, data, source=""):
        names = {f.name for f in self.figures}
        unique = name if name not in names else next(
            t for n in range(2, len(names) + 3) if (t := f"{name} ({n})") not in names)
        self.figures.append(Figure(unique, data, source, self._next_color([])))
        self.revision += 1
        self.mode = MODES[0]
        self.select_figure(len(self.figures) - 1)

    def select_figure(self, index):
        self.current = index
        self.image = self.rgb = self.preview = self._distance = self._distance_key = None
        self.selection = set()
        if self.f is not None:
            self.image = decode(self.f.image)[0]
            self.rgb = to_array(self.image)
            self.axis_key = self._first_missing()
        self.figure_changed.emit()
        self.changed.emit()
        self._refresh_preview()

    def remove_figure(self, index):
        del self.figures[index]
        self.revision += 1
        self.select_figure(min(self.current, len(self.figures) - 1))

    def set_mode(self, mode):
        self.mode, self.selection = mode, set()
        if self.f is not None:
            self.f.end_group()
            if mode == "auto" and self.f.auto["region"] is None:
                self.f.auto["region"] = find_frame(self.rgb)
        self.changed.emit()
        self._refresh_preview()

    # ---------------------------------------------------------------- 元に戻す
    def undo(self):
        if self.f is not None and self.f.can_undo:
            self.f.undo()
            self._after_history()

    def redo(self):
        if self.f is not None and self.f.can_redo:
            self.f.redo()
            self._after_history()

    def _after_history(self):
        self.selection = set()
        self.axis_key = self._first_missing() or self.axis_key      # 戻して消えた点から置き直せるように
        self.touch()

    # ---------------------------------------------------------------- 較正
    def _first_missing(self):
        return next((k for k in KEYS if self.f.state["points"][k] is None), None)

    def place_axis_point(self, x, y):
        """選んでいる点を (x, y) に置き、まだ置いていない次の点へ進む。置いた点の名前を返す。"""
        key = self.axis_key
        if key is None:
            return None
        self.f.set_axis_point(key, (x, y))
        self.axis_key = self._first_missing() or key
        self.touch()
        return key

    def move_axis_point(self, key, x, y, tag):
        self.axis_key = key
        self.f.set_axis_point(key, (x, y), tag)
        self.touch()

    def select_axis_point(self, key):
        self.axis_key = key
        self.changed.emit()

    def change(self, tag=None, **values):
        if self.f.change(tag, **values):
            self.touch()

    def set_text(self, key, text):
        if self.f.set_text(key, text):
            self.touch()

    def calibration(self):
        """(換算, できないときの理由)"""
        try:
            return self.f.calibration(), ""
        except CalibrationError as e:
            return None, str(e)

    # ---------------------------------------------------------------- 系列と点
    def select_series(self, index):
        if index != self.f.state["current"]:
            # どの系列を見ているかは、元に戻す操作に入れない
            self.f.state = {**self.f.state, "current": index}
            self.selection = set()
            self.f.end_group()
            self.changed.emit()

    def add_series(self):
        self.f.add_series(self._next_color([s["color"] for s in self.f.state["series"]]))
        self.selection = set()
        self.touch()

    def remove_series(self, index):
        self.f.remove_series(index)
        self.selection = set()
        self.touch()

    def set_series(self, index=None, tag=None, **values):
        if self.f.set_series(index, tag, **values):
            self.touch()

    def add_point(self, x, y):
        self.f.add_point((x, y))
        self.selection = {len(self.f.series["points"]) - 1}
        self.touch()

    def set_selection(self, indices):
        self.selection = set(indices)
        self.f.end_group()
        self.changed.emit()

    def remove_selected(self):
        if self.f is not None and self.mode == "points" and self.selection:
            self.f.remove_points(self.selection)
            self.selection = set()
            self.touch()

    def select_all(self):
        if self.f is not None and self.mode == "points":
            self.set_selection(range(len(self.f.series["points"])))

    def nudge(self, dx, dy):
        """矢印キー。較正の点か、選んでいる点を動かす。動いたら True。"""
        if self.f is None:
            return False
        point = self.f.state["points"].get(self.axis_key) if self.mode == "calibrate" else None
        if point is not None:
            self.move_axis_point(self.axis_key, point[0] + dx, point[1] + dy, f"nudge-{self.axis_key}")
        elif self.mode == "points" and self.selection:
            self.f.move_points(self.selection, dx, dy, "nudge")
            self.touch()
        else:
            return False
        return True

    # ---------------------------------------------------------------- 自動抽出
    def set_auto(self, now=False, **values):
        self.f.auto.update(values)
        self.revision += 1
        if now:
            self.update_preview()
        else:
            self._refresh_preview()
            self.changed.emit()

    def set_region(self, region):
        """範囲を決め直す。除いた範囲は、前の範囲に合わせたものなので消す。"""
        self.set_auto(now=True, region=region, exclude=())

    def exclude(self, box):
        self.set_auto(now=True, exclude=(*self.f.auto["exclude"], box))

    def pick_at(self, x, y):
        """画像の (x, y) の色を選ぶ。背景を選んだら断る。"""
        color = pick_color(self.rgb, x, y)
        background = background_color(self.rgb)
        if color_distance(np.array(color, np.uint8), background) < 5:
            self.notice.emit("背景の色です。線かマーカーの上をクリックしてください。")
            return
        self.set_auto(now=True, color=color, at=(float(x), float(y)))

    def _refresh_preview(self):
        if self.mode == "auto" and self.f is not None and self.f.auto["color"] is not None:
            self._timer.start()
        else:
            self._timer.stop()
            self.preview = None

    def update_preview(self):
        self._timer.stop()
        self.preview = None
        f = self.f
        if f is not None and self.mode == "auto" and f.auto["color"] is not None:
            left, top, right, bottom = clip_region(f.auto["region"], self.rgb.shape)
            key = (self.current, tuple(f.auto["color"]), left, top, right, bottom)
            if key != self._distance_key:       # 許容幅だけを変えたときは、色の差を計算し直さない
                self._distance = color_distance(self.rgb[top:bottom, left:right], f.auto["color"])
                self._distance_key = key
            tolerance = f.auto["tolerance"]
            mask = self._distance <= tolerance
            for box in f.auto["exclude"]:
                a, b, c, d = clip_region(box, self.rgb.shape)
                mask[max(b - top, 0):max(d - top, 0), max(a - left, 0):max(c - left, 0)] = False
            if f.auto["kind"] == LINE:
                ink = ink_depth(self.rgb[top:bottom, left:right], mask, background_color(self.rgb))
                points = trace_line(mask, self._distance, tolerance, (left, top), f.auto["step"], ink, f.auto["at"])
                self.preview = Preview(points, mask, (left, top), 0)
            else:
                found = find_markers(mask, (left, top))
                self.preview = Preview(found.points, mask, (left, top), found.diameter)
        self.changed.emit()

    def take_preview(self, into):
        """拾った点を系列に入れる。into は "new" / "replace" / "add"。空の系列には、どれでもそのまま入れる。"""
        self.update_preview()
        if self.preview is None or not len(self.preview.points):
            return
        f = self.f
        points = tuple(map(tuple, self.preview.points.tolist()))
        color = hex_color(f.auto["color"])
        kind = LINE if f.auto["kind"] == LINE else SCATTER
        if not f.series["points"]:
            f.set_series(points=points, color=color, kind=kind)
        elif into == "new":
            f.add_series(color, kind, points)
        elif into == "replace":
            f.set_series(points=points, kind=kind)
        else:
            f.set_series(points=f.series["points"] + points)
        f.auto["color"] = f.auto["at"] = self.preview = None
        self.notice.emit(f"{len(points)} 点を「{f.series['name']}」に入れました")
        self.touch()

    # ---------------------------------------------------------------- 保存
    def to_dict(self):
        if not self.figures:
            return None
        return {"format": FORMAT, "current": self.current, "figures": [f.to_dict() for f in self.figures]}

    def load_dict(self, data):
        """プロジェクトに入っていたデータに入れ替える。読めなかった図の名前を返す。"""
        self.figures, failed = [], []
        data = data if isinstance(data, dict) else {}
        for one in data.get("figures") or ():
            try:
                figure = Figure.from_dict(one)
                decode(figure.image)
            except (KeyError, TypeError, ValueError, AttributeError, binascii.Error, ImageError):
                failed.append(str(one.get("name") or "名前の無い図") if isinstance(one, dict) else "名前の無い図")
                continue
            self.figures.append(figure)
        current = data.get("current")
        current = current if isinstance(current, int) else 0
        self.mode = MODES[0]
        self.select_figure(min(max(current, 0), len(self.figures) - 1))
        if self.f is not None and self.calibration()[0] is not None:
            self.set_mode("points")
        self.revision += 1
        return failed
