import math

import numpy as np
import pytest

from hns_re2sd.pipeline import InspectionError, run_inspection
from hns_re2sd.synthetic import generate_synthetic_cmm, truth_to_cmm_text

SETUP = {
    "name": "HNS-RE2SD Verification Shaft",
    "nominal_diameter_mm": 50.0,
    "length_mm": 100.0,
    "sections": 10,
    "points_per_section": 10,
    "margin_mm": 5.0,
    "start_angle_deg": 0.0,
}
SETTINGS = {
    "point_mode": "surface",
    "surface_confirmed": True,
    "header_confirmed": True,
    "ijk_meaning": "surface_normal",
    "axial_datum_mode": "first_section_convention",
}
# ISO 286 h7 for 30 < D <= 50 mm: 49.975 .. 50.000 mm.
TOL = {"kind": "iso_h", "grade": "h7", "iso_table_verified": True, "uncertainty_um": 0.0}
# Noise-free synthetic text is written with 9 decimals so an exact 50.000 mm part
# stays on 50.000000 mm after the 1e-6 mm comparison rounding (6-decimal text
# quantizes the nominal part to 50.0000009 mm, which is a text resolution limit,
# not a geometric failure).
PRECISE = 9


def _split_text(text):
    lines = text.splitlines()
    head = [l for l in lines if l.startswith("#") or l.startswith("ID;")]
    data = [l for l in lines if not l.startswith("#") and not l.startswith("ID;")]
    return head, data


def _cmm_row(tr, point_id, section, angle_deg, z_mm, decimals=PRECISE, radius_mm=25.0):
    """One CMM data row for a point on the true cylinder surface, in the CMM frame."""
    a = math.radians(angle_deg)
    p = np.array([radius_mm * math.cos(a), radius_mm * math.sin(a), z_mm])
    n = np.array([math.cos(a), math.sin(a), 0.0])
    pc = tr.R_to_cmm @ p + tr.t_to_cmm
    nc = tr.R_to_cmm @ n
    return ";".join([point_id, section] + [f"{v:.{decimals}f}" for v in (*pc, *nc)])


def test_end_to_end_noise_free_recovery_passes_h7():
    tr = generate_synthetic_cmm(
        translation_mm=(1.25, -0.75, 0.4), tilt_x_deg=0.25, tilt_y_deg=-0.15,
        noise_sigma_mm=0.0,
    )
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    res = run_inspection(SETUP, text, "synthetic_noise_free.txt", SETTINGS, TOL)
    assert abs(res["deviations"]["fitted_diameter_mm"] - 50.0) < 1e-6
    assert abs(res["fit"]["tilt_total_deg"] - math.degrees(math.acos(tr.R_to_cmm[2, 2]))) < 1e-6
    assert abs(res["alignment"]["axis_offset_mm"] - math.hypot(1.25, -0.75)) < 1e-4
    assert res["matching"]["unmatched_measured"] == []
    assert res["matching"]["unmatched_nominal"] == []
    assert res["matching"]["ambiguous_measured"] == []
    assert res["matching"]["id_agreement_count"] == 100
    assert len(res["deviations"]["two_point_diameters"]) == 50
    assert res["verdict"]["status"] == "PASS", res["verdict"]["reason"]
    assert res["verdict"]["limits"]["label"].startswith("ISO 286 h7")
    assert res["verdict"]["completeness_issues"] == []
    assert "overridden_from" not in res["verdict"]
    assert res["input"]["records_fingerprint_unchanged"] is True


def test_api_shaped_payload_with_null_criterion_uses_default_text():
    """The API schema sends criterion=None when the user did not customise it."""
    from hns_re2sd.tolerances import DEFAULT_CRITERION_TEXT

    tr = generate_synthetic_cmm(noise_sigma_mm=0.0)
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    res = run_inspection(SETUP, text, "synthetic_null_criterion.txt", SETTINGS, {**TOL, "criterion": None})
    assert res["verdict"]["status"] == "PASS"
    assert res["verdict"]["criterion"] == DEFAULT_CRITERION_TEXT
    assert "None" not in res["verdict"]["criterion"]


def test_known_start_angle_measures_roll_instead_of_roll_convention():
    tr = generate_synthetic_cmm(
        translation_mm=(1.25, -0.75, 0.4), tilt_x_deg=0.25, tilt_y_deg=-0.15,
        roll_deg=30.0, noise_sigma_mm=0.0,
    )
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    settings = {**SETTINGS, "known_start_angle_deg": 0.0, "first_measured_point_is_start": True}
    res = run_inspection(SETUP, text, "synthetic_rolled.txt", settings, TOL)
    assert res["alignment"]["roll_is_convention"] is False
    assert abs(res["alignment"]["roll_deg"] - (-30.0)) < 1e-2
    assert res["alignment"]["axial_is_convention"] is True
    assert res["matching"]["id_agreement_count"] == 100
    assert res["verdict"]["status"] == "PASS", res["verdict"]["reason"]
    # Roll is now measured, but axial translation still follows the stated convention.
    assert res["provisional"] is True
    assert not any("Roll about Z is fixed by convention" in r for r in res["provisional_reasons"])
    assert any("Axial translation is a convention" in r for r in res["provisional_reasons"])


def test_end_to_end_probe_centre_recovers_true_diameter_and_passes_h7():
    tr = generate_synthetic_cmm(probe_centre=True, probe_radius_mm=2.0, noise_sigma_mm=0.0)
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    settings = {**SETTINGS, "point_mode": "probe_centre", "probe_radius_mm": 2.0}
    res = run_inspection(SETUP, text, "synthetic_probe_centre.txt", settings, TOL)
    assert abs(res["probe"]["fitted_diameter_before_compensation_mm"] - 54.0) < 1e-6
    assert abs(res["deviations"]["fitted_diameter_mm"] - 50.0) < 1e-6
    assert res["probe"]["selected_point_mode"] == "probe_centre"
    assert res["probe"]["mode"] == "probe_centre"
    assert res["probe"]["probe_radius_input_mm"] == 2.0
    assert res["verdict"]["status"] == "PASS", res["verdict"]["reason"]


def test_known_diameter_bias_causes_fail_and_identifies_cause():
    tr = generate_synthetic_cmm(diameter_bias_mm=0.010, noise_sigma_mm=0.0)
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    res = run_inspection(SETUP, text, "synthetic_oversize.txt", SETTINGS, TOL)
    assert res["verdict"]["status"] == "FAIL"
    assert res["verdict"]["causing_values"]
    assert res["deviations"]["fitted_diameter_mm"] > 50.0


def test_re_evaluation_does_not_change_original_data():
    tr = generate_synthetic_cmm(diameter_bias_mm=0.010, noise_sigma_mm=0.0)
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    r1 = run_inspection(SETUP, text, "f.txt", SETTINGS, TOL)
    r2 = run_inspection(SETUP, text, "f.txt", SETTINGS,
                        {"kind": "custom", "upper_deviation_um": 20.0, "lower_deviation_um": -25.0})
    # 50.010 mm fails h7 (upper 50.000) but lies exactly on the +20 um custom upper limit -> PASS.
    assert r1["verdict"]["status"] == "FAIL"
    assert r2["verdict"]["status"] == "PASS", r2["verdict"]["reason"]
    assert r1["input"]["sha256"] == r2["input"]["sha256"]
    assert r1["input"]["records_fingerprint"] == r2["input"]["records_fingerprint"]
    assert r1["fit"] == r2["fit"]


# ---------------------------------------------------------------------------
# Fix 1: no default point mode / probe radius; no verdict until selected+confirmed
# ---------------------------------------------------------------------------

def test_no_point_mode_selected_gives_not_evaluated():
    tr = generate_synthetic_cmm()
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    settings = {k: v for k, v in SETTINGS.items() if k != "point_mode"}
    settings["surface_confirmed"] = False  # as in a fresh UI state: nothing selected
    res = run_inspection(SETUP, text, "f.txt", settings, TOL)
    assert res["verdict"]["status"] == "NOT_EVALUATED"
    assert res["verdict"]["limits"] is None
    assert res["verdict"]["checked_values"] == []
    assert res["probe"]["selected_point_mode"] is None
    assert res["probe"]["surface_confirmed"] is False
    assert res["probe"]["mode"] == "unknown"  # no silent surface/probe compensation
    assert res["probe"]["compensation_applied_mm"] == 0.0
    assert res["probe"]["probe_radius_input_mm"] is None
    assert res["provisional"] is True
    assert "not selected" in res["verdict"]["reason"].lower()
    # Geometry is still computed and reported.
    assert abs(res["deviations"]["fitted_diameter_mm"] - 50.0) < 1e-6


def test_unconfirmed_point_mode_gives_not_evaluated():
    tr = generate_synthetic_cmm()
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    res = run_inspection(SETUP, text, "f.txt", {**SETTINGS, "surface_confirmed": False}, TOL)
    assert res["verdict"]["status"] == "NOT_EVALUATED"
    assert res["verdict"]["limits"] is None
    assert "not been confirmed" in res["verdict"]["reason"]
    # Geometry follows the selected mode, but no PASS/FAIL is issued.
    assert res["probe"]["mode"] == "surface"
    assert res["probe"]["selected_point_mode"] == "surface"
    assert res["probe"]["surface_confirmed"] is False
    assert res["provisional"] is True


def test_probe_centre_without_valid_radius_gives_not_evaluated():
    tr = generate_synthetic_cmm(probe_centre=True, probe_radius_mm=2.0, noise_sigma_mm=0.0)
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    base = {**SETTINGS, "point_mode": "probe_centre"}
    for radius_value in (None, 0.0, -1.0):
        settings = {**base, "probe_radius_mm": radius_value}
        res = run_inspection(SETUP, text, "f.txt", settings, TOL)
        assert res["verdict"]["status"] == "NOT_EVALUATED"
        assert res["verdict"]["limits"] is None
        assert res["probe"]["mode"] == "unknown"
        assert res["probe"]["compensation_applied_mm"] == 0.0
        assert "Probe radius" in res["verdict"]["reason"]


def test_unknown_point_mode_gives_no_verdict():
    tr = generate_synthetic_cmm()
    res = run_inspection(SETUP, truth_to_cmm_text(tr), "f.txt",
                         {**SETTINGS, "point_mode": "unknown"}, TOL)
    assert res["verdict"]["status"] == "NOT_EVALUATED"
    assert res["verdict"]["limits"] is None
    assert res["provisional"] is True


# ---------------------------------------------------------------------------
# Fix 2: missing / unmatched / ambiguous / rejected data never yields PASS
# ---------------------------------------------------------------------------

def test_missing_point_cannot_yield_pass():
    tr = generate_synthetic_cmm(noise_sigma_mm=0.0)
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    head, data = _split_text(text)
    kept = [l for l in data if not l.startswith("PT_051;")]
    assert len(kept) == 99
    res = run_inspection(SETUP, "\n".join(head + kept) + "\n", "missing_one.txt", SETTINGS, TOL)
    assert res["input"]["accepted_count"] == 99
    assert len(res["matching"]["unmatched_nominal"]) == 1
    assert res["verdict"]["status"] == "INCONCLUSIVE"
    # The size check alone would have passed; the completeness rule withheld the PASS.
    assert res["verdict"]["overridden_from"] == "PASS"
    assert res["verdict"]["limits"] is not None
    assert any("missing points" in i for i in res["verdict"]["completeness_issues"])
    assert "A PASS is not allowed" in res["verdict"]["reason"]
    assert any("PASS withheld" in r for r in res["provisional_reasons"])
    assert res["provisional"] is True


def test_missing_point_with_oversize_stays_fail():
    tr = generate_synthetic_cmm(diameter_bias_mm=0.010, noise_sigma_mm=0.0)
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    head, data = _split_text(text)
    kept = [l for l in data if not l.startswith("PT_051;")]
    res = run_inspection(SETUP, "\n".join(head + kept) + "\n", "missing_oversize.txt", SETTINGS, TOL)
    assert res["verdict"]["status"] == "FAIL"
    assert "overridden_from" not in res["verdict"]
    assert res["verdict"]["completeness_issues"]
    assert res["verdict"]["causing_values"]
    assert res["provisional"] is True


def test_extra_unmatched_point_cannot_yield_pass():
    tr = generate_synthetic_cmm(noise_sigma_mm=0.0)
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    extra = _cmm_row(tr, "PT_EXTRA", "SEC_06", angle_deg=18.0, z_mm=55.0)
    res = run_inspection(SETUP, text + extra + "\n", "extra_point.txt", SETTINGS, TOL)
    assert res["input"]["accepted_count"] == 101
    assert len(res["matching"]["unmatched_measured"]) == 1
    assert res["verdict"]["status"] == "INCONCLUSIVE"
    assert res["verdict"]["overridden_from"] == "PASS"
    assert any("unmatched" in i for i in res["verdict"]["completeness_issues"])


def test_ambiguous_assignment_cannot_yield_pass():
    tr = generate_synthetic_cmm(noise_sigma_mm=0.0)
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    head, data = _split_text(text)
    # Move PT_041 (SEC_05 slot at 0 deg, nominal z = 45 mm) to the SAME angle
    # and radius but z = 50 mm: it is exactly as close (5 mm) to the SEC_05
    # slot as to the SEC_06 slot at 0 deg / z = 55 mm. With an explicit
    # section tolerance of 6 mm both slots are admissible at (almost) the same
    # cost -> ambiguous assignment (still on the true cylinder, so the size
    # check alone would PASS).
    replacement = _cmm_row(tr, "PT_041", "SEC_05", angle_deg=0.0, z_mm=50.0)
    replaced = [replacement if l.startswith("PT_041;") else l for l in data]
    res = run_inspection(SETUP, "\n".join(head + replaced) + "\n", "ambiguous.txt",
                         {**SETTINGS, "section_tolerance_mm": 6.0}, TOL)
    assert res["input"]["accepted_count"] == 100
    assert res["matching"]["ambiguous_measured"], res["matching"]
    assert res["matching"]["unmatched_measured"] == []
    assert res["matching"]["unmatched_nominal"] == []
    assert res["verdict"]["status"] == "INCONCLUSIVE"
    assert res["verdict"]["overridden_from"] == "PASS"
    assert any("ambiguous" in i for i in res["verdict"]["completeness_issues"])
    assert any("ambiguous" in r for r in res["provisional_reasons"])


def test_rejected_rows_cannot_yield_pass():
    tr = generate_synthetic_cmm(noise_sigma_mm=0.0)
    text = truth_to_cmm_text(tr, decimals=PRECISE)
    bad = text + "PT_BAD;SEC_01;NOTANUMBER;0;5;1;0;0\n"
    with pytest.raises(InspectionError, match="Explicitly confirm"):
        run_inspection(SETUP, bad, "f.txt", SETTINGS, TOL)
    res = run_inspection(SETUP, bad, "f.txt", {**SETTINGS, "allow_rejected_rows": True}, TOL)
    assert res["input"]["accepted_count"] == 100
    assert len(res["input"]["rejected_rows"]) == 1
    assert res["verdict"]["status"] == "INCONCLUSIVE"
    assert res["verdict"]["overridden_from"] == "PASS"
    assert any("rejected row" in i for i in res["verdict"]["completeness_issues"])
    assert any("excluded from evaluation" in r for r in res["provisional_reasons"])
    assert res["provisional"] is True


def test_degenerate_partial_coverage_is_refused():
    tr = generate_synthetic_cmm(max_angle_deg=180.0)
    with pytest.raises(InspectionError, match="degenerate"):
        run_inspection(SETUP, truth_to_cmm_text(tr), "partial.txt", SETTINGS, TOL)
