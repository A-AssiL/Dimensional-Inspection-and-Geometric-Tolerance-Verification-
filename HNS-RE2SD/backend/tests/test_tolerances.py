import pytest

from hns_re2sd.tolerances import (
    COMPARISON_DECIMALS,
    DEFAULT_CRITERION_TEXT,
    ToleranceError,
    custom_limits,
    evaluate_verdict,
    iso_h_limits,
    load_iso_table,
    round_to_comparison_grid,
)


def test_iso_table_values_match_reference():
    tbl = load_iso_table()
    assert "supplied" in tbl["standard"].lower() and "no ISO standard document was opened" in tbl["standard"]
    assert "No ISO 286 standard document was opened" in tbl["citable_source"]
    assert len(tbl["ranges"]) == 1  # only the supplied reference range; nothing invented
    r = tbl["ranges"][0]
    assert (r["over_mm"], r["up_to_and_including_mm"]) == (30, 50)
    assert r["IT_um"] == {"h5": 11, "h6": 16, "h7": 25, "h8": 39, "h11": 160}
    assert r["verified_against_supplied_reference"] is True
    assert "Reference values supplied with the requirements" in r["source"]


@pytest.mark.parametrize("grade,it", [("h5", 11), ("h6", 16), ("h7", 25), ("h8", 39), ("h11", 160)])
def test_iso_limits_and_boundary_verdicts(grade, it):
    lim = iso_h_limits(50.0, grade, table_verified_by_user=True)
    assert lim.it_um == it
    assert lim.upper_deviation_um == 0
    assert lim.lower_deviation_um == -it
    lower = 50.0 - it / 1000.0
    upper = 50.0
    # Exactly at lower limit -> PASS (inclusive, U = 0)
    v = evaluate_verdict(lim, [lower], [lower])
    assert v.status == "PASS"
    # Just inside by 1 um -> PASS
    assert evaluate_verdict(lim, [lower + 0.001], [lower + 0.001]).status == "PASS"
    # Just outside by 1 um -> FAIL
    vf = evaluate_verdict(lim, [lower - 0.001], [lower - 0.001])
    assert vf.status == "FAIL"
    assert len(vf.causing_values) == 2
    # Above upper by 1 um -> FAIL
    assert evaluate_verdict(lim, [50.001], [49.99]).status == "FAIL"
    # Exactly at upper limit -> PASS
    assert evaluate_verdict(lim, [50.0], [lower]).status == "PASS"
    assert v.rounding_rule and v.criterion == DEFAULT_CRITERION_TEXT


def test_50_h7_example():
    lim = iso_h_limits(50.0, "h7", table_verified_by_user=True)
    assert (lim.lower_mm, lim.upper_mm) == (49.975, 50.0)
    assert evaluate_verdict(lim, [50.025], []).status == "FAIL"


def test_unverified_table_and_unlisted_range_are_blocked():
    with pytest.raises(ToleranceError, match="not been verified"):
        iso_h_limits(50.0, "h7", table_verified_by_user=False)
    with pytest.raises(ToleranceError, match="No verified ISO 286 size range"):
        iso_h_limits(600.0, "h7", table_verified_by_user=True)


def test_uncertainty_guard_band():
    lim = iso_h_limits(50.0, "h7", table_verified_by_user=True)
    # 2 um inside the lower limit, U = 3 um -> INCONCLUSIVE
    v = evaluate_verdict(lim, [49.977], [], uncertainty_um=3.0)
    assert v.status == "INCONCLUSIVE"
    # 2 um outside the lower limit, U = 3 um -> INCONCLUSIVE (within U of limit)
    v2 = evaluate_verdict(lim, [49.973], [], uncertainty_um=3.0)
    assert v2.status == "INCONCLUSIVE"
    # 5 um outside, U = 3 um -> FAIL
    v3 = evaluate_verdict(lim, [49.970], [], uncertainty_um=3.0)
    assert v3.status == "FAIL"
    # 5 um inside, U = 3 um -> PASS
    v4 = evaluate_verdict(lim, [49.980], [], uncertainty_um=3.0)
    assert v4.status == "PASS"


def test_custom_limits_and_failure_cause():
    lim = custom_limits(50.0, 0.0, -20.0)
    assert (lim.lower_mm, lim.upper_mm) == (49.98, 50.0)
    v = evaluate_verdict(lim, [49.99, 49.985], [50.003], include_fitted_diameter=True, fitted_diameter_mm=49.995)
    assert v.status == "FAIL"
    assert v.causing_values[0].category == "two_point_diameter"
    assert "2PT 01" in v.reason


def test_comparison_grid_is_1e_6_mm_half_away_from_zero():
    assert COMPARISON_DECIMALS == 6
    assert round_to_comparison_grid(50.0000004) == 50.0
    assert round_to_comparison_grid(50.0000005) == 50.000001
    assert round_to_comparison_grid(50.0000006) == 50.000001
    assert round_to_comparison_grid(49.9749996) == 49.975
    assert round_to_comparison_grid(-0.0000005) == -0.000001
    assert round_to_comparison_grid(-0.0000004) == 0.0


def test_verdict_compares_on_rounded_grid():
    lim = iso_h_limits(50.0, "h7", table_verified_by_user=True)
    # 50.0000004 mm is a floating-point artefact of an exact 50.000 mm part:
    # rounded to 1e-6 mm it equals the upper limit -> PASS (inclusive).
    v = evaluate_verdict(lim, [50.0000004], [50.0000004])
    assert v.status == "PASS"
    assert v.checked_values[0].value_mm == 50.0000004
    assert v.checked_values[0].compared_value_mm == 50.0
    assert v.checked_values[0].margin_to_nearest_limit_mm == 0.0
    assert "50.000000" in v.reason
    # 50.0000006 mm rounds to 50.000001 mm = 0.001 um above the upper limit -> FAIL.
    vf = evaluate_verdict(lim, [50.0000006], [50.0000004])
    assert vf.status == "FAIL"
    assert vf.checked_values[0].compared_value_mm == 50.000001
    assert len(vf.causing_values) == 1
    assert "50.000001" in vf.reason
    # Lower limit boundary: 49.9749996 -> 49.975000 (PASS, inclusive);
    # 49.9749994 -> 49.974999 (FAIL by 0.001 um).
    assert evaluate_verdict(lim, [49.9749996], []).status == "PASS"
    vlo = evaluate_verdict(lim, [49.9749994], [])
    assert vlo.status == "FAIL"
    assert vlo.checked_values[0].compared_value_mm == 49.974999
    # Guard band with U > 0: margin 0 (exactly on a limit) is INCONCLUSIVE.
    assert evaluate_verdict(lim, [50.0000004], [], uncertainty_um=1.0).status == "INCONCLUSIVE"

