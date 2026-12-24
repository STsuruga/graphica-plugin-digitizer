"""デジタイズのウィンドウ。タブごとに1つ作り、閉じても中身は残す。"""
import os
import weakref

import shiboken6
from graphica.plugin import ui
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import QComboBox, QFileDialog, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from .buttons import IconButton, SegmentedChoice, mix
from .canvas import ImageCanvas
from .datasets import build_dataset, ready_series, updated_values
from .editor import MODES, Editor
from .figure import FORMAT
from .images import MAX_SIDE, ImageError, from_image, local_paths, name_filter, read_file
from .settings import load_settings, save_settings
from .sidebar import SideBar, Text, position_text
from .taskbar import show_in_taskbar

TITLE = "グラフのデジタイズ"
MODE_BUTTONS = [("軸の較正", "ruler-2"), ("点", "pointer"), ("自動抽出", "wand")]
VIEW_HINT = "<b>ホイール</b> 拡大 / <b>右ドラッグ</b> 移動"
HINTS = {
    "calibrate": "目盛りを <b>X1 → X2 → Y1 → Y2</b> の順にクリックして、右の欄に値を入れる / "
                 "<b>矢印キー</b> 1画素ずつ動かす(Shift で 0.1) / " + VIEW_HINT,
    "points": "<b>クリック</b> 点を足す・選ぶ / <b>ドラッグ</b> 動かす・囲んで選ぶ / <b>Delete</b> 消す / "
              "<b>矢印キー</b> 1画素ずつ動かす / " + VIEW_HINT,
    "auto": "線かマーカーを<b>クリック</b>して色を選ぶ / <b>ドラッグ</b> 範囲を決める / "
            "<b>Shift+ドラッグ</b> 凡例などを除く / " + VIEW_HINT,
}
WELCOME = ("図の画像を「画像を開く」で選ぶか、ここへドラッグ&ドロップするか、\n"
           "コピーした画像を Ctrl+V で貼り付けてください。\n\n"
           "PDF の図は、画面の切り取り(Windows は Win+Shift+S)でコピーすると貼り付けられます。\n"
           "大きく表示してから切り取るほど、細かく読めます。")

# 開いたウィンドウ。ctx はタブごとに1つなので、同じタブでは同じウィンドウを使う
_WINDOWS = weakref.WeakSet()


def window_for(ctx):
    for window in list(_WINDOWS):
        if shiboken6.isValid(window) and window.ctx is ctx:
            return window
    return DigitizerWindow(ctx)


def reread_text(figures):
    """1.0.0 が読み違えていた目盛りの値を、どう読み直したかの説明。"""
    lines = ["前の版(1.0.0)が読み違えていた目盛りの値を、正しく読み直しました。読み取った値も変わります。", ""]
    for f in figures:
        for key, text, before, now in f.reread:
            after = f"{now:g}" if now is not None else "読めません(10^3 のように書き直してください)"
            lines.append(f"「{f.name}」の {key.upper()}「{text}」: {before:g} → {after}")
    if any(f.sent for f in figures):
        lines += ["", "グラフに送ってあるデータセットは、前の値のままです。「グラフに送る」で「更新する」を選ぶと直ります。"]
    return "\n".join(lines)


class DigitizerWindow(QWidget):
    def __init__(self, ctx):
        super().__init__(ctx.parent_widget, Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)     # 本体を閉じたらアプリが終わるように
        self.setWindowTitle(f"{TITLE} - Graphica")
        self.setAcceptDrops(True)
        self.ctx = ctx
        self.settings = load_settings(ctx.data_dir)
        self.editor = Editor(self._next_color, self)
        self._placed, self._saved_revision, self._locked = False, 0, False
        self._build()
        self._shortcuts()
        self.editor.changed.connect(self.refresh)
        self.editor.figure_changed.connect(self._show_figures)
        self.editor.notice.connect(self.toast)
        ctx.on_project_saving(self.store)
        ctx.on_project_loaded(self.load_project)
        self.load_project()
        _WINDOWS.add(self)

    # ---------------------------------------------------------------- 画面を作る
    def _build(self):
        editor = self.editor
        self.bar = QWidget()
        self.bar.setObjectName("digitizerBar")
        self.bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(10, 7, 10, 7)
        bar.setSpacing(10)
        bar.addWidget(IconButton("画像を開く", "folder-open", self.choose_files, "soft", "Ctrl+O"))
        bar.addWidget(IconButton("貼り付け", "copy", self.paste, "soft", "コピーした画像を貼り付ける (Ctrl+V)"))
        self.modes = SegmentedChoice([t for t, _i in MODE_BUTTONS], [i for _t, i in MODE_BUTTONS])
        self.modes.chosen.connect(lambda k: editor.set_mode(MODES[k]))
        bar.addWidget(self.modes)
        self.undo_button = IconButton("元に戻す", "arrow-back-up", editor.undo, "soft", "元に戻す (Ctrl+Z)")
        self.redo_button = IconButton("", "arrow-forward-up", editor.redo, "soft", "やり直す (Ctrl+Y)")
        self.redo_button.setAccessibleName("やり直す")
        bar.addWidget(self.undo_button)
        bar.addWidget(self.redo_button)
        bar.addStretch(1)
        self.send_button = IconButton("グラフに送る", "chart-line", self.send, "primary")
        bar.addWidget(self.send_button)

        self.canvas = ImageCanvas(editor)
        self.side = SideBar(editor, self.canvas)
        self.figures = QComboBox()
        self.figures.setMinimumWidth(180)
        self.figures.setMaximumWidth(420)
        self.figures.setAccessibleName("図")
        self.figures.activated.connect(editor.select_figure)
        self.close_figure = IconButton("", "x", self.remove_figure, tool_tip="この図を閉じる")
        self.close_figure.setAccessibleName("この図を閉じる")
        self.readout = Text("", "text_primary")
        self.readout.setWordWrap(False)
        heading = QHBoxLayout()
        heading.setContentsMargins(14, 7, 14, 7)
        heading.setSpacing(8)
        heading.addWidget(self.figures)
        heading.addWidget(self.close_figure)
        heading.addWidget(IconButton("", "arrows-maximize", self.canvas.fit, tool_tip="全体を表示 (Ctrl+0)"))
        heading.addStretch(1)
        heading.addWidget(self.readout)
        self.hint = Text()
        self.hint.setContentsMargins(14, 6, 14, 7)
        self.center = QWidget()
        center = QVBoxLayout(self.center)
        center.setContentsMargins(0, 0, 0, 0)
        center.setSpacing(0)
        center.addLayout(heading)
        center.addWidget(self.canvas, 1)
        center.addWidget(self.hint)

        self.welcome = QWidget()
        welcome = QVBoxLayout(self.welcome)
        welcome.addStretch(1)
        text = Text(WELCOME)
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        welcome.addWidget(text)
        welcome.addSpacing(10)
        welcome.addWidget(IconButton("画像を開く", "folder-open", self.choose_files), 0, Qt.AlignmentFlag.AlignHCenter)
        welcome.addStretch(1)

        self.divider = QWidget()
        self.divider.setObjectName("digitizerLine")
        self.divider.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.divider.setFixedWidth(1)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        for widget, stretch in ((self.center, 1), (self.welcome, 1), (self.divider, 0), (self.side, 0)):
            body.addWidget(widget, stretch)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.bar)
        layout.addLayout(body, 1)
        self.setMinimumSize(900, 560)
        self.canvas.hovered.connect(self._show_position)
        self.canvas.axis_placed.connect(self.side.calibrate.focus_value)
        self.side.calibrate.next_point.connect(self.canvas.setFocus)
        self._apply_colors()

    def _apply_colors(self):
        surface = ui.theme_color("surface")
        style = (f"DigitizerWindow, #digitizerPage {{ background: {surface}; }}"
                 f"#digitizerBar {{ background: {mix('text_secondary', 'surface', 0.13)}; }}"
                 f"#digitizerLine {{ background: {ui.theme_color('border')}; }}")
        if style != getattr(self, "_style", None):
            self._style = style         # setStyleSheet も changeEvent を呼ぶので、先に覚える
            self.setStyleSheet(style)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange) and hasattr(self, "side"):
            self._apply_colors()

    def _shortcuts(self):
        editor = self.editor
        for keys, action in (("Ctrl+O", self.choose_files), ("Ctrl+V", self.paste), ("Ctrl+Z", editor.undo),
                             ("Ctrl+Y", editor.redo), ("Ctrl+Shift+Z", editor.redo), ("Ctrl+A", editor.select_all),
                             ("Delete", editor.remove_selected), ("Ctrl+0", self.canvas.fit),
                             ("Escape", self.canvas.cancel)):
            QShortcut(QKeySequence(keys), self, action)

    # ---------------------------------------------------------------- 表示
    def open(self):
        if not self._placed:
            self._placed = True
            show_in_taskbar(self)
            area = self.screen().availableGeometry()
            width, height = min(int(area.width() * 0.8), 1500), min(int(area.height() * 0.85), 1000)
            self.setGeometry(area.x() + (area.width() - width) // 2, area.y() + (area.height() - height) // 2,
                             width, height)
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.canvas.setFocus()
        self.raise_()
        self.activateWindow()

    def toast(self, text):
        ui.show_toast(self, text)

    def refresh(self):
        editor, f = self.editor, self.editor.f
        for widget in (self.center, self.side, self.divider):
            widget.setVisible(f is not None)
        self.welcome.setVisible(f is None)
        self.modes.setEnabled(f is not None)
        self.modes.set_index(MODES.index(editor.mode))
        self.undo_button.setEnabled(f is not None and f.can_undo)
        self.redo_button.setEnabled(f is not None and f.can_redo)
        self.send_button.setEnabled(f is not None)
        if f is not None:
            self.hint.setText(HINTS[editor.mode])
            self.side.refresh()
            self._show_position(self.canvas.at)

    def _show_figures(self):
        self.figures.clear()
        self.figures.addItems([f.name for f in self.editor.figures])
        self.figures.setCurrentIndex(self.editor.current)
        if self.editor.f is not None:
            self.figures.setToolTip(self.editor.f.source)

    def _show_position(self, point):
        self.readout.setText(position_text(self.editor, point) if point is not None and self.editor.f else "")

    def _next_color(self, used):
        """グラフの配色から、まだ使っていない次の色。"""
        cycle = self.ctx.active_color_cycle() or ["#1f77b4"]
        start = len(self.ctx.datasets())
        order = [cycle[(start + k) % len(cycle)] for k in range(len(cycle))]
        return next((c for c in order if c not in used), order[len(used) % len(order)])

    # ---------------------------------------------------------------- 画像を入れる
    def choose_files(self):
        paths, _kind = QFileDialog.getOpenFileNames(self, "図の画像を開く", self.settings.get("last_folder", ""),
                                                    name_filter())
        if paths:
            self.settings = {**load_settings(self.ctx.data_dir), "last_folder": os.path.dirname(paths[0])}
            save_settings(self.ctx.data_dir, self.settings)
            self.open_files(paths)

    def open_files(self, paths):
        errors = []
        for path in paths:
            try:
                data, scaled = read_file(path)
            except ImageError as e:
                errors.append(f"{os.path.basename(path)}\n{e}")
                continue
            name = os.path.basename(path)
            self._add(os.path.splitext(name)[0], data, name, scaled)
        if errors:
            self.ctx.show_error("\n\n".join(errors), "画像を開けません")

    def _add(self, name, data, source, scaled):
        self.editor.add_figure(name, data, source)
        if scaled:
            self.toast(f"大きい画像なので、長い辺を {MAX_SIDE} 画素に縮めました")

    def paste(self):
        self.take_mime(QGuiApplication.clipboard().mimeData(), "貼り付けた図")

    def take_mime(self, mime, name):
        """クリップボードかドロップの中身から図を足す。ファイルがあればファイルを優先する。"""
        paths = local_paths(mime)
        if paths:
            self.open_files(paths)
            return
        image = mime.imageData() if mime.hasImage() else None
        try:
            if image is None:
                raise ImageError("画像が入っていません。画像をコピーしてから貼り付けてください。")
            data, scaled = from_image(image if not hasattr(image, "toImage") else image.toImage())
        except ImageError as e:
            self.ctx.show_error(str(e), "画像を貼り付けられません")
            return
        self._add(name, data, "", scaled)

    def dragEnterEvent(self, event):
        if local_paths(event.mimeData()) or event.mimeData().hasImage():
            event.acceptProposedAction()

    def dropEvent(self, event):
        event.acceptProposedAction()
        self.take_mime(event.mimeData(), "ドロップした図")

    def remove_figure(self):
        f = self.editor.f
        if any(s["points"] for s in f.state["series"]) and not self._ask(
                f"「{f.name}」を閉じますか? 較正と読み取った点も消え、元に戻せません。\n(グラフに送ったデータセットは残ります)",
                "閉じる"):
            return
        self.editor.remove_figure(self.editor.current)

    def _ask(self, text, yes):
        box = QMessageBox(QMessageBox.Icon.Question, TITLE, text, parent=self)
        ok = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
        box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is ok

    # ---------------------------------------------------------------- グラフに送る
    def send(self):
        editor, f = self.editor, self.editor.f
        calibration, problem = editor.calibration()
        if calibration is None:
            editor.set_mode("calibrate")
            self.ctx.show_error(f"先に軸を較正してください。\n\n{problem}", TITLE)
            return
        ready = ready_series(f)
        if not ready:
            self.ctx.show_error("送る点がありません。点を置き、系列の一覧でチェックが付いているか確かめてください。", TITLE)
            return
        in_graph = {ds.dataset_id: ds for ds in self.ctx.datasets()}
        known = {s["id"]: in_graph[f.sent[s["id"]]] for s in ready if f.sent.get(s["id"]) in in_graph}
        if known:
            choice = self._ask_update(len(known), len(ready) - len(known))
            if choice is None:
                return
            known = known if choice == "update" else {}
        added = updated = 0
        with self.ctx.undo_group("[デジタイズ] 読み取った値を送る"):
            for series in ready:
                if series["id"] in known:
                    dataset = known[series["id"]]
                    self.ctx.set_dataset_properties(dataset, updated_values(f, series, calibration, dataset))
                    updated += 1
                else:
                    dataset = build_dataset(f, series, calibration)
                    self.ctx.add_dataset(dataset)
                    f.sent[series["id"]] = dataset.dataset_id
                    added += 1
        editor.touch()
        done = "、".join(t for t in (f"{added} 件を追加" if added else "", f"{updated} 件を更新" if updated else "") if t)
        self.toast(f"グラフに{done}しました(本体の Ctrl+Z 1回で戻せます)")

    def _ask_update(self, known, new):
        """すでに送った系列があるとき。"update" / "add" / None(やめる)"""
        more = f"\nまだ送っていない {new} 件は追加します。" if new else ""
        box = QMessageBox(QMessageBox.Icon.Question, TITLE,
                          f"前に送ったデータセットが {known} 件、グラフにあります。値を更新しますか?{more}", parent=self)
        update = box.addButton("更新する", QMessageBox.ButtonRole.AcceptRole)
        add = box.addButton("別に追加する", QMessageBox.ButtonRole.ActionRole)
        box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return {update: "update", add: "add"}.get(box.clickedButton())

    # ---------------------------------------------------------------- プロジェクトに保存する
    def store(self):
        if not self._locked and self._saved_revision != self.editor.revision:
            self.ctx.set_project_data(self.editor.to_dict())
            self._saved_revision = self.editor.revision

    def load_project(self):
        data = self.ctx.project_data()
        version = data.get("format", 0) if isinstance(data, dict) else 0
        # 新しい版で作ったデータは読まず、上書きもしない
        self._locked = isinstance(version, int) and version > FORMAT
        failed = self.editor.load_dict(None if self._locked else data)
        self._saved_revision = self.editor.revision
        if self._locked:
            self.ctx.show_error("このプロジェクトの図は、新しい版のプラグインで作られています。"
                                "プラグインを更新してください。いまの版で図を足しても、プロジェクトには保存されません。", TITLE)
        elif failed:
            self.ctx.show_error("読めない図がありました: " + "、".join(failed), TITLE)
        changed = [f for f in self.editor.figures if f.reread]
        if changed:
            self.ctx.show_error(reread_text(changed), TITLE)
