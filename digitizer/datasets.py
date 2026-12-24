"""読み取った系列を、本体に渡す Dataset にする。"""
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from graphica.plugin import Dataset

from .extract import color_distance
from .figure import LINE

PLUGIN_NAME = "digitizer"


def column_names(figure):
    x, y = (n.strip() or d for n, d in zip(figure.state["names"], ("X", "Y")))
    return x, y if y != x else f"{y} (Y)"


def series_table(figure, series, calibration):
    """系列の値の表。1画素の幅の 1/100 で丸め、読み取れていない桁を並べない。"""
    values = calibration.to_data(series["points"])
    steps = np.array([calibration.step_at(p) for p in series["points"]])
    with np.errstate(divide="ignore"):
        digits = np.clip(2 - np.floor(np.log10(steps)), -300, 300).astype(int)
    rounded = np.array([[round(v, int(d)) for v, d in zip(*row)] for row in zip(values.tolist(), digits)])
    rounded += 0.0              # -0.0 を 0.0 に
    if series["sort"]:          # 本体の解析と表示の間引きは、X が小さい順なのを前提にしている
        rounded = rounded[np.argsort(rounded[:, 0], kind="stable")]
    return pd.DataFrame(rounded, columns=list(column_names(figure)))


def ready_series(figure):
    return [s for s in figure.state["series"] if s["send"] and s["points"]]


def origin_text(figure):
    """処理の履歴に出る文。読み取った値が近似であることと、元の図を残す。"""
    return f"図の画像「{figure.source or figure.name}」からの読み取り(近似値)"


def build_dataset(figure, series, calibration):
    df = series_table(figure, series, calibration)
    x, y = df.columns
    ds = Dataset(name=series["name"], df=df, x_col_name=x, y_col_name=y)
    ds.color, ds.plot_type, ds.source_plugin = series["color"], series["kind"], PLUGIN_NAME
    if series["kind"] == LINE:
        ds.linewidth = 1.5
    ds.provenance = _provenance(figure, calibration, series)
    return ds


def updated_values(figure, series, calibration, dataset):
    """すでに送ったデータセットを直すときに変える属性。色や線の太さは、本体で変えたものを残す。"""
    df = series_table(figure, series, calibration)
    x, y = df.columns
    values = {"df": df, "x_col_name": x, "y_col_name": y, "masked_row_indices": [],
              "provenance": _provenance(figure, calibration, series)}
    for key in ("x_err_col_name", "y_err_col_name", "point_label_col_name"):
        if getattr(dataset, key) is not None:
            values[key] = None
    return values


def _provenance(figure, calibration, series):
    steps = np.median([calibration.step_at(p) for p in series["points"]], axis=0)
    return {"operation": origin_text(figure),
            "params": {"figure": figure.name, "source": figure.source, "x_per_pixel": float(steps[0]),
                       "y_per_pixel": float(steps[1]), "n_points": len(series["points"])},
            "source_dataset_ids": [], "source_dataset_names": [],
            "timestamp": datetime.now(timezone.utc).isoformat()}


def contrast_color(color):
    """画像の線の上に重ねて見分けられる色。"""
    choices = ("#e6007e", "#0067ff", "#ff7a00", "#00a651")
    own = rgb_tuple(color)
    return max(choices, key=lambda c: float(color_distance(np.array(rgb_tuple(c), np.uint8), own)))


def rgb_tuple(color):
    return tuple(int(color[k:k + 2], 16) for k in (1, 3, 5))
