import math

import pytest

from rf_lab.domain import (
    DomainError,
    abcd_to_s,
    analyze_load,
    cascade_abcd,
    check_practice,
    frequency_sweep,
)


def test_complex_load_reflection_and_vswr_match_analytic_value():
    result = analyze_load(75 + 25j, 50)
    assert result["reflection_coefficient"]["real"] == pytest.approx(3 / 13)
    assert result["reflection_coefficient"]["imag"] == pytest.approx(2 / 13)
    assert result["magnitude"] == pytest.approx(math.sqrt(13) / 13)
    assert result["vswr"] == pytest.approx((1 + math.sqrt(13) / 13) / (1 - math.sqrt(13) / 13))


@pytest.mark.parametrize(("load", "gamma"), [(0j, -1), (None, 1)])
def test_ideal_short_and_open_have_unit_reflection_and_infinite_vswr(load, gamma):
    result = analyze_load(load, 50)
    assert result["reflection_coefficient"] == {"real": gamma, "imag": 0}
    assert result["vswr"] is None
    assert result["vswr_infinite"] is True


def test_matched_and_active_load_behavior():
    matched = analyze_load(50 + 0j, 50)
    assert matched["reflection_coefficient"] == {"real": 0, "imag": 0}
    assert matched["vswr"] == 1
    active = analyze_load(-10 + 0j, 50)
    assert active["magnitude"] == 1.5
    assert active["vswr"] is None
    assert active["vswr_defined"] is False


def test_nearly_short_load_has_finite_large_vswr():
    result = analyze_load(1e-11 + 0j, 50)
    assert 0 < result["magnitude"] < 1
    assert result["vswr_defined"]
    assert not result["vswr_infinite"]
    assert result["vswr"] == pytest.approx((1 + result["magnitude"]) / (1 - result["magnitude"]))


def test_abcd_to_s_known_matched_through_and_series_resistor():
    through = abcd_to_s({"A": 1, "B": 0, "C": 0, "D": 1}, 50)
    assert through["S11"] == {"real": 0, "imag": 0}
    assert through["S21"] == {"real": 1, "imag": 0}
    series = abcd_to_s({"A": 1, "B": 50, "C": 0, "D": 1}, 50)
    assert series["S11"]["real"] == pytest.approx(1 / 3)
    assert series["S21"]["real"] == pytest.approx(2 / 3)
    assert series["S12"]["real"] == pytest.approx(2 / 3)


def test_abcd_singularity_check_is_scale_relative():
    scaled = abcd_to_s({"A": 1e-20, "B": 0, "C": 0, "D": 1e-20}, 50)
    assert scaled["S21"]["real"] == pytest.approx(1e20)


def test_ideal_lumped_network_cascade_and_frequency_sweep():
    elements = [
        {"topology": "series", "component": "resistor", "value": 50},
        {"topology": "shunt", "component": "resistor", "value": 50},
    ]
    abcd = cascade_abcd(elements, 1e6)
    assert abcd["A"]["real"] == pytest.approx(2)
    assert abcd["B"]["real"] == pytest.approx(50)
    assert abcd["C"]["real"] == pytest.approx(0.02)
    sweep = frequency_sweep({
        "start_hz": 1e6, "stop_hz": 1e7, "points": 3,
        "reference_ohms": 50, "elements": elements,
    })
    assert [point["frequency_hz"] for point in sweep["points"]] == pytest.approx([1e6, 1e7**0.5 * 1e6**0.5, 1e7])
    assert sweep["points"][0]["s_parameters"]["S11_magnitude"] == pytest.approx(1 / 5)
    assert sweep["points"][0]["s_parameters"]["S21_magnitude"] == pytest.approx(2 / 5)


@pytest.mark.parametrize(
    ("call", "args"),
    [
        (analyze_load, (-50 + 0j, 50)),
        (analyze_load, (50 + 0j, 0)),
        (abcd_to_s, ({"A": 1, "B": 0, "C": 0, "D": -1}, 50)),
        (abcd_to_s, ({"A": 1, "B": 0, "C": 0}, 50)),
        (cascade_abcd, ([{"topology": "series", "component": "capacitor", "value": 1e-9}], 0)),
        (cascade_abcd, ([{"topology": [], "component": "resistor", "value": 50}], 1e6)),
    ],
)
def test_singular_invalid_and_unsupported_networks_are_rejected(call, args):
    with pytest.raises(DomainError):
        call(*args)


@pytest.mark.parametrize(
    "payload",
    [
        {"start_hz": 0, "stop_hz": 2, "points": 3, "reference_ohms": 50,
         "elements": [{"topology": "series", "component": "resistor", "value": 50}]},
        {"start_hz": 2, "stop_hz": 1, "points": 3, "reference_ohms": 50,
         "elements": [{"topology": "series", "component": "resistor", "value": 50}]},
        {"start_hz": 1, "stop_hz": 2, "points": 1002, "reference_ohms": 50,
         "elements": [{"topology": "series", "component": "resistor", "value": 50}]},
        {"start_hz": 1, "stop_hz": 2, "points": 2, "reference_ohms": 50, "elements": []},
    ],
)
def test_sweep_rejects_out_of_range_payloads(payload):
    with pytest.raises(DomainError):
        frequency_sweep(payload)


def test_fundamentals_practices_check_known_answers():
    assert check_practice("matched-load", {"real": 0, "imag": 0})["correct"]
    assert check_practice("short-circuit", {"real": -1, "imag": 0})["correct"]
    assert check_practice("open-circuit", {"real": 1, "imag": 0})["correct"]
    assert check_practice("quarter-wave", 25)["correct"]
    assert not check_practice("matched-load", {"real": 1, "imag": 0})["correct"]
    with pytest.raises(DomainError):
        check_practice("not-a-practice", 1)
