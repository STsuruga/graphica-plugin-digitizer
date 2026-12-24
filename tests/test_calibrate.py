import numpy as np
import pytest
from digitizer.calibrate import (Calibration, CalibrationError, format_value, parse_number, parse_number_v1,
                                 tilt_degrees)

POINTS = {"x1": (100, 400), "x2": (500, 400), "y1": (100, 400), "y2": (100, 100)}
VALUES = {"x1": 0, "x2": 10, "y1": -1, "y2": 2}


def rotate(points, degrees):
    a = np.radians(degrees)
    m = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    return {k: tuple(m @ np.array(p, float)) for k, p in points.items()}, m


@pytest.mark.parametrize("text, value", [
    ("0.01", 0.01), ("1e-3", 1e-3), ("10^-3", 1e-3), ("2×10^-3", 2e-3), ("2x10^3", 2000), ("−5", -5), ("１２", 12),
    (" .5 ", 0.5), ("", None), ("abc", None), ("1,000", None), ("nan", None), ("10^999", None), ("1e999", None),
])
def test_parse_number(text, value):
    assert parse_number(text) == (pytest.approx(value) if value is not None else None)


@pytest.mark.parametrize("text, value", [
    ("10³", 1000), ("10²", 100), ("10⁰", 1), ("10⁻³", 1e-3), ("10⁺²", 100), ("2×10³", 2000), ("2.5 × 10⁻³", 2.5e-3),
    ("１０³", 1000), ("10 ³", 1000), ("10^³", 1000), ("10⁻", None), ("10³²", 1e32), ("10^3²", None),
    ("5³", None), ("110³", None), ("³", None), ("10₃", None), ("x₁", None),
])
def test_superscripts_are_exponents(text, value):
    assert parse_number(text) == (pytest.approx(value) if value is not None else None)


@pytest.mark.parametrize("text, value", [
    ("10 3", None), ("10\u00a03", None), ("10\u20093", None), ("10　3", None), ("10 -3", None), ("2×10 3", None),
    ("2 10^3", None), ("0.5 1", None), ("1 2 3", None), ("10^1 2", None), ("0 100", None),
    # 3桁ごとの区切りと、記号の前後の空白は、これまでどおり読む
    ("10 000", 10000), ("1\u2009234\u2009567.5", 1234567.5), ("- 5", -5), ("2 × 10 ^ -3", 2e-3), ("1 e 3", 1000),
])
def test_numbers_broken_by_spaces(text, value):
    assert parse_number(text) == (pytest.approx(value) if value is not None else None)


@pytest.mark.parametrize("text, value", [("10³", 103), ("10 3", 103), ("2×10^-3", 2e-3), ("10⁻³", None)])
def test_reading_of_version_1_0_0(text, value):
    assert parse_number_v1(text) == (pytest.approx(value) if value is not None else None)


def test_linear():
    c = Calibration(POINTS, VALUES)
    assert np.allclose(c.to_data([(100, 400), (300, 250)]), [(0, -1), (5, 0.5)])
    assert np.allclose(c.to_pixels(c.to_data([(321, 123)])), [(321, 123)])
    assert np.allclose(c.step_at((300, 250)), (10 / 400, 3 / 300))


def test_log_axes():
    c = Calibration(POINTS, {"x1": 1e-3, "x2": 10, "y1": 100, "y2": 1}, ("log", "log"))
    assert np.allclose(c.to_data([(300, 250)]), [(0.1, 10)])
    assert np.allclose(c.to_pixels([(0.1, 10)]), [(300, 250)])


def test_upright_ignores_the_offset_of_clicks():
    """目盛りを図の上側でクリックしても、X は変わらない。"""
    moved = dict(POINTS, x2=(500, 90), y2=(480, 100))
    assert np.allclose(Calibration(moved, VALUES).to_data([(300, 250)]), [(5, 0.5)])


@pytest.mark.parametrize("degrees", [-12, 1.5, 30])
def test_tilted(degrees):
    points, m = rotate(POINTS, degrees)
    c = Calibration(points, VALUES, tilted=True)
    assert np.allclose(c.to_data([m @ (300, 250)]), [(5, 0.5)])
    assert tilt_degrees(points) == pytest.approx(degrees)


def test_tilt_does_not_depend_on_the_order():
    swapped = {"x1": (500, 400), "x2": (100, 400), "y1": (100, 100), "y2": (100, 400)}
    assert tilt_degrees(swapped) == pytest.approx(0)
    assert tilt_degrees({"x1": (0, 0)}) is None


@pytest.mark.parametrize("points, values, scales, word", [
    (dict(POINTS, y2=None), VALUES, ("linear", "linear"), "位置"),
    (POINTS, dict(VALUES, x2=None), ("linear", "linear"), "値が入って"),
    (POINTS, dict(VALUES, x2=0), ("linear", "linear"), "同じ"),
    (POINTS, VALUES, ("linear", "log"), "0 より大きい"),
    (dict(POINTS, x2=(100, 300)), VALUES, ("linear", "linear"), "離して"),
])
def test_errors(points, values, scales, word):
    with pytest.raises(CalibrationError, match=word):
        Calibration(points, values, scales)


def test_parallel_axes_are_refused_when_tilted():
    points = dict(POINTS, y2=(400, 401))
    with pytest.raises(CalibrationError, match="ほとんど同じ"):
        Calibration(points, VALUES, tilted=True)


@pytest.mark.parametrize("value, step, text", [
    (5.123456, 0.025, "5.123"), (3, 0.02, "3.000"), (1234.5678, 3, "1234.6"), (0, 0.1, "0.00"), (-2e-15, 0.01, "0.000"), (0.00012, 1e-4, "0.00012"),
    (1.23456e-7, 2e-9, "1.235e-07"), (123456789, 1e5, "1.2346e+08"), (52341, 300, "52341"),
])
def test_format_value(value, step, text):
    assert format_value(value, step) == text
