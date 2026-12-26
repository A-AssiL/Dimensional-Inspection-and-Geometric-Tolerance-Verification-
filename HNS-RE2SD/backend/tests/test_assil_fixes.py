"""Failing-first tests for the four supervisor corrections (2026-12-25)."""
from __future__ import annotations

import math

import pytest

from hns_re2sd.cmm_io import parse_cmm_text
from hns_re2sd.pipeline import run_inspection
from hns_re2sd.synthetic import generate_synthetic_cmm, truth_to_cmm_text
from hns_re2sd.tolerances import ToleranceError, iso_h_limits, load_iso_table

SETUP_10 = {
    "name": "TEST", "nominal_diameter_mm": 50.0, "length_mm": 100.0,
    "sections": 10, "points_per_section": 10, "margin_mm": 5.0, "start_angle_deg": 0.0,
}
SETUP_9 = {**SETUP_10, "name": "OVAL 9", "points_per_section": 9}
SETTINGS = {
    "point_mode": "surface", "surface_confirmed": True,
    "header_confirmed": True, "ijk_meaning": "surface_normal",
    "axial_datum_mode": "first_section_convention",
}
TOL_CUSTOM = {"kind": "custom", "upper_deviation_um": 20.0, "lower_deviation_um": -25.0}


def _oval_9pt_text() -> str:
    """Oval r(t) = 25 - 0.005 + 0.03*cos(2t), 9 points/section, 10 sections."""
    lines = ["# SYNTHETIC OVAL 9 POINTS/SECTION", "ID;SECTION;X;Y;Z;I;J;K"]
    idx = 0
    for s in range(10):
        z = 5.0 + 10.0 * s
        for k in range(9):
            idx += 1
            t = math.radians(40.0 * k)
            r = 25.0 - 0.005 + 0.03 * math.cos(2.0 * t)
            x, y, nx, ny = r * math.cos(t), r * math.sin(t), math.cos(t), math.sin(t)
            lines.append(f"PT_{idx:03d};SEC_{s+1:02d};{x:.9f};{y:.9f};{z:.9f};{nx:.9f};{ny:.9f};0.000000000")
    return "\n".join(lines) + "\n"


def test_oval_9_points_per_section_never_passes_inconclusive_when_no_opposite_diameters():
    res = run_inspection(SETUP_9, _oval_9pt_text(), "oval_9.txt", SETTINGS, TOL_CUSTOM)
    v = res["verdict"]
    assert v["status"] != "PASS"
    assert v["status"] == "INCONCLUSIVE"
    assert [c for c in v["checked_values"] if c["category"] == "two_point_diameter"] == []
    assert any("opposite" in issue.lower() for issue in v["completeness_issues"])


def test_space_separated_txt_header_and_headerless():
    tr = generate_synthetic_cmm(noise_sigma_mm=0.0, seed=13)
    data = [ln for ln in truth_to_cmm_text(tr, decimals=9).splitlines()
            if ln and not ln.startswith("#") and not ln.startswith("ID;")]
    cells = [ln.split(";") for ln in data]

    with_header = "ID SECTION X Y Z I J K\n" + "\n".join(" ".join(row) for row in cells) + "\n"
    pv = parse_cmm_text(with_header, filename="spaced_header.txt",
                        section_z_hint=[5.0 + 10.0 * s for s in range(10)])
    assert pv.delimiter == " "
    assert pv.accepted_count == 100
    assert pv.rejected_rows == []

    headerless = "\n".join(" ".join(row[2:]) for row in cells) + "\n"  # X Y Z I J K
    pv2 = parse_cmm_text(headerless, filename="spaced_headerless.txt",
                         section_z_hint=[5.0 + 10.0 * s for s in range(10)])
    assert pv2.delimiter == " "
    assert pv2.accepted_count == 100
    assert pv2.derived_section_count == 100
    assert pv2.rejected_rows == []

    res = run_inspection(SETUP_10, with_header, "spaced_header.txt", SETTINGS, TOL_CUSTOM)
    assert res["verdict"]["status"] == "PASS"
    assert res["input"]["delimiter"] == " "


def test_good_part_rotated_90_degrees_is_not_inconclusive():
    # 10 points/section (36 deg spacing): a 90 deg rotation puts points 18 deg
    # from nominal slots; any measurement noise pushes them beyond the 18 deg
    # matching tolerance unless the sampling-grid roll is estimated from X,Y.
    tr = generate_synthetic_cmm(roll_deg=90.0, noise_sigma_mm=0.0005, seed=13)
    text = truth_to_cmm_text(tr, decimals=9)
    res = run_inspection(SETUP_10, text, "rotated_90.txt", SETTINGS, TOL_CUSTOM)
    assert res["verdict"]["status"] == "PASS"
    assert res["matching"]["unmatched_measured"] == []
    assert res["matching"]["unmatched_nominal"] == []
    assert res["matching"]["max_angular_assignment_error_deg"] < 1.0
    assert abs(res["alignment"]["roll_deg"]) > 1.0


def test_only_supplied_iso_286_range_is_stored_no_unopened_sources():
    tbl = load_iso_table()
    assert len(tbl["ranges"]) == 1
    assert (tbl["ranges"][0]["over_mm"], tbl["ranges"][0]["up_to_and_including_mm"]) == (30, 50)
    assert tbl["ranges"][0]["IT_um"] == {"h5": 11, "h6": 16, "h7": 25, "h8": 39, "h11": 160}
    for d in (25.0, 60.0, 100.0):
        with pytest.raises(ToleranceError):
            iso_h_limits(d, "h7", table_verified_by_user=True)
