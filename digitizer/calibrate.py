"""軸の較正: 画像の位置と、図の座標の換算。Qt にも本体にも依存しない。

画像の位置は左上を (0, 0) とし、k 番目の画素の中心は k + 0.5。
"""
import re
import unicodedata

import numpy as np

LINEAR, LOG = "linear", "log"
KEYS = ("x1", "x2", "y1", "y2")
_NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"
_POWER = re.compile(rf"(?:({_NUMBER})[*x])?10\^\(?([+-]?\d+(?:\.\d+)?)\)?")
_SUPERSCRIPT = re.compile("\\^?([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)")
_GROUPED = re.compile(r"[+-]? *[1-9]\d{0,2}(?: \d{3})+(?:\.\d*)?")      # 10 000 のような、3桁ごとの区切り


class CalibrationError(ValueError):
    """較正がまだできない理由(利用者に見せる文)。"""


def parse_number(text):
    """「0.01」「1e-3」「10^-3」「2×10⁻³」を読む。読めなければ None。

    「10 3」のように数字の間が空いたものは、上付きが外れた 10³ かもしれないので読まない。
    """
    text = _SUPERSCRIPT.sub(r"^\1", text)       # NFKC は、上付きの 3 をただの 3 にしてしまう
    if any(unicodedata.decomposition(c).startswith("<sub>") for c in text):
        return None
    spaced = unicodedata.normalize("NFKC", text).strip()
    if re.search(r"[\d.] +[\d.]", spaced) and not _GROUPED.fullmatch(spaced):
        return None
    return parse_number_v1(text)


def parse_number_v1(text):
    """1.0.0 の読み方。上付きと空白を区別しない。前の版で保存した較正が、別の値になるかを調べるために残す。"""
    text = unicodedata.normalize("NFKC", text).replace("\u2212", "-").replace("\u00d7", "*").replace(" ", "")
    if re.fullmatch(_NUMBER, text):
        value = float(text)
    else:
        match = _POWER.fullmatch(text)
        if match is None:
            return None
        try:
            value = float(match[1] or 1) * 10.0 ** float(match[2])
        except OverflowError:
            return None
    return value if np.isfinite(value) else None


def tilt_degrees(points):
    """クリックした点から見た図の傾き(度)。X の2点と Y の2点の平均。点が足りなければ None。"""
    angles = []
    for a, b, base in (("x1", "x2", 0.0), ("y1", "y2", 90.0)):
        if points.get(a) and points.get(b):
            dx, dy = np.subtract(points[b], points[a])
            if dx or dy:
                angle = np.degrees(np.arctan2(dy, dx)) - base
                angles.append((angle + 90) % 180 - 90)      # 2点の順番によらない
    return float(np.mean(angles)) if len(angles) == 2 else None


class Calibration:
    """points と values は KEYS ごとの (x, y) と数値。tilted なら、軸の向きを点から決める。"""

    def __init__(self, points, values, scales=(LINEAR, LINEAR), tilted=False):
        names = {"x1": "X の1点目", "x2": "X の2点目", "y1": "Y の1点目", "y2": "Y の2点目"}
        for key in KEYS:
            if points.get(key) is None:
                raise CalibrationError(f"{names[key]}の位置が決まっていません。")
            if values.get(key) is None:
                raise CalibrationError(f"{names[key]}の値が入っていません。")
        self.logs = tuple(s == LOG for s in scales)
        ends = []
        for axis, log in zip("xy", self.logs):
            pair = [float(values[f"{axis}{k}"]) for k in (1, 2)]
            if log and min(pair) <= 0:
                raise CalibrationError(f"{axis.upper()} 軸は対数なので、0 より大きい値を入れてください。")
            pair = [np.log10(v) for v in pair] if log else pair
            if pair[0] == pair[1]:
                raise CalibrationError(f"{axis.upper()} 軸の2点の値が同じです。")
            ends.append(pair)
        x1, x2, y1, y2 = (np.asarray(points[k], float) for k in KEYS)
        along_x, along_y = x2 - x1, y2 - y1
        if not tilted:      # 傾いていない図では、クリックの縦(横)のずれを X(Y)に混ぜない
            along_x, along_y = np.array([along_x[0], 0.0]), np.array([0.0, along_y[1]])
        if np.hypot(*along_x) < 1 or np.hypot(*along_y) < 1:
            raise CalibrationError("X の2点は左右に、Y の2点は上下に離してください。")
        # 位置 = x1 + t·along_x + s·along_y と分けると、t が X だけ、s が Y だけを決める
        basis = np.column_stack([along_x, along_y])
        if abs(np.linalg.det(basis)) < 0.1 * np.hypot(*along_x) * np.hypot(*along_y):
            raise CalibrationError("X 軸と Y 軸の向きがほとんど同じです。点の位置を確かめてください。")
        inverse = np.linalg.inv(basis)
        spans = np.array([ends[0][1] - ends[0][0], ends[1][1] - ends[1][0]])
        self._matrix = inverse * spans[:, None]
        self._offset = np.array([ends[0][0] - self._matrix[0] @ x1, ends[1][0] - self._matrix[1] @ y1])

    def to_data(self, pixels):
        """(n, 2) の画像の位置を、図の座標にする。"""
        out = np.atleast_2d(np.asarray(pixels, float)) @ self._matrix.T + self._offset
        for k, log in enumerate(self.logs):
            if log:
                out[:, k] = 10.0 ** out[:, k]
        return out

    def to_pixels(self, data):
        out = np.atleast_2d(np.asarray(data, float)).copy()
        for k, log in enumerate(self.logs):
            if log:
                out[:, k] = np.log10(out[:, k])
        return (out - self._offset) @ np.linalg.inv(self._matrix).T

    def step_at(self, pixel):
        """その位置で1画素ずれると、X と Y がいくつ変わるか(読み取りの細かさの目安)。"""
        x, y = pixel
        around = self.to_data([(x - 0.5, y), (x + 0.5, y), (x, y - 0.5), (x, y + 0.5)])
        return abs(around[1, 0] - around[0, 0]), abs(around[3, 1] - around[2, 1])


def format_value(value, step):
    """step(1画素の幅)の1桁下までの文字。末尾の 0 も残し、どこまで読めているかが分かるようにする。"""
    if not np.isfinite(value) or not step > 0:
        return f"{value:g}"
    decimals = 1 - int(np.floor(np.log10(step)))
    if abs(value) < step / 1000:
        value = 0.0         # 計算の端数を「2e-15」などと見せない
    if value == 0 or (decimals <= 6 and abs(value) < 1e7):
        return f"{value:.{min(max(decimals, 0), 12)}f}"
    return f"{value:.{min(max(int(np.floor(np.log10(abs(value)))) + decimals, 0), 12)}e}"
