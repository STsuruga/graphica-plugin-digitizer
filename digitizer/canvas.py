"""図の画像を見せて、較正の点と読み取りの点を置く所と、拡大鏡。"""
import numpy as np
from graphica.plugin import ui
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSizePolicy, QWidget

from .buttons import load_icon, mix
from .datasets import contrast_color

AXIS_COLORS = {"x": "#d6336c", "y": "#1c6fd6"}
GRAB = 9                # つかめる近さ(画面の画素)
DRAG_START = 4          # これより動いたらドラッグ
MANY_POINTS = 200       # これより多い系列は、小さい点で描く
ZOOM_LIMITS = (0.05, 60.0)
KEYS_TO_STEP = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}


class ImageCanvas(QWidget):
    hovered = Signal(object)        # 画像の上の位置 (x, y)。外に出たら None
    axis_placed = Signal(str)       # 較正の点を新しく置いた

    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.editor = editor
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(300, 240)
        self.scale, self.origin = 1.0, QPointF(0, 0)    # 画面の位置 = origin + scale × 画像の位置
        self._fitted = True
        self._pixmap = self._layer = self._layer_key = None
        self._press = self._drag = None
        self._space = False
        self._drags = 0
        self.at = None
        editor.figure_changed.connect(self._new_figure)
        editor.changed.connect(self._refresh)

    # ---------------------------------------------------------------- 見える範囲
    def _new_figure(self):
        image = self.editor.image
        self._pixmap = QPixmap.fromImage(image) if image is not None else None
        self._layer_key, self.at = None, None
        self.cancel()
        self.fit()

    def _refresh(self):
        self.setCursor(Qt.CursorShape.CrossCursor if self.editor.f is not None else Qt.CursorShape.ArrowCursor)
        self.update()

    def fit(self):
        if self._pixmap is None:
            return
        width, height = self._pixmap.width(), self._pixmap.height()
        self.scale = float(np.clip(min((self.width() - 24) / width, (self.height() - 24) / height), *ZOOM_LIMITS))
        self.origin = QPointF((self.width() - width * self.scale) / 2, (self.height() - height * self.scale) / 2)
        self._fitted = True
        self.update()

    def zoom(self, factor, around=None):
        if self._pixmap is None:
            return
        around = around or QPointF(self.width() / 2, self.height() / 2)
        scale = float(np.clip(self.scale * factor, *ZOOM_LIMITS))
        self.origin = around - (around - self.origin) * (scale / self.scale)
        self.scale, self._fitted = scale, False
        self._keep_in_sight()
        self.update()

    def _keep_in_sight(self):
        """画像が画面の外へ出てしまわないようにする。"""
        width, height = self._pixmap.width() * self.scale, self._pixmap.height() * self.scale
        self.origin = QPointF(min(max(self.origin.x(), 60 - width), self.width() - 60),
                              min(max(self.origin.y(), 60 - height), self.height() - 60))

    def to_image(self, position):
        p = (QPointF(position) - self.origin) / self.scale
        return p.x(), p.y()

    def to_screen(self, point):
        return self.origin + QPointF(*point) * self.scale

    def _inside(self, point):
        return self._pixmap is not None and 0 <= point[0] <= self._pixmap.width() \
            and 0 <= point[1] <= self._pixmap.height()

    def _clamped(self, point):
        return min(max(point[0], 0), self._pixmap.width()), min(max(point[1], 0), self._pixmap.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fitted:
            self.fit()

    # ---------------------------------------------------------------- 操作
    def _axis_hit(self, position):
        found = [(self._far(p, position), k) for k, p in self.editor.f.state["points"].items() if p is not None]
        near = [(d, k != self.editor.axis_key, k) for d, k in found if d <= GRAB]
        return min(near)[2] if near else None

    def _far(self, point, position):
        d = self.to_screen(point) - position
        return float(np.hypot(d.x(), d.y()))

    def _point_hit(self, position):
        points = self.editor.f.series["points"]
        if not points:
            return None
        at = np.array(self.to_image(position))
        far = np.hypot(*(np.array(points) - at).T) * self.scale
        k = int(far.argmin())
        return k if far[k] <= GRAB else None

    def mousePressEvent(self, event):
        if self._pixmap is None:
            return
        self.setFocus()
        self.cancel()
        self._press = event.position()
        self._drags += 1
        left = event.button() == Qt.MouseButton.LeftButton
        if not left or self._space:
            self._drag = ("pan", QPointF(self.origin), event.button())
            return
        editor = self.editor
        if editor.mode == "calibrate" and (key := self._axis_hit(event.position())):
            self._drag = ("axis", key, editor.f.state["points"][key])
            editor.select_axis_point(key)
        elif editor.mode == "points" and (k := self._point_hit(event.position())) is not None:
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                editor.set_selection(editor.selection ^ {k})
                self._press = None
                return
            if k not in editor.selection:
                editor.set_selection({k})
            self._drag = ("move", self.to_image(event.position()), None)
        else:
            self._drag = ("click", self.to_image(event.position()), None)

    def mouseMoveEvent(self, event):
        if self._pixmap is None:
            return
        self._hover(event.position())
        if self._drag is None or self._press is None:
            return
        moved = event.position() - self._press
        kind, start, extra = self._drag
        far = np.hypot(moved.x(), moved.y()) >= DRAG_START
        if kind == "pan" and (far or self.origin != start):
            self.origin, self._fitted = start + moved, False
            self._keep_in_sight()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif kind == "axis" and (far or self.editor.f.state["points"][start] != extra):
            x, y = self._clamped((extra[0] + moved.x() / self.scale, extra[1] + moved.y() / self.scale))
            self.editor.move_axis_point(start, x, y, f"drag-{self._drags}")
        elif kind == "move" and (far or extra):
            now = self.to_image(event.position())
            before = extra or start
            self.editor.f.move_points(self.editor.selection, now[0] - before[0], now[1] - before[1],
                                      f"drag-{self._drags}")
            self._drag = (kind, start, now)
            self.editor.touch()
        elif kind in ("click", "box") and far and self.editor.mode != "calibrate":
            self._drag = ("box", start, self._clamped(self.to_image(event.position())))
        self.update()

    def mouseReleaseEvent(self, event):
        if self._pixmap is None or self._drag is None:
            return
        kind, start, extra = self._drag
        moved = event.position() - self._press
        still = np.hypot(moved.x(), moved.y()) < DRAG_START
        self.cancel()
        editor = self.editor
        if kind == "pan" and still and extra == Qt.MouseButton.RightButton:
            self._menu(event)
        elif kind == "click" and self._inside(start):
            if editor.mode == "calibrate":
                if key := editor.place_axis_point(*start):
                    self.axis_placed.emit(key)
            elif editor.mode == "points":
                editor.add_point(*start)
            else:
                editor.pick_at(*start)
        elif kind == "box":
            left, right = sorted((self._clamped(start)[0], extra[0]))
            top, bottom = sorted((self._clamped(start)[1], extra[1]))
            if editor.mode == "points":
                inside = {k for k, (x, y) in enumerate(editor.f.series["points"])
                          if left <= x <= right and top <= y <= bottom}
                keep = editor.selection if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else set()
                editor.set_selection(inside | keep)
            elif right - left >= 3 and bottom - top >= 3:
                shift = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                (editor.exclude if shift else editor.set_region)((left, top, right, bottom))
        self._refresh()

    def _menu(self, event):
        editor = self.editor
        if editor.mode != "points":
            return
        k = self._point_hit(event.position())
        if k is not None and k not in editor.selection:
            editor.set_selection({k})
        if not editor.selection:
            return
        menu = QMenu(self)
        menu.addAction(load_icon("trash", ui.theme_color("text_secondary")),
                       f"選んだ点を消す({len(editor.selection)} 点)", editor.remove_selected)
        menu.exec(event.globalPosition().toPoint())
        menu.deleteLater()

    def cancel(self):
        self._press = self._drag = None
        self.update()

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120
        if steps:
            self.zoom(1.2 ** steps, event.position())
            self._hover(event.position())
        event.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            if not event.isAutoRepeat():
                self._space = True
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            return
        if event.key() in KEYS_TO_STEP and not event.modifiers() & ~(
                Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.KeypadModifier):
            size = 0.1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0
            dx, dy = KEYS_TO_STEP[event.key()]
            if self.editor.nudge(dx * size, dy * size):
                self._look_at_selection()
                return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space = False
            self._refresh()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        self._space = False
        super().focusOutEvent(event)

    def _look_at_selection(self):
        """矢印キーで動かしている点を、拡大鏡に出す。"""
        editor = self.editor
        if editor.mode == "calibrate":
            self._set_at(editor.f.state["points"][editor.axis_key])
        elif len(editor.selection) == 1:
            self._set_at(editor.f.series["points"][next(iter(editor.selection))])

    def _hover(self, position):
        point = self.to_image(position)
        self._set_at(point if self._inside(point) else None)

    def _set_at(self, point):
        self.at = point
        self.hovered.emit(point)

    def leaveEvent(self, event):
        self._set_at(None)
        super().leaveEvent(event)

    # ---------------------------------------------------------------- 描く
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(mix("text_secondary", "surface", 0.10)))
        if self._pixmap is None:
            return
        self._draw_image(painter)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        editor = self.editor
        if editor.mode == "auto":
            self._draw_preview(painter)
        else:
            self._draw_series(painter)
        self._draw_axis_points(painter)
        if self._drag is not None and self._drag[0] == "box":
            self._draw_box(painter, (*self._drag[1], *self._drag[2]))

    def _draw_image(self, painter):
        ratio = self.devicePixelRatioF()
        key = (self.scale, self.origin.x(), self.origin.y(), self.width(), self.height(), ratio)
        if key != self._layer_key:      # 点を動かしている間は、縮めた画像を使い回す
            layer = QPixmap(round(self.width() * ratio), round(self.height() * ratio))
            layer.setDevicePixelRatio(ratio)
            layer.fill(Qt.GlobalColor.transparent)
            inner = QPainter(layer)
            inner.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self.scale < 2)
            size = self._pixmap.size() * self.scale
            inner.drawPixmap(QRectF(self.origin.x(), self.origin.y(), size.width(), size.height()),
                             self._pixmap, QRectF(self._pixmap.rect()))
            inner.end()
            self._layer, self._layer_key = layer, key
        painter.drawPixmap(0, 0, self._layer)

    def _draw_series(self, painter):
        f = self.editor.f
        for k, series in enumerate(f.state["series"]):
            if k != f.state["current"]:
                draw_points(painter, series["points"], self.to_screen, contrast_color(series["color"]), faint=True)
        series, selected = f.series, self.editor.selection
        color = contrast_color(series["color"])
        draw_points(painter, series["points"], self.to_screen, color)
        painter.setPen(QPen(QColor("white"), 1.5))
        painter.setBrush(QColor(color))
        for k in selected:
            if k < len(series["points"]):
                painter.drawEllipse(self.to_screen(series["points"][k]), 5.5, 5.5)

    def _draw_preview(self, painter):
        f, preview = self.editor.f, self.editor.preview
        if preview is not None:
            color = contrast_color("#{:02x}{:02x}{:02x}".format(*f.auto["color"]))
            left, top = preview.origin
            area = QRectF(self.to_screen((left, top)),
                          self.to_screen((left + preview.mask.shape[1], top + preview.mask.shape[0])))
            painter.drawImage(area, _mask_image(preview, color))
            if f.auto["kind"] == "Line":
                draw_points(painter, preview.points, self.to_screen, color, dots=True)
            else:
                draw_points(painter, preview.points, self.to_screen, color)
        if f.auto["region"] is not None:
            self._draw_box(painter, f.auto["region"])
        for box in f.auto["exclude"]:
            rect = QRectF(self.to_screen(box[:2]), self.to_screen(box[2:]))
            painter.fillRect(rect, QColor(255, 255, 255, 150))
            painter.fillRect(rect, QBrush(QColor("#c92a2a"), Qt.BrushStyle.BDiagPattern))

    def _draw_box(self, painter, box):
        rect = QRectF(self.to_screen(box[:2]), self.to_screen(box[2:])).normalized()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for color, style in (("white", Qt.PenStyle.SolidLine), ("#1c6fd6", Qt.PenStyle.DashLine)):
            painter.setPen(QPen(QColor(color), 1.5, style))
            painter.drawRect(rect)

    def _draw_axis_points(self, painter):
        editor = self.editor
        active = editor.mode == "calibrate"
        painter.setOpacity(1.0 if active else 0.45)
        for key, point in editor.f.state["points"].items():
            if point is not None:
                at = self.to_screen(point)
                draw_cross(painter, at, AXIS_COLORS[key[0]], 9 if active else 6)
                if active:
                    self._draw_tag(painter, at, key, key == editor.axis_key)
        painter.setOpacity(1.0)

    def _draw_tag(self, painter, at, key, chosen):
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        box = QRectF(0, 0, painter.fontMetrics().horizontalAdvance("X2") + 12, painter.fontMetrics().height() + 4)
        box.moveCenter(at + (QPointF(0, 24) if key[0] == "x" else QPointF(-27, 0)))
        color = QColor(AXIS_COLORS[key[0]])
        painter.setPen(QPen(color, 1.5))
        painter.setBrush(color if chosen else QColor("white"))
        painter.drawRoundedRect(box, 5, 5)
        painter.setPen(QColor("white") if chosen else color)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, key.upper())


def _mask_image(preview, color):
    """拾った画素に色を付けた画像。"""
    c = QColor(color)
    pixels = np.where(preview.mask, np.uint32(120 << 24 | (c.red() * 120 // 255) << 16
                                              | (c.green() * 120 // 255) << 8 | c.blue() * 120 // 255), np.uint32(0))
    pixels = np.ascontiguousarray(pixels.astype(np.uint32))
    height, width = pixels.shape
    return QImage(pixels.data, width, height, 4 * width, QImage.Format.Format_ARGB32_Premultiplied).copy()


def draw_points(painter, points, to_screen, color, faint=False, dots=None):
    if len(points) == 0:
        return
    dots = len(points) > MANY_POINTS if dots is None else dots
    painter.save()
    if faint:
        painter.setOpacity(0.5)
    if dots:
        painter.setPen(QPen(QColor(color), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPoints([to_screen(p) for p in points])
    else:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for p in points:
            at = to_screen(p)
            painter.setPen(QPen(QColor("white"), 3.5))
            painter.drawEllipse(at, 4.5, 4.5)
            painter.setPen(QPen(QColor(color), 1.8))
            painter.drawEllipse(at, 4.5, 4.5)
    painter.restore()


def draw_cross(painter, at, color, size):
    for pen in (QPen(QColor("white"), 3.5), QPen(QColor(color), 1.5)):
        painter.setPen(pen)
        painter.drawLine(at - QPointF(size, 0), at + QPointF(size, 0))
        painter.drawLine(at - QPointF(0, size), at + QPointF(0, size))


class Magnifier(QWidget):
    """カーソルの周りを大きく見せる。"""
    ZOOM = 8

    def __init__(self, editor, canvas, parent=None):
        super().__init__(parent)
        self.editor, self.canvas = editor, canvas
        self.setFixedHeight(168)
        canvas.hovered.connect(lambda _p: self.update())
        editor.changed.connect(self.update)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(mix("text_secondary", "surface", 0.10)))
        at, image = self.canvas.at, self.editor.image
        center = QPointF(self.width() / 2, self.height() / 2)
        if at is None or image is None:
            painter.setPen(QColor(ui.theme_color("text_muted")))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "拡大鏡")
            return
        columns, rows = self.width() / self.ZOOM, self.height() / self.ZOOM
        source = QRect(int(at[0] - columns / 2) - 1, int(at[1] - rows / 2) - 1, int(columns) + 3, int(rows) + 3)

        def to_screen(point):
            return center + QPointF(point[0] - at[0], point[1] - at[1]) * self.ZOOM
        source = source.intersected(image.rect())
        painter.drawImage(QRectF(to_screen(source.topLeft().toTuple()), source.size() * self.ZOOM), image,
                          QRectF(source))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = self.editor.f
        if self.editor.mode == "calibrate":
            for key, point in f.state["points"].items():
                if point is not None:
                    draw_cross(painter, to_screen(point), AXIS_COLORS[key[0]], 12)
        elif self.editor.mode == "points":
            near = [p for p in f.series["points"]
                    if abs(p[0] - at[0]) < columns and abs(p[1] - at[1]) < rows]
            draw_points(painter, near, to_screen, contrast_color(f.series["color"]), dots=False)
        for pen in (QPen(QColor(255, 255, 255, 200), 3), QPen(QColor(0, 0, 0, 220), 1)):
            painter.setPen(pen)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):       # 中心は空けて、下の線を隠さない
                painter.drawLine(center + QPointF(dx, dy) * 5, center + QPointF(dx, dy) * 22)
