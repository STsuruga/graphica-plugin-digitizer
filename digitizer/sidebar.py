"""右の欄: 拡大鏡と、モードごとの設定。"""
from graphica.plugin import ui
from PySide6.QtCore import QEvent, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QScrollArea, QSizePolicy, QSlider, QSpinBox,
                               QVBoxLayout, QWidget)

from .buttons import IconButton, SegmentedChoice
from .calibrate import KEYS, LINEAR, LOG, format_value, tilt_degrees
from .canvas import Magnifier
from .editor import MODES, hex_color
from .extract import find_frame
from .figure import LINE, SCATTER

WIDTH = 300
KINDS = (LINE, SCATTER)
TILT_TO_MENTION = 0.4       # 傾きがこれ(度)より大きければ、傾いた図かもしれないと知らせる


class Text(QLabel):
    """色をテーマに合わせる文字。role は theme_color の名前。"""

    def __init__(self, text="", role="text_secondary", size=None, bold=False):
        super().__init__(text)
        self._role, self._style = role, None
        self._extra = (f" font-size: {size}px;" if size else "") + (" font-weight: 600;" if bold else "")
        self.setWordWrap(True)
        self._apply()

    def set_role(self, role):
        self._role = role
        self._apply()

    def _apply(self):
        style = f"QLabel {{ color: {ui.theme_color(self._role)};{self._extra} background: transparent; }}"
        if style != self._style:
            self._style = style         # setStyleSheet も changeEvent を呼ぶので、先に覚える
            self.setStyleSheet(style)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self._apply()


def swatch(color, size=16):
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(color))
    painter.setPen(QColor(ui.theme_color("border_strong")))
    painter.drawRoundedRect(1, 1, size - 2, size - 2, 4, 4)
    painter.end()
    return pixmap


def _page():
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(14, 10, 14, 12)
    layout.setSpacing(8)
    return page, layout


def _fill(widget, text):
    """打っている途中の欄は書き換えない。"""
    if widget.text() != text and not widget.hasFocus():
        widget.setText(text)


class CalibrationPage(QWidget):
    next_point = Signal()           # Enter で、画像に戻って次の点へ

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        page, layout = _page()
        self.names, self.scales, self.pick, self.values = {}, {}, {}, {}
        for k, axis in enumerate("xy"):
            grid = QGridLayout()
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(6)
            grid.setColumnStretch(1, 1)
            grid.addWidget(Text(f"{axis.upper()} 軸", "text_primary", bold=True), 0, 0)
            scale = SegmentedChoice(["線形", "対数"])
            scale.chosen.connect(lambda index, k=k: self._set_scale(k, index))
            grid.addWidget(scale, 0, 1, Qt.AlignmentFlag.AlignRight)
            name = QLineEdit()
            name.setPlaceholderText(axis.upper())
            name.setToolTip("データセットの列の名前になります")
            name.setAccessibleName(f"{axis.upper()} 軸の名前")
            name.textEdited.connect(lambda text, k=k: self._set_name(k, text))
            grid.addWidget(Text("名前"), 1, 0)
            grid.addWidget(name, 1, 1)
            self.scales[axis], self.names[axis] = scale, name
            for n in (1, 2):
                key = f"{axis}{n}"
                button = IconButton(key.upper(), "pointer", lambda key=key: editor.select_axis_point(key),
                                    tool_tip="押してから、画像の上の目盛りをクリックします")
                value = QLineEdit()
                value.setPlaceholderText("その目盛りの値")
                value.setAccessibleName(f"{key.upper()} の値")
                value.textEdited.connect(lambda text, key=key: editor.set_text(key, text))
                value.returnPressed.connect(self.next_point)
                grid.addWidget(button, n + 1, 0)
                grid.addWidget(value, n + 1, 1)
                self.pick[key], self.values[key] = button, value
            layout.addLayout(grid)
            layout.addSpacing(8)
        self.tilted = ui.make_switch(QCheckBox("傾いた図として読む"))
        self.tilted.toggled.connect(lambda on: editor.change(tilted=on))
        self.tilted.setToolTip("スキャンした図など。X の2点は同じ横線の上、Y の2点は同じ縦線の上に置いてください。")
        layout.addWidget(self.tilted)
        self.tilt_note, self.status = Text(size=12), Text()
        layout.addWidget(self.tilt_note)
        layout.addWidget(self.status)
        layout.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(page)

    def _set_scale(self, k, index):
        scales = list(self.editor.f.state["scales"])
        scales[k] = (LINEAR, LOG)[index]
        self.editor.change(scales=tuple(scales))

    def _set_name(self, k, text):
        names = list(self.editor.f.state["names"])
        names[k] = text
        self.editor.change(f"name-{k}", names=tuple(names))

    def focus_value(self, key):
        self.values[key].setFocus()
        self.values[key].selectAll()

    def refresh(self):
        editor, state = self.editor, self.editor.f.state
        for k, axis in enumerate("xy"):
            self.scales[axis].set_index(int(state["scales"][k] == LOG))
            _fill(self.names[axis], state["names"][k])
        for key in KEYS:
            self.pick[key].set_on(key == editor.axis_key)
            _fill(self.values[key], state["texts"][key])
        with QSignalBlocker(self.tilted):
            self.tilted.setChecked(state["tilted"])
        self.tilt_note.setText(self._tilt_text(state))
        calibration, problem = editor.calibration()
        self.status.set_role("text_primary" if calibration else "text_secondary")
        if calibration:
            x, y = calibration.step_at((editor.image.width() / 2, editor.image.height() / 2))
            self.status.setText(f"較正できました。\n1 画素の幅: X {x:.2g}、Y {y:.2g}(画像の中央)")
        else:
            self.status.setText(problem)

    @staticmethod
    def _tilt_text(state):
        tilt = tilt_degrees(state["points"])
        if tilt is None:
            return ""
        if state["tilted"]:
            return f"傾き {tilt:+.1f}° を直して読みます。"
        if TILT_TO_MENTION < abs(tilt) < 20:
            return f"4点が {tilt:+.1f}° 傾いています。図が傾いているなら、オンにしてください。"
        return ""


class SeriesBox(QWidget):
    """系列の一覧。チェックはグラフに送るかどうか。"""

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 0)
        layout.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(Text("系列", "text_primary", bold=True))
        head.addStretch(1)
        self.add = IconButton("", "plus", editor.add_series, tool_tip="系列を足す")
        self.add.setAccessibleName("系列を足す")
        self.remove = IconButton("", "trash", lambda: editor.remove_series(editor.f.state["current"]),
                                 tool_tip="この系列を消す")
        self.remove.setAccessibleName("この系列を消す")
        head.addWidget(self.add)
        head.addWidget(self.remove)
        layout.addLayout(head)
        self.list = QListWidget()
        self.list.setFixedHeight(112)
        self.list.setIconSize(QSize(16, 16))
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                  | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.list.setToolTip("チェックした系列をグラフに送ります。ダブルクリックか F2 で名前を変えます。")
        self.list.currentRowChanged.connect(self._row)
        self.list.itemChanged.connect(self._item)
        layout.addWidget(self.list)

    def _row(self, row):
        if row >= 0:
            self.editor.select_series(row)

    def _item(self, item):
        name = item.text().strip()
        row = self.list.row(item)
        series = self.editor.f.state["series"][row]
        self.editor.set_series(row, name=name or series["name"],
                               send=item.checkState() == Qt.CheckState.Checked)
        self.refresh()

    def refresh(self):
        state = self.editor.f.state
        with QSignalBlocker(self.list):
            while self.list.count() > len(state["series"]):
                self.list.takeItem(self.list.count() - 1)
            for k, series in enumerate(state["series"]):
                if k == self.list.count():
                    item = QListWidgetItem()
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsUserCheckable)
                    self.list.addItem(item)
                item = self.list.item(k)
                if item.text() != series["name"]:
                    item.setText(series["name"])
                item.setToolTip(f"{len(series['points'])} 点")
                item.setCheckState(Qt.CheckState.Checked if series["send"] else Qt.CheckState.Unchecked)
                if item.data(Qt.ItemDataRole.UserRole) != series["color"]:
                    item.setData(Qt.ItemDataRole.UserRole, series["color"])
                    item.setIcon(QIcon(swatch(series["color"])))
            self.list.setCurrentRow(state["current"])


class PointsPage(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        page, layout = _page()
        row = QHBoxLayout()
        self.kind = SegmentedChoice(["線", "マーカー"], ["wave-sine", "chart-dots"])
        self.kind.setToolTip("グラフに送ったときの描き方")
        self.kind.chosen.connect(lambda k: editor.set_series(kind=KINDS[k]))
        row.addWidget(self.kind)
        row.addStretch(1)
        self.color = IconButton("色", "color-swatch", self._choose_color, tool_tip="グラフに送ったときの色")
        row.addWidget(self.color)
        layout.addLayout(row)
        self.sort = ui.make_switch(QCheckBox("送るとき X の小さい順に並べる"))
        self.sort.setToolTip("往復する曲線(CV やヒステリシスなど)ではオフにすると、置いた順のまま送ります。")
        self.sort.toggled.connect(lambda on: editor.set_series(sort=on))
        layout.addWidget(self.sort)
        self.info = Text()
        layout.addWidget(self.info)
        self.delete = IconButton("選んだ点を消す", "trash", editor.remove_selected, tool_tip="Delete")
        layout.addWidget(self.delete, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(page)

    def _choose_color(self):
        color = QColorDialog.getColor(QColor(self.editor.f.series["color"]), self.window(), "系列の色")
        if color.isValid():
            self.editor.set_series(color=color.name())

    def refresh(self):
        editor, series = self.editor, self.editor.f.series
        self.kind.set_index(KINDS.index(series["kind"]))
        with QSignalBlocker(self.sort):
            self.sort.setChecked(series["sort"])
        self.delete.setEnabled(bool(editor.selection))
        text = f"{len(series['points'])} 点"
        if len(editor.selection) == 1:
            text += f"\n選んだ点: {position_text(editor, series['points'][next(iter(editor.selection))])}"
        elif editor.selection:
            text += f"(うち {len(editor.selection)} 点を選択中)"
        self.info.setText(text)


class AutoPage(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        page, layout = _page()
        self.kind = SegmentedChoice(["線", "マーカー"], ["wave-sine", "chart-dots"], stretch=True)
        self.kind.chosen.connect(lambda k: editor.set_auto(now=True, kind=KINDS[k]))
        layout.addWidget(self.kind)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        self.swatch, self.color_text = QLabel(), Text()
        self.swatch.setFixedSize(20, 20)
        color = QHBoxLayout()
        color.addWidget(self.swatch)
        color.addWidget(self.color_text, 1)
        grid.addWidget(Text("色"), 0, 0)
        grid.addLayout(color, 0, 1)
        self.tolerance, self.tolerance_text = QSlider(Qt.Orientation.Horizontal), Text()
        self.tolerance.setRange(2, 80)
        self.tolerance.setAccessibleName("色の許容幅")
        self.tolerance.setToolTip("大きくすると、選んだ色から離れた色も拾います。")
        self.tolerance.valueChanged.connect(lambda v: editor.set_auto(tolerance=v))
        self.tolerance_text.setFixedWidth(22)
        row = QHBoxLayout()
        row.addWidget(self.tolerance)
        row.addWidget(self.tolerance_text)
        grid.addWidget(Text("許容幅"), 1, 0)
        grid.addLayout(row, 1, 1)
        self.step = QSpinBox()
        self.step.setRange(1, 200)
        self.step.setSuffix(" 画素ごと")
        self.step.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.step.valueChanged.connect(lambda v: editor.set_auto(step=v))
        self.step_label = Text("間隔")
        grid.addWidget(self.step_label, 2, 0)
        grid.addWidget(self.step, 2, 1)
        layout.addLayout(grid)
        layout.addWidget(Text("範囲: ドラッグで決め、Shift+ドラッグで凡例などを除く"))
        row = QHBoxLayout()
        row.addWidget(IconButton("枠の内側", "select-all", self._frame, tool_tip="グラフの枠を探して、その内側にします"))
        row.addWidget(IconButton("図全体", "arrows-maximize", lambda: editor.set_region(
            (0, 0, editor.image.width(), editor.image.height()))))
        row.addStretch(1)
        layout.addLayout(row)
        self.result = Text()
        layout.addWidget(self.result)
        self.take = IconButton("", "plus", lambda: editor.take_preview("new"))
        self.take.set_on(True)
        self.take.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.take)
        row = QHBoxLayout()
        self.replace = IconButton("置き換える", "arrow-back-up", lambda: editor.take_preview("replace"),
                                  tool_tip="いまの系列の点を、拾った点に置き換えます")
        self.append = IconButton("足す", "plus", lambda: editor.take_preview("add"),
                                 tool_tip="いまの系列に、拾った点を足します")
        self.existing = QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(Text("いまの系列に"))
        row.addWidget(self.replace)
        row.addWidget(self.append)
        self.existing.setLayout(row)
        layout.addWidget(self.existing)
        layout.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(page)

    def _frame(self):
        frame = find_frame(self.editor.rgb)
        if frame is None:
            self.editor.notice.emit("グラフの枠が見つかりません。画像の上をドラッグして範囲を決めてください。")
        else:
            self.editor.set_region(frame)

    def refresh(self):
        editor, auto = self.editor, self.editor.f.auto
        line = auto["kind"] == LINE
        self.kind.set_index(KINDS.index(auto["kind"]))
        color = auto["color"]
        self.swatch.setVisible(color is not None)
        if color is not None:
            self.swatch.setPixmap(swatch(hex_color(color), 20))
        self.color_text.setText(hex_color(color) if color is not None else "画像の線かマーカーをクリック")
        for widget, value in ((self.tolerance, auto["tolerance"]), (self.step, auto["step"])):
            with QSignalBlocker(widget):
                widget.setValue(value)
        self.tolerance_text.setText(str(auto["tolerance"]))
        self.step.setVisible(line)
        self.step_label.setVisible(line)
        preview = editor.preview
        count = 0 if preview is None else len(preview.points)
        if preview is None:
            self.result.setText("")
        elif not count:
            self.result.setText("見つかりません。許容幅か範囲を変えてください。")
        elif line:
            self.result.setText(f"{count} 点を拾いました。")
        else:
            self.result.setText(f"{count} 個を見つけました(大きさは約 {preview.diameter:.0f} 画素)。"
                                "凡例の印が混ざっていないか確かめてください。")
        filled = bool(editor.f.series["points"])
        self.take.setText("新しい系列にする" if filled else "系列に入れる")
        self.take.setEnabled(count > 0)
        self.existing.setVisible(filled)
        self.replace.setEnabled(count > 0)
        self.append.setEnabled(count > 0)


def position_text(editor, point):
    calibration, _problem = editor.calibration()
    if calibration is None:
        return f"({point[0]:.1f}, {point[1]:.1f}) 画素"
    (x, y), (dx, dy) = calibration.to_data([point])[0], calibration.step_at(point)
    return f"X = {format_value(x, dx)}、Y = {format_value(y, dy)}"


class SideBar(QWidget):
    def __init__(self, editor, canvas):
        super().__init__()
        self.editor = editor
        self.setFixedWidth(WIDTH)
        self.magnifier = Magnifier(editor, canvas)
        self.calibrate, self.points, self.auto = CalibrationPage(editor), PointsPage(editor), AutoPage(editor)
        self.series = SeriesBox(editor)
        self.pages = dict(zip(MODES, (self.calibrate, self.points, self.auto)))
        body = QWidget()
        body.setObjectName("digitizerPage")
        inner = QVBoxLayout(body)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(0)
        for widget in (self.series, *self.pages.values()):
            inner.addWidget(widget)
        inner.addStretch(1)
        scroll = QScrollArea()
        scroll.setObjectName("digitizerPage")
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.magnifier)
        layout.addWidget(scroll, 1)

    def refresh(self):
        mode = self.editor.mode
        self.series.setVisible(mode != "calibrate")
        self.series.refresh()
        for name, page in self.pages.items():
            page.setVisible(name == mode)
        self.pages[mode].refresh()
