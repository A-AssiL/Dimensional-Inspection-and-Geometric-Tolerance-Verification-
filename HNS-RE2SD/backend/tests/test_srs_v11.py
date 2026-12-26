"""SRS v1.1 gap coverage: corrected theoretical points, deviation columns,
per-diameter PASS/FAIL, IJK compensation comparison, citable ISO ranges,
TXT/CSV import-export, side-by-side evaluations and full PDF content."""

from __future__ import annotations

import math
import os
import tempfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from hns_re2sd.cmm_io import export_nominal_csv, export_points_table, parse_cmm_text
from hns_re2sd.geometry import generate_nominal_points, nominal_arrays
from hns_re2sd.pipeline import run_inspection
from hns_re2sd.probe import compensate_probe
from hns_re2sd.synthetic import generate_synthetic_cmm, truth_to_cmm_text
from hns_re2sd.tolerances import ToleranceError, iso_h_limits, load_iso_table

TMP = tempfile.mkdtemp(prefix="hns_srs_v11_")
os.environ["HNS_DB_PATH"] = os.path.join(TMP, "test.db")
os.environ["HNS_REPORT_DIR"] = os.path.join(TMP, "reports")
db.init_db()
client = TestClient(app)

SETUP = {
    "name": "SRS v1.1 Verification Shaft",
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
TOL_CUSTOM = {"kind": "custom", "upper_deviation_um": 25.0, "lower_deviation_um": -25.0}
TOL_H7 = {"kind": "iso_h", "grade": "h7", "iso_table_verified": True}


def _post(settings=None, tol=None, text=None, filename="srs_test.txt"):
    return client.post("/api/inspections", json={
        "setup": SETUP,
        "settings": settings or SETTINGS,
        "tolerance": tol or TOL_CUSTOM,
        "filename": filename,
        "text": text if text is not None else truth_to_cmm_text(
            generate_synthetic_cmm(noise_sigma_mm=0.0002, seed=23)),
    })


def test_nominal_export_csv_and_txt_roundtrip():
    pts = generate_nominal_points(50.0, 100.0, 10, 10, 5.0)
    for fmt, sep in (("csv", ";"), ("txt", ",")):
        r = client.post(f"/api/nominal/export?format={fmt}", json={"setup": SETUP})
        assert r.status_code == 200
        assert f"nominal_points.{fmt}" in r.headers["content-disposition"]
        pv = parse_cmm_text(r.text, f"nominal_points.{fmt}")
        assert pv.delimiter == sep
        assert pv.accepted_count == 100
        assert pv.header_metadata["nominal_diameter_mm"] == 50.0
        assert pv.header_metadata["height_mm"] == 100.0
        assert pv.section_counts == {f"SEC_{i:02d}": 10 for i in range(1, 11)}
        for rec, p in zip(pv.records, pts):
            assert math.isclose(rec.x, p.x, abs_tol=1e-4)
            assert math.isclose(rec.i, p.i, abs_tol=1e-6)


@pytest.mark.parametrize("n_cols", [3, 6, 7])
def test_headerless_files_without_id_and_section_derive_section_from_z(n_cols):
    tr = generate_synthetic_cmm(noise_sigma_mm=0.0001, seed=5)
    rows = []
    for p, ijk in zip(tr.measured_xyz, tr.measured_ijk):
        cells = [f"{v:.6f}" for v in p]
        if n_cols >= 6:
            cells += [f"{v:.6f}" for v in ijk]
        if n_cols == 7:
            cells = [""] + cells
        rows.append(";".join(cells))
    text = "\n".join(rows) + "\n"
    pv = parse_cmm_text(text, "no_id_section.txt",
                        section_z_hint=[5, 15, 25, 35, 45, 55, 65, 75, 85, 95])
    assert pv.accepted_count == 100
    assert pv.derived_section_count == 100
    assert pv.section_counts == {f"SEC_{i:02d}": 10 for i in range(1, 11)}
    assert all(r.id is None and r.section is None for r in pv.records)
    assert all(r.derived_section is not None for r in pv.records)

    res = run_inspection(SETUP, text, "no_id_section.txt", SETTINGS, TOL_CUSTOM)
    assert res["input"]["records_fingerprint_unchanged"] is True
    assert res["verdict"]["status"] == "PASS"
    assert res["verdict"]["completeness_issues"] == []
    assert any("derived from nearest nominal Z" in r for r in res["provisional_reasons"])
    assert res["input"]["derived_section_count"] == 100


def test_corrected_theoretical_points_and_deviation_columns():
    text = truth_to_cmm_text(generate_synthetic_cmm(noise_sigma_mm=0.0002, seed=29))
    res = run_inspection(SETUP, text, "corrected.txt", SETTINGS, TOL_CUSTOM)
    R = np.asarray(res["alignment"]["R"], dtype=float)
    t = np.asarray(res["alignment"]["t"], dtype=float)
    assert len(res["corrected_theoretical_points"]) == 100

    cp = {p["id"]: p for p in res["corrected_theoretical_points"]}
    for row in res["deviations"]["point_rows"]:
        j = row["nominal_index"]
        assert j is not None
        c = cp[row["assigned_nominal_id"]]
        # Corrected theoretical = inverse estimated alignment applied to nominal.
        nom = np.asarray(c["theoretical_xyz_mm"], dtype=float)
        expected = R.T @ (nom - t)
        assert np.allclose(c["corrected_xyz_mm"], expected, atol=1e-9)
        assert np.allclose(
            [row["corrected_x_mm"], row["corrected_y_mm"], row["corrected_z_mm"]],
            c["corrected_xyz_mm"], atol=1e-9)
        assert np.allclose(
            [row["theoretical_x_mm"], row["theoretical_y_mm"], row["theoretical_z_mm"]],
            nom, atol=1e-9)
        # dX,dY,dZ = measured CMM - corrected theoretical; radial deviation along outward normal.
        measured = np.array([row["raw_x_mm"], row["raw_y_mm"], row["raw_z_mm"]])
        assert np.allclose([row["dx_mm"], row["dy_mm"], row["dz_mm"]],
                           measured - expected, atol=1e-9)
        part_dev = np.array([row["part_dx_mm"], row["part_dy_mm"], row["part_dz_mm"]])
        n_part = np.asarray(c["outward_normal_part"], dtype=float)
        assert math.isclose(row["radial_deviation_mm"], float(np.dot(part_dev, n_part)), abs_tol=1e-9)
        assert math.isclose(row["cmm_radial_deviation_mm"],
                            float(np.dot(measured - expected, np.asarray(c["outward_normal_cmm"]))),
                            abs_tol=1e-8)
        assert row["assigned_nominal_id"] is not None
    assert res["input"]["records_fingerprint_unchanged"] is True
    assert len(res["equations_used"]) >= 10
    assert len(res["flowchart_steps"]) >= 8
    assert any("p_corrected_k" in e["equation"] for e in res["equations_used"])


def test_ijk_compensation_used_and_compared_against_fitted_normal():
    tr = generate_synthetic_cmm(probe_centre=True, probe_radius_mm=2.0,
                                noise_sigma_mm=0.0001, seed=11)
    pr = run_inspection(SETUP, truth_to_cmm_text(tr), "probe_ijk.txt", {
        **SETTINGS, "point_mode": "probe_centre", "probe_radius_mm": 2.0,
    }, TOL_CUSTOM)["probe"]
    assert pr["compensation_basis"] == "IJK direction-verified outward normal"
    assert pr["ijk_direction_check_fraction"] == 1.0
    assert pr["ijk_points_failed_direction_check"] == 0
    assert pr["ijk_compensation_used"] is True
    assert abs(pr["ijk_method_diameter_mm"] - 50.0) < 0.001
    assert abs(pr["fitted_normal_diameter_mm"] - 50.0) < 0.001
    assert pr["method_diameter_difference_um"] is not None
    assert abs(pr["method_diameter_difference_um"]) < 1.0
    assert pr["method_mean_point_offset_um"] >= 0.0
    assert pr["method_max_point_offset_um"] >= pr["method_mean_point_offset_um"]
    assert "IJK" in pr["method_comparison_note"] and "fitted-normal" in pr["method_comparison_note"]

    # Direction check failure falls back to fitted-normal, never silently uses wrong IJK.
    fit = __import__("hns_re2sd.fitting", fromlist=["fit_cylinder"]).fit_cylinder(
        tr.measured_xyz, nominal_diameter_mm=50.0, ijk=tr.measured_ijk)
    bad_ijk = -tr.measured_ijk
    pr_bad = compensate_probe(
        tr.measured_xyz, fit.axis_point, fit.axis_dir, fit.radius,
        mode="probe_centre", probe_radius_mm=2.0, ijk=bad_ijk,
        ijk_meaning="surface_normal",
    )
    assert pr_bad.ijk_direction_check_fraction == 0.0
    assert pr_bad.ijk_compensation_used is False
    assert pr_bad.ijk_sign_warning is not None
    assert np.allclose(pr_bad.compensated_xyz, pr_bad.fitted_normal_compensated_xyz)
    assert pr_bad.method_diameter_difference_um is not None

    # Surface mode: no compensation at all.
    surf = generate_synthetic_cmm(probe_centre=True, probe_radius_mm=2.0, noise_sigma_mm=0.0)
    fit_s = __import__("hns_re2sd.fitting", fromlist=["fit_cylinder"]).fit_cylinder(
        surf.measured_xyz, nominal_diameter_mm=50.0)
    pr_s = compensate_probe(
        surf.measured_xyz, fit_s.axis_point, fit_s.axis_dir, fit_s.radius,
        mode="surface", probe_radius_mm=2.0, ijk=surf.measured_ijk,
    )
    assert np.array_equal(pr_s.compensated_xyz, surf.measured_xyz)
    assert pr_s.compensation_applied_mm == 0.0


def test_iso_286_only_supplied_range_stored_other_ranges_blocked():
    tbl = load_iso_table()
    assert "No ISO 286 standard document was opened" in tbl["citable_source"]
    assert len(tbl["ranges"]) == 1
    r = tbl["ranges"][0]
    assert (r["over_mm"], r["up_to_and_including_mm"]) == (30, 50)
    assert set(r["IT_um"]) == {"h5", "h6", "h7", "h8", "h11"}
    # Blocked until explicitly verified by the user in the UI.
    with pytest.raises(ToleranceError, match="not been verified"):
        iso_h_limits(50.0, "h7", table_verified_by_user=False)
    lim = iso_h_limits(50.0, "h7", table_verified_by_user=True)
    assert lim.it_um == 25 and lim.upper_deviation_um == 0 and lim.lower_deviation_um == -25
    assert lim.range_source == r["source"]
    # No other size step may be invented from an unopened source.
    for d in (25.0, 60.0, 100.0, 600.0):
        with pytest.raises(ToleranceError, match="No verified ISO 286 size range"):
            iso_h_limits(d, "h7", table_verified_by_user=True)


def test_per_diameter_pass_fail_and_overall_result():
    # Synthetic noise straddling the h7 upper limit: some diameters FAIL, some PASS.
    tr = generate_synthetic_cmm(diameter_bias_mm=0.0, noise_sigma_mm=0.0005, seed=31)
    r = _post(text=truth_to_cmm_text(tr), tol=TOL_H7, filename="fail_diam.txt")
    assert r.status_code == 200, r.text
    v = r.json()["result"]["verdict"]
    assert v["status"] == "FAIL"
    cv = v["checked_values"]
    assert len(cv) == 10 + 50
    assert all(c["status"] in ("PASS", "FAIL", "INCONCLUSIVE") for c in cv)
    assert any(c["status"] == "FAIL" for c in cv)
    assert any(c["status"] == "PASS" for c in cv)
    assert all((c["status"] == "FAIL") == c["outside_beyond_uncertainty"] for c in cv)

    ok = _post(text=truth_to_cmm_text(generate_synthetic_cmm(
                    diameter_bias_mm=-0.005, noise_sigma_mm=0.0, seed=3)),
               tol=TOL_H7, filename="pass_diam.txt")
    v_ok = ok.json()["result"]["verdict"]
    assert v_ok["status"] == "PASS"
    assert all(c["status"] == "PASS" for c in v_ok["checked_values"])


def test_points_export_csv_and_txt():
    r = _post(filename="points_export.txt")
    iid = r.json()["inspection_id"]
    for fmt, sep in (("csv", ";"), ("txt", ",")):
        e = client.get(f"/api/inspections/{iid}/export/points?format={fmt}")
        assert e.status_code == 200
        assert f"points_{iid}.{fmt}" in e.headers["content-disposition"]
        lines = e.text.strip().splitlines()
        header = lines[2] if fmt == "csv" else lines[2]
        assert sep in header
        for col in ("assigned_nominal_id", "theoretical_x_mm", "corrected_x_mm",
                    "raw_x_mm", "dx_mm", "dy_mm", "dz_mm", "radial_deviation_mm"):
            assert col in header
        assert len(lines) == 3 + 100


def test_pdf_includes_flowchart_theory_all_points_equations_alignment_time_and_comparison():
    fitz = pytest.importorskip("fitz")
    text = truth_to_cmm_text(generate_synthetic_cmm(diameter_bias_mm=0.010,
                                                    noise_sigma_mm=0.0002, seed=37))
    r1 = _post(text=text, tol=TOL_H7, filename="pdf_srs.txt")
    assert r1.status_code == 200, r1.text
    iid = r1.json()["inspection_id"]
    r2 = client.post(f"/api/inspections/{iid}/reevaluate", json={"tolerance": TOL_CUSTOM})
    assert r2.status_code == 200, r2.text

    pdf = client.get(f"/api/inspections/{iid}/pdf")
    assert pdf.status_code == 200
    assert pdf.content[:5] == b"%PDF-"
    doc = fitz.open(stream=pdf.content, filetype="pdf")
    flat = " ".join("\n".join(p.get_text() for p in doc).split())
    # Flowchart & theoretical geometry
    assert "Process Flowchart (Executed Steps)" in flat
    assert "Flowchart" not in flat or "process" in flat.lower() or "decision" in flat.lower()
    assert "Theoretical Geometry and All Generated Points" in flat
    assert "Theoretical nominal cylinder" in flat
    # All 100 generated nominal IDs present in the PDF point table
    for k in range(1, 101):
        assert f"PT_{k:03d}" in flat
    # Equations really used, alignment details, calculation time
    assert "Equations Really Used (Code Traceability)" in flat
    assert "p_corrected_k" in flat
    assert "Geometric least-squares cylinder fit" in flat
    assert "4x4 transform" in flat
    assert "Inverse alignment" in flat
    assert "Calculation time" in flat
    assert "Jacobian condition" in flat
    # Corrected and measured point columns
    assert "Corrected theoretical points" in flat
    assert "Radial dev." in flat  # readable point-deviation column label
    # Side-by-side original vs alternative evaluation
    assert "Original and alternative evaluations side by side" in flat
    assert "Evaluation #1" in flat and "Evaluation #2" in flat
    assert "FAIL" in flat and "PASS" in flat
    # Per-diameter statuses
    assert "Per-section diameters (each checked against the limits)" in flat
    assert "Two-point diameters (50 opposite pairs, each checked against the limits)" in flat


def test_export_points_table_helper_writes_exact_raw_values(tmp_path):
    row = {"line_no": 6, "raw_id": "A", "raw_section": None,
           "assigned_nominal_id": "PT_001", "assigned_section": "SEC_01",
           "theoretical_x_mm": 25.0, "theoretical_y_mm": 0.0, "theoretical_z_mm": 5.0,
           "corrected_x_mm": 26.23660610812599, "corrected_y_mm": -0.7719108764309602,
           "corrected_z_mm": 5.4650245273912486,
           "raw_x_mm": 26.236825123456789, "raw_y_mm": -0.771667, "raw_z_mm": 5.465249,
           "dx_mm": 0.000218891874, "dy_mm": 0.000243876430, "dz_mm": 0.000224472608,
           "radial_deviation_mm": 0.000219476798, "part_x_mm": 25.000219,
           "part_y_mm": 0.000244, "part_z_mm": 5.000222, "radial_mm": 25.000219,
           "radial_residual_mm": 0.000278, "axial_residual_mm": 0.000222,
           "flagged_outlier": False}
    p = export_points_table([row], tmp_path / "points.csv")
    content = p.read_text(encoding="utf-8")
    assert repr(row["raw_x_mm"]) in content  # raw coordinate stored at full double precision
    assert "PT_001" in content
