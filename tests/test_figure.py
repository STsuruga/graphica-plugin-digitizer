import json

import pytest
from digitizer.calibrate import KEYS, CalibrationError
from digitizer.figure import LINE, UNDO_LIMIT, Figure


@pytest.fixture
def figure():
    return Figure("Fig3", b"png", "Fig3.png")


def test_undo_redo_and_grouping(figure):
    figure.add_point((1, 2))
    figure.add_point((3, 4))
    for _ in range(5):
        figure.move_points([1], 1, 0, "drag-1")
    assert figure.series["points"] == ((1, 2), (8, 4))
    figure.undo()
    assert figure.series["points"] == ((1, 2), (3, 4))
    figure.redo()
    assert figure.series["points"][1] == (8, 4)
    figure.move_points([1], 1, 0, "drag-1")         # やり直したあとの同じ tag は、別の1回分
    figure.undo()
    assert figure.series["points"][1] == (8, 4)
    for _ in range(3):
        figure.undo()
    assert not figure.can_undo and figure.series["points"] == ()


def test_undo_limit_and_no_change(figure):
    assert not figure.change(tilted=False) and not figure.can_undo
    for k in range(UNDO_LIMIT + 30):
        figure.add_point((k, k))
    count = 0
    while figure.can_undo:
        figure.undo()
        count += 1
    assert count == UNDO_LIMIT


def test_series_names_and_removal(figure):
    figure.add_series("#ff0000")
    figure.add_series("#00ff00")
    assert [s["name"] for s in figure.state["series"]] == ["Fig3 1", "Fig3 2", "Fig3 3"]
    figure.remove_series(1)
    figure.add_series("#0000ff")
    assert [s["name"] for s in figure.state["series"]] == ["Fig3 1", "Fig3 3", "Fig3 2"]
    for _ in range(3):
        figure.add_point((1, 1))
        figure.remove_series(0)
    assert len(figure.state["series"]) == 1 and figure.state["current"] == 0


def test_calibration_messages(figure):
    with pytest.raises(CalibrationError, match="位置"):
        figure.calibration()
    figure.set_text("x1", "abc")
    with pytest.raises(CalibrationError, match="abc"):
        figure.calibration()


def test_round_trip(figure):
    for key, point, text in zip(KEYS, ((0, 100), (100, 100), (0, 100), (0, 0)), ("1", "10^3", "0", "5")):
        figure.set_axis_point(key, point)
        figure.set_text(key, text)
    figure.change(scales=("log", "linear"), names=("q (1/Å)", "I"))
    figure.add_point((50.12345, 50))
    figure.set_series(kind=LINE, sort=False)
    figure.auto.update(color=(1, 2, 3), at=(5.5, 6), region=(1.5, 2, 30, 40), exclude=((1, 2, 3, 4),))
    figure.sent = {figure.series["id"]: "abc"}
    again = Figure.from_dict(json.loads(json.dumps(figure.to_dict())))
    assert again.series["points"] == ((50.123, 50.0),)
    assert {**again.state, "series": 0} == {**figure.state, "series": 0}
    assert again.auto == figure.auto and again.sent == figure.sent and again.image == b"png"
    assert again.series["kind"] == LINE and not again.series["sort"]
    assert again.calibration().to_data([(50, 50)])[0] == pytest.approx([10 ** 1.5, 2.5])


def saved_by_1_0_0(figure):
    data = json.loads(json.dumps(figure.to_dict()))
    del data["reading"]
    return data


def test_values_misread_by_1_0_0_are_listed(figure):
    for key, text in zip(KEYS, ("10^1", "10³", "10 3", "10⁻³")):
        figure.set_text(key, text)
    old = Figure.from_dict(saved_by_1_0_0(figure))
    assert old.state["texts"] == figure.state["texts"]          # 入れた文字は変えない
    assert old.reread == [("x2", "10³", 103, 1000), ("y1", "10 3", 103, None)]
    assert Figure.from_dict(old.to_dict()).reread == []         # この版で保存し直したら、もう知らせない


def test_projects_of_1_0_0_open_the_same(figure):
    for key, point, text in zip(KEYS, ((0, 100), (100, 100), (0, 100), (0, 0)), ("0", "1e3", "2×10^-3", "10 000")):
        figure.set_axis_point(key, point)
        figure.set_text(key, text)
    old = Figure.from_dict(saved_by_1_0_0(figure))
    assert old.state == figure.state and old.reread == []
    assert old.calibration().to_data([(50, 0)])[0] == pytest.approx([500, 10000])


def test_broken_parts_become_defaults():
    figure = Figure.from_dict({"image": "", "state": {"current": 9, "scales": ["log"]}, "auto": {"x": 1}})
    assert figure.name == "図" and figure.state["current"] == 0 and figure.state["scales"] == ("log", "linear")
    assert len(figure.state["series"]) == 1
