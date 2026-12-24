"""1枚の図: 画像、較正、読み取った系列、元に戻す操作。Qt にも本体にも依存しない。

state は書き換えずに作り直す。元に戻す操作は前の state を持つだけでよく、点の多い系列でも写しを作らない。
点は画像の位置で持つ。較正を直すと、読み取った値も一緒に直る。
"""
import base64
import uuid

from .calibrate import KEYS, LINEAR, LOG, Calibration, CalibrationError, parse_number, parse_number_v1

FORMAT = 1
READING = 2             # 目盛りの値の読み方の版。1 は 1.0.0(10³ を 103 と読んでいた)
UNDO_LIMIT = 200
SCATTER, LINE = "Scatter", "Line"           # 本体のプロットの種別の名前
EMPTY = {
    "points": dict.fromkeys(KEYS), "texts": dict.fromkeys(KEYS, ""), "scales": (LINEAR, LINEAR),
    "names": ("X", "Y"), "tilted": False, "series": (), "current": 0,
}
# at は色を選んだ位置。似た色の線が並んでいるとき、どの線かを決めるのに使う
AUTO = {"color": None, "at": None, "tolerance": 25, "kind": LINE, "region": None, "exclude": (), "step": 1}


def new_series(name, color="#1f77b4", kind=SCATTER, points=()):
    return {"id": uuid.uuid4().hex, "name": name, "color": color, "kind": kind, "sort": True, "send": True,
            "points": tuple(points)}


class Figure:
    def __init__(self, name, image, source="", color="#1f77b4"):
        self.name, self.image, self.source = name, image, source    # image は PNG か JPEG のバイト列
        self.state = {**EMPTY, "series": (new_series(f"{name} 1", color),)}
        self.auto = dict(AUTO)          # 自動抽出の設定。元に戻す操作の対象にしない
        self.sent = {}                  # {系列の id: 本体の dataset_id}
        self.reread = []                # 前の版と値が変わった目盛り: (KEYS の名前, 文字, 前の値, 今の値か None)
        self._undo, self._redo, self._last_tag = [], [], None

    # ---------------------------------------------------------------- 変更
    def change(self, tag=None, **values):
        """state を変える。同じ tag が続く間は、元に戻すとき1回分にまとめる。"""
        state = {**self.state, **values}
        if state == self.state:
            return False
        if tag is None or tag != self._last_tag:
            self._undo = [*self._undo[-UNDO_LIMIT + 1:], self.state]
        self._last_tag, self._redo, self.state = tag, [], state
        return True

    def end_group(self):
        self._last_tag = None

    @property
    def can_undo(self):
        return bool(self._undo)

    @property
    def can_redo(self):
        return bool(self._redo)

    def undo(self):
        if self._undo:
            self._redo.append(self.state)
            self.state, self._last_tag = self._undo.pop(), None

    def redo(self):
        if self._redo:
            self._undo.append(self.state)
            self.state, self._last_tag = self._redo.pop(), None

    # ---------------------------------------------------------------- 較正
    def set_axis_point(self, key, point, tag=None):
        return self.change(tag, points={**self.state["points"], key: _pair(point)})

    def set_text(self, key, text):
        return self.change(f"text-{key}", texts={**self.state["texts"], key: text})

    def calibration(self):
        """読み取りに使う換算。まだ決まっていなければ CalibrationError。"""
        s = self.state
        for key in KEYS:
            if s["texts"][key].strip() and parse_number(s["texts"][key]) is None:
                raise CalibrationError(f"「{s['texts'][key]}」を数値として読めません(例: 0.5、1e-3、10^3、2×10³)。")
        return Calibration(s["points"], {k: parse_number(t) for k, t in s["texts"].items()}, s["scales"], s["tilted"])

    # ---------------------------------------------------------------- 系列
    @property
    def series(self):
        return self.state["series"][self.state["current"]]

    def set_series(self, index=None, tag=None, **values):
        index = self.state["current"] if index is None else index
        series = list(self.state["series"])
        series[index] = {**series[index], **values}
        return self.change(tag, series=tuple(series))

    def add_series(self, color, kind=SCATTER, points=()):
        names = {s["name"] for s in self.state["series"]}
        number = next(n for n in range(1, len(names) + 2) if f"{self.name} {n}" not in names)
        series = (*self.state["series"], new_series(f"{self.name} {number}", color, kind, points))
        return self.change(series=series, current=len(series) - 1)

    def remove_series(self, index):
        """最後の1つは残し、中身だけを消す。"""
        series = self.state["series"]
        if len(series) == 1:
            return self.set_series(0, points=())
        rest = series[:index] + series[index + 1:]
        return self.change(series=rest, current=min(self.state["current"], len(rest) - 1))

    def add_point(self, point):
        return self.set_series(points=(*self.series["points"], _pair(point)))

    def move_points(self, indices, dx, dy, tag):
        points = list(self.series["points"])
        for k in indices:
            points[k] = (points[k][0] + dx, points[k][1] + dy)
        return self.set_series(tag=tag, points=tuple(points))

    def remove_points(self, indices):
        gone = set(indices)
        return self.set_series(points=tuple(p for k, p in enumerate(self.series["points"]) if k not in gone))

    # ---------------------------------------------------------------- 保存
    def to_dict(self):
        s = self.state
        series = [{**one, "points": [[round(v, 3) for v in p] for p in one["points"]]} for one in s["series"]]
        return {"name": self.name, "source": self.source, "reading": READING, "image": base64.b64encode(self.image).decode("ascii"),
                "state": {**s, "series": series}, "auto": dict(self.auto), "sent": dict(self.sent)}

    @classmethod
    def from_dict(cls, data):
        """壊れた項目は既定の値にする。画像が無いものは ValueError。"""
        figure = cls(str(data.get("name") or "図"), base64.b64decode(data["image"], validate=True),
                     str(data.get("source") or ""))
        state = data.get("state") or {}
        points, texts = state.get("points") or {}, state.get("texts") or {}
        scales, names = state.get("scales") or (), state.get("names") or ()
        series = tuple(_checked_series(s, f"{figure.name} {k}") for k, s in enumerate(state.get("series") or (), 1))
        series = series or figure.state["series"]
        figure.state = {
            "points": {k: _pair(points[k]) if points.get(k) else None for k in KEYS},
            "texts": {k: str(texts.get(k) or "") for k in KEYS},
            "scales": tuple(LOG if s == LOG else LINEAR for s in (*scales, LINEAR, LINEAR)[:2]),
            "names": tuple(str(n) for n in (*names, *("X", "Y")[len(names):])[:2]),
            "tilted": bool(state.get("tilted")), "series": series,
            "current": min(max(int(state.get("current") or 0), 0), len(series) - 1),
        }
        auto = data.get("auto") or {}
        figure.auto.update({k: auto[k] for k in AUTO if auto.get(k) is not None})
        for key in ("color", "at", "region"):
            if figure.auto[key] is not None:
                figure.auto[key] = tuple(figure.auto[key])
        figure.auto["exclude"] = tuple(tuple(box) for box in figure.auto["exclude"])
        figure.sent = {str(k): str(v) for k, v in (data.get("sent") or {}).items()}
        if data.get("reading") is None:         # 1.0.0 で保存した図
            read = [(k, t, parse_number_v1(t), parse_number(t)) for k, t in figure.state["texts"].items()]
            figure.reread = [r for r in read if r[2] is not None and r[2] != r[3]]
        return figure


def _pair(point):
    x, y = point
    return float(x), float(y)


def _checked_series(data, name):
    base = new_series(str(data.get("name") or name), str(data.get("color") or "#1f77b4"),
                      LINE if data.get("kind") == LINE else SCATTER, [_pair(p) for p in data.get("points") or ()])
    return {**base, "id": str(data.get("id") or base["id"]), "sort": bool(data.get("sort", True)),
            "send": bool(data.get("send", True))}
