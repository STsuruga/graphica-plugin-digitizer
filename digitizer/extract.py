"""色を手がかりに、線とマーカーの位置を画像から拾う。Qt にも本体にも依存しない。

画像は (高さ, 幅, 3) の uint8。位置は画素の中心が k + 0.5 の座標で返す。
"""
from dataclasses import dataclass

import numpy as np
from scipy import ndimage

_M = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750],
               [0.0193339, 0.1191920, 0.9503041]], np.float32)
_WHITE = _M.sum(axis=1)
_LEVELS = np.arange(256, dtype=np.float32) / 255
_GAMMA = np.where(_LEVELS <= 0.04045, _LEVELS / 12.92, ((_LEVELS + 0.055) / 1.055) ** 2.4).astype(np.float32)
_EIGHT = np.ones((3, 3), bool)
MAX_RUNS = 8            # 1列の中で、線の候補として比べるかたまりの数
COLOR_COST = 1.0        # 線を選ぶとき、許容幅いっぱいの色の差を、何画素のすき間と同じに見るか(1列あたり)
JOIN_PART = 0.01        # 破線の切れ目としてつなぐ幅。範囲の幅との比
LONG_PART = 0.15        # その色のある列の、この割合より長く続くものを、線と見る(凡例の見本は短い)
THIN_RADIUS = 2.5       # これより細い(または小さい)マーカーは、かたまりごとに1つと数える


def to_lab(rgb):
    """sRGB を CIELAB にする。色の差を、見た目の差に近い尺度で測るため。"""
    xyz = _GAMMA[np.asarray(rgb, np.uint8)] @ _M.T / _WHITE
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def color_distance(rgb, color):
    """各画素と color の色の差(ΔE)。"""
    return np.linalg.norm(to_lab(rgb) - to_lab(np.array(color, np.uint8)), axis=-1)


def background_color(rgb):
    """いちばん多い色。"""
    step = max(1, int(np.sqrt(rgb.shape[0] * rgb.shape[1] / 250_000)))
    pixels = rgb[::step, ::step].reshape(-1, 3)
    keys = (pixels >> 3).astype(np.int32) @ np.array([1024, 32, 1])
    return tuple(int(c) for c in np.median(pixels[keys == np.bincount(keys).argmax()], axis=0))


def pick_color(rgb, x, y, reach=2):
    """クリックした所の線の色。細い線の縁は背景と混ざっているので、近くで背景からいちばん遠い色を取る。"""
    row, col = int(np.clip(y, 0, rgb.shape[0] - 1)), int(np.clip(x, 0, rgb.shape[1] - 1))
    near = rgb[max(0, row - reach):row + reach + 1, max(0, col - reach):col + reach + 1].reshape(-1, 3)
    return tuple(int(c) for c in near[color_distance(near, background_color(rgb)).argmax()])


def find_frame(rgb):
    """グラフの枠の内側 (左, 上, 右, 下)。枠が見つからなければ None。"""
    ink = color_distance(rgb, background_color(rgb)) > 30
    height, width = ink.shape
    rows, cols = _long_lines(ink, width), _long_lines(ink.T, height)
    if len(rows) == 0 or len(cols) == 0:
        return None

    def inside(lines, size):
        """線の並びから、最初と最後の線の内側を選ぶ。線が片側だけ(L字の軸)なら、反対側は画像の端。"""
        low, high = [k for k in lines if k < size / 2], [k for k in lines if k >= size / 2]
        a = _end_of_group(low, lines, 1) if low else 0
        b = _end_of_group(high[::-1], lines, -1) - 1 if high else size
        return a, b
    top, bottom = inside(rows, height)
    left, right = inside(cols, width)
    if right - left < 0.2 * width or bottom - top < 0.2 * height:
        return None
    return left, top, right, bottom


def _long_lines(ink, length):
    """幅の半分以上に途切れず続く線のある行。"""
    enough = np.flatnonzero(ink.sum(axis=1) >= 0.5 * length)
    out = []
    for k in enough:
        edges = np.flatnonzero(np.diff(np.concatenate([[False], ink[k], [False]]).astype(np.int8)))
        if (edges[1::2] - edges[::2]).max() >= 0.5 * length:
            out.append(int(k))
    return out


def _end_of_group(lines, all_lines, direction):
    """外側の線の、太さの分だけ内側に進んだ位置(にじみの1画素を含む)。"""
    k, known = lines[0], set(all_lines)
    while k + direction in known:
        k += direction
    return k + 2 if direction > 0 else k


def clip_region(region, shape):
    """範囲 (左, 上, 右, 下) を画像の中の整数にそろえる。None なら全体。"""
    height, width = shape[:2]
    if region is None:
        return 0, 0, width, height
    left, top, right, bottom = region
    return (int(np.clip(np.floor(left), 0, width)), int(np.clip(np.floor(top), 0, height)),
            int(np.clip(np.ceil(right), 0, width)), int(np.clip(np.ceil(bottom), 0, height)))


def color_mask(rgb, color, tolerance, region=None):
    """(範囲の中のマスク, 色の差, 範囲の左上)。"""
    left, top, right, bottom = clip_region(region, rgb.shape)
    distance = color_distance(rgb[top:bottom, left:right], color)
    return distance <= tolerance, distance, (left, top)


def ink_depth(rgb, mask, background):
    """マスクの中の画素の、背景との色の差(外は 0)。線の芯ほど大きい。"""
    out = np.zeros(mask.shape, np.float32)
    out[mask] = color_distance(rgb[mask], background)
    return out


# -------------------------------------------------------------------- 線
def _runs(column):
    edges = np.flatnonzero(np.diff(np.concatenate([[0], column.view(np.int8), [0]])))
    return edges[::2], edges[1::2]


def trace_line(mask, distance, tolerance, origin=(0, 0), step=1, ink=None, click=None):
    """線の位置を、画素の列ごとに1点ずつ返す。(n, 2)。

    1列に同じ色のかたまりがいくつかあるとき(凡例、似た色のほかの線)は、左右とのつながりが滑らかで、
    選んだ色に近い組を選ぶ。ink は背景との色の差で、線の芯の画素を知るために使う。
    click は色を選んだ位置(画像の座標)で、線の上なら、必ずその線を通す。
    """
    mask, clicked = _keep_clicked_line(mask, click, origin)
    weight = np.where(mask, 1.0 - distance / (tolerance + 1e-6) * 0.9, 0.0)
    ink = -distance if ink is None else ink
    columns, candidates, colors = [], [], []
    for x in np.flatnonzero(mask.any(axis=0)):
        start, stop = _runs(mask[:, x])
        if clicked is not None and x == clicked[1]:
            keep = (start <= clicked[0]) & (clicked[0] < stop)
            start, stop = start[keep], stop[keep]
        elif len(start) > MAX_RUNS:
            keep = np.sort(np.argsort(start - stop, kind="stable")[:MAX_RUNS])
            start, stop = start[keep], stop[keep]
        core = [a + int(ink[a:b, x].argmax()) for a, b in zip(start, stop)]
        columns.append(int(x))
        candidates.append((start, stop))
        colors.append(COLOR_COST * distance[core, x] / (tolerance + 1e-6))
    if not columns:
        return np.empty((0, 2))
    chosen = _smoothest(candidates, colors)
    top = np.array([c[0][k] for c, k in zip(candidates, chosen)])
    bottom = np.array([c[1][k] for c, k in zip(candidates, chosen)])
    rows = np.arange(mask.shape[0]) + 0.5
    center = np.array([np.average(rows[a:b], weights=weight[a:b, x]) for x, a, b in zip(columns, top, bottom)])
    center = _sharpen_turns(np.array(columns), top, bottom, center)
    points = np.column_stack([np.array(columns) + 0.5 + origin[0], center + origin[1]])
    return points[::max(1, int(step))]


def _keep_clicked_line(mask, click, origin, reach=3):
    """(クリックした線と並んで走るほかの線を除いたマスク, クリックした線の画素 (行, 列))。

    凡例の見本のように短いものをクリックしたときは、どの線か決められないので、何も除かず、画素は None。
    """
    if click is None:
        return mask, None
    row, col = int(np.floor(click[1] - origin[1])), int(np.floor(click[0] - origin[0]))
    top, left = max(row - reach, 0), max(col - reach, 0)
    near = np.argwhere(mask[top:max(row + reach + 1, 0), left:max(col + reach + 1, 0)]) + (top, left)
    if not len(near):
        return mask, None
    pixel = tuple(near[np.hypot(*(near - (row, col)).T).argmin()])
    joined = ndimage.maximum_filter(mask, 2 * max(4, round(JOIN_PART * mask.shape[1])) + 1)
    labels, _count = ndimage.label(joined, _EIGHT)
    labels = np.where(mask, labels, 0)
    boxes = ndimage.find_objects(labels)
    long = LONG_PART * np.count_nonzero(mask.any(axis=0))
    mine = (labels == labels[pixel]).any(axis=0)
    if np.count_nonzero(mine) < long:
        return mask, None
    others = []
    for k, box in enumerate(boxes, start=1):
        if k == labels[pixel] or box is None or box[1].stop - box[1].start < long:
            continue
        theirs = (labels[box] == k).any(axis=0)
        # 途中で切れた同じ線の続きは、列が重ならないので残る
        if np.count_nonzero(theirs) >= long and np.count_nonzero(theirs & mine[box[1]]) >= 0.5 * np.count_nonzero(theirs):
            others.append(k)
    return (mask & ~np.isin(labels, others) if others else mask), pixel


def _smoothest(candidates, colors):
    """列ごとのかたまりの選び方(動的計画法)。となりとのすき間と、色の違いの合計を最小にする。"""
    cost, back = colors[0], []
    for (a0, b0), (a1, b1), color in zip(candidates, candidates[1:], colors[1:]):
        gap = np.maximum(0, np.maximum(a1[:, None] - b0[None], a0[None] - b1[:, None]))
        middle = np.abs((a1 + b1)[:, None] - (a0 + b0)[None]) / 2
        total = cost[None] + gap + 0.05 * middle
        back.append(total.argmin(axis=1))
        cost = total.min(axis=1) + color
    k = int(cost.argmin())
    chosen = [k]
    for link in reversed(back):
        k = int(link[k])
        chosen.append(k)
    return chosen[::-1]


def _sharpen_turns(columns, top, bottom, center):
    """鋭い山と谷の頂点を直す。

    急な所の1列は縦に長く塗られるので、真ん中を取ると頂点が低く出る。両どなりより上(下)にある列では、
    線の太さの半分だけ内側の、上(下)の端を取る。
    """
    length = bottom - top
    if len(center) < 3:
        return center
    thickness = max(1.0, float(np.percentile(length, 20)))
    out = center.copy()
    joined = np.diff(columns) == 1
    for k in np.flatnonzero(length > 1.5 * thickness):
        if 0 < k < len(center) - 1 and joined[k - 1] and joined[k]:
            near = center[k - 1], center[k + 1]
            if center[k] <= min(near):          # 画像の Y は下向き
                out[k] = top[k] + thickness / 2
            elif center[k] >= max(near):
                out[k] = bottom[k] - thickness / 2
    return out


# -------------------------------------------------------------------- マーカー
@dataclass
class Markers:
    points: np.ndarray          # (n, 2)
    diameter: float             # おおよその大きさ(画素)


def find_markers(mask, origin=(0, 0), min_area=4):
    """マーカーの中心。重なったマーカーと、同じ色の線でつながったマーカーも分ける。"""
    filled = _fill_small_holes(np.pad(mask, 1))
    labels, count = ndimage.label(filled, _EIGHT)
    if count == 0:
        return Markers(np.empty((0, 2)), 0.0)
    index = np.arange(1, count + 1)
    areas = ndimage.sum_labels(filled, labels, index)
    depth = ndimage.distance_transform_edt(filled)
    deepest = depth.max()
    if deepest < THIN_RADIUS:       # 十字や小さな点は、内側の深さでは分けられない
        limit = max(min_area, 0.3 * np.median(areas[areas >= min_area])) if (areas >= min_area).any() else min_area
        kept = index[areas >= limit]
        centers = np.array(ndimage.center_of_mass(filled, labels, kept)).reshape(-1, 2)
        size = float(np.median([max(s.stop - s.start for s in box)
                                for box in (ndimage.find_objects(labels)[k - 1] for k in kept)])) if len(kept) else 0.0
        return Markers(_as_points(centers, origin), size)
    tops = (depth == ndimage.maximum_filter(depth, 3)) & (depth >= 0.6 * deepest)
    radius = float(np.median(depth[tops]))
    seeds = _separate(np.argwhere(tops), depth[tops], radius)
    # 線の部分は、マーカーの芯から離れているので落ちる
    core = depth >= 0.6 * radius
    body = filled & (ndimage.distance_transform_edt(~core) <= 0.6 * radius + 0.5)
    pixels = np.argwhere(body)
    owner, far = _nearest(pixels, seeds)
    inside = far <= 1.8 * radius
    owner, pixels = owner[inside], pixels[inside]
    counts = np.bincount(owner, minlength=len(seeds))
    centers = np.column_stack([np.bincount(owner, pixels[:, k], len(seeds)) for k in (0, 1)])
    good = counts >= max(min_area, 0.3 * np.median(counts[counts > 0]))
    return Markers(_as_points(centers[good] / counts[good, None], origin), 2 * radius)


def _as_points(centers, origin):
    """(行, 列) の中心を、画像の (x, y) にする。1 は周りに足した余白の分。左から右の順。"""
    points = centers[:, ::-1] - 1 + 0.5 + np.asarray(origin, float)
    return points[np.lexsort((points[:, 1], points[:, 0]))]


def _fill_small_holes(mask):
    """白抜きのマーカーの内側を埋める。線で囲まれた広い所は埋めない。"""
    holes, count = ndimage.label(~mask)
    if count <= 1:
        return mask
    areas = np.bincount(holes.ravel())
    small = areas <= 1600
    small[0] = small[holes[0, 0]] = False       # 0 はマスクの中、角は外側
    for k, box in enumerate(ndimage.find_objects(holes), start=1):
        if small[k]:
            height, width = (s.stop - s.start for s in box)
            small[k] = max(height, width) <= 2.5 * min(height, width) and areas[k] >= 0.4 * height * width
    return mask | small[holes]


def _separate(spots, depths, radius):
    """近すぎる頂点を1つにする。深いものを残す。"""
    kept = []
    for k in np.argsort(-depths, kind="stable"):
        if all(np.hypot(*(spots[k] - other)) >= radius for other in kept):
            kept.append(spots[k])
    return np.array(kept, float)


def _nearest(pixels, seeds):
    from scipy.spatial import cKDTree
    far, owner = cKDTree(seeds).query(pixels)
    return owner, far
