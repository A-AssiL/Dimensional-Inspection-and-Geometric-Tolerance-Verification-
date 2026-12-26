"""Pure end-to-end inspection pipeline (no web or database dependencies)."""

from __future__ import annotations

import time
from dataclasses import asdict
from typing import Any, Mapping

import numpy as np

from . import __version__
from .cmm_io import ImportPreview, parse_cmm_text
from .deviations import compute_deviations
from .fitting import DegenerateDataError, compute_alignment, fit_cylinder
from .geometry import generate_nominal_points, nominal_arrays, transform_points
from .matching import match_points_to_nominal
from .probe import compensate_probe
from .tolerances import (
    DEFAULT_CRITERION_TEXT,
    ToleranceError,
    custom_limits,
    evaluate_verdict,
    iso_h_limits,
)


class InspectionError(ValueError):
    """Validation or evaluation error that must be shown to the user."""


# Equations actually executed by this pipeline (rendered in the PDF report).
EQUATIONS_USED: list[dict[str, str]] = [
    {
        "name": "Nominal cylinder geometry",
        "equation": "z_s = m + s*(L - 2m)/(S - 1); theta_k = start_angle + 360*k/P; "
                    "p_k = (R cos theta_k, R sin theta_k, z_s); n_k = (cos theta_k, sin theta_k, 0); R = D/2",
        "used_in": "geometry.generate_nominal_points",
        "result_fields": "nominal_points, corrected_theoretical_points[].theoretical_xyz_mm",
    },
    {
        "name": "Geometric least-squares cylinder fit",
        "equation": "min_{d,a,R} sum_i ( ||(p_i - a) x d|| - R )^2,  d = normalize([ux, uy, 1]), a = [ax, ay, 0]",
        "used_in": "fitting.fit_cylinder (scipy.optimize.least_squares)",
        "result_fields": "fit.axis_direction, fit.axis_point_at_z0_mm, fit.radius_mm, fit.radial_residuals_mm",
    },
    {
        "name": "Robust outlier flagging (soft_l1, no deletion)",
        "equation": "|r_rob| > max(5*sigma_rob, 0.02 mm) OR |r_LS - r_rob| > max(3*sigma_rob, 0.01 mm)",
        "used_in": "fitting.fit_cylinder.diagnostics",
        "result_fields": "fit.diagnostics.n_flagged_outliers, point_rows[].flagged_outlier",
    },
    {
        "name": "Tilt alignment",
        "equation": "R_align = Rodrigues(fitted axis d -> +Z); q = R_align @ p + t; t_xy = [-R_align @ a]_xy",
        "used_in": "geometry.rotation_matrix_aligning, fitting.compute_alignment",
        "result_fields": "alignment.R, alignment.t, alignment.transform_4x4",
    },
    {
        "name": "Corrected theoretical points (inverse estimated alignment)",
        "equation": "p_corrected_k = R_align^T (p_nominal_k - t); n_corrected_k = R_align^T n_k "
                    "(nominal geometry moved into the measured CMM frame; measured data never modified)",
        "used_in": "pipeline.run_inspection, deviations.compute_deviations",
        "result_fields": "corrected_theoretical_points[].corrected_xyz_mm, point_rows[].corrected_*",
    },
    {
        "name": "Probe compensation — IJK direction-verified method",
        "equation": "direction check: sign(dot(IJK, outward radial from fitted axis)) == +1 (surface_normal) / -1 "
                    "(approach_direction); p_surface = p_centre - r * n_outward(IJK); D = geometric fit of p_surface",
        "used_in": "probe.compensate_probe",
        "result_fields": "probe.ijk_compensation_used, probe.ijk_method_diameter_mm, probe.compensated_xyz",
    },
    {
        "name": "Probe compensation — fitted-normal method (comparison)",
        "equation": "p_surface = p_centre - r * n_outward(fitted cylinder); D = D_centre - 2r; "
                    "report D_IJK - D_fitted and mean/max ||p_IJK - p_fitted||",
        "used_in": "probe.compensate_probe",
        "result_fields": "probe.fitted_normal_diameter_mm, probe.method_diameter_difference_um, "
                         "probe.method_mean_point_offset_um, probe.method_max_point_offset_um",
    },
    {
        "name": "One-to-one point matching",
        "equation": "min assignment cost = |z_meas - z_nom| + R_nom * radians(d_angle), "
                    "admissible if dz <= section_tolerance and d_angle <= 18 deg (Hungarian algorithm)",
        "used_in": "matching.match_points_to_nominal",
        "result_fields": "matching.measured_to_nominal, matching.unmatched_*, matching.ambiguous_measured",
    },
    {
        "name": "Point deviations against corrected theoretical points",
        "equation": "dX,dY,dZ = p_measured_CMM - p_corrected; radial_deviation = (q_surface - p_nominal) . n_k; "
                    "e_rad = hypot(q_x, q_y) - R_fit_surface; e_axial = q_z - z_s",
        "used_in": "deviations.compute_deviations",
        "result_fields": "point_rows[].dx_mm, dy_mm, dz_mm, radial_deviation_mm, radial_residual_mm, axial_residual_mm",
    },
    {
        "name": "Diameters",
        "equation": "D_section = 2 * mean(r_i) over matched points of the section; D_2pt = r_A + r_B "
                    "for opposite nominal slots (~180 deg); r_i = hypot(q_x, q_y)",
        "used_in": "deviations.compute_deviations",
        "result_fields": "deviations.section_diameters, deviations.two_point_diameters",
    },
    {
        "name": "Size comparison grid and verdict",
        "equation": "D_cmp = round(D, 1e-6 mm) (half away from zero), L_cmp = round(limits, 1e-6 mm); "
                    "margin = min(D_cmp - lo_cmp, hi_cmp - D_cmp); "
                    "FAIL if margin < -U; else INCONCLUSIVE if U > 0 and margin <= U; else PASS "
                    "(U = 0 -> inclusive limits)",
        "used_in": "tolerances.evaluate_verdict, pipeline completeness override",
        "result_fields": "verdict.status, verdict.checked_values[].status, verdict.completeness_issues",
    },
]


def _flowchart_steps(
    accepted: int, rejected: int, derived_sections: int, probe_basis: str, ijk_used: bool,
    matched: int, unmatched: int, completeness_issues: int, status: str,
) -> list[dict[str, str]]:
    """Executed pipeline steps for the PDF flowchart (no imaginary branches)."""
    return [
        {"kind": "process", "text": f"1. Parse CMM text (TXT/CSV), SHA-256, keep raw coordinates unchanged\n{accepted} accepted, {rejected} rejected"},
        {"kind": "decision", "text": f"2. Rejected rows? {'YES - explicitly confirmed, excluded' if rejected else 'NO'} "
                                     f"| SECTION missing? {'YES - derived from Z' if derived_sections else 'NO'}"},
        {"kind": "process", "text": "3. Generate nominal cylinder geometry (D, L, S, P, margin, start angle)\n5-parameter geometric LS cylinder fit + degeneracy gates"},
        {"kind": "process", "text": "4. Estimate rigid alignment (tilt, axis offset, axial datum, roll)\nInvert to obtain corrected theoretical points in CMM frame"},
        {"kind": "decision", "text": f"5. Probe mode: {probe_basis}\nIJK compensation used: {'YES' if ijk_used else 'NO'} (both methods compared)"},
        {"kind": "process", "text": "6. One-to-one Hungarian matching + point deviations (dX,dY,dZ, radial)\nSection & two-point diameters, residuals"},
        {"kind": "decision", "text": f"7. Completeness defects: {completeness_issues} (unmatched: {unmatched})\nMissing/unmatched/ambiguous/rejected never allow PASS"},
        {"kind": "process", "text": f"8. ISO 286 / custom size check on 1e-6 mm grid (U guard band)\nVERDICT: {status}"},
        {"kind": "process", "text": "9. Immutable evaluation history + engineering PDF report"},
    ]


def _records_fingerprint(preview: ImportPreview) -> str:
    """Fingerprint of accepted original coordinate values (for immutability proof)."""
    import hashlib

    h = hashlib.sha256()
    for r in preview.records:
        h.update(f"{r.line_no}:{r.x!r},{r.y!r},{r.z!r};".encode("ascii"))
    return h.hexdigest()


def _jsonify(obj: Any) -> Any:
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, (np.floating, np.integer)):
        return obj.item()
    if hasattr(obj, "__dataclass_fields__"):
        return {k: _jsonify(v) for k, v in asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: _jsonify(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonify(v) for v in obj]
    return obj


def run_inspection(
    setup: Mapping[str, Any],
    raw_text: str,
    filename: str,
    settings: Mapping[str, Any],
    tolerance_spec: Mapping[str, Any],
) -> dict[str, Any]:
    """Run one complete inspection from raw CMM text; never modifies raw_text."""
    t0 = time.perf_counter()
    diameter = float(setup["nominal_diameter_mm"])
    length = float(setup["length_mm"])
    sections = int(setup["sections"])
    pps = int(setup["points_per_section"])
    margin = float(setup.get("margin_mm", 5.0))
    start_angle = float(setup.get("start_angle_deg", 0.0))

    nominal = generate_nominal_points(diameter, length, sections, pps, margin, start_angle)
    na = nominal_arrays(nominal)
    section_names = sorted({p.section for p in nominal})
    unique_z = {p.section: p.z for p in nominal}
    nominal_section_z = np.array([unique_z[s] for s in section_names], dtype=float)
    nominal_theta_per_section = np.array([p.theta_deg for p in nominal], dtype=float)
    spacing = float(np.min(np.diff(np.sort(np.unique(nominal_section_z)))))

    preview = parse_cmm_text(
        raw_text, filename=filename, expected_radius_mm=diameter / 2.0,
        section_z_hint=list(nominal_section_z),
    )
    fingerprint_before = _records_fingerprint(preview)
    warnings = list(preview.warnings)
    provisional_reasons: list[str] = []
    # Completeness defects that must NEVER allow a PASS verdict (overridden to INCONCLUSIVE).
    blocking_issues: list[str] = []
    if preview.derived_section_count:
        provisional_reasons.append(
            f"Section label derived from nearest nominal Z for {preview.derived_section_count} row(s) "
            "(input file has no SECTION column; raw coordinates unchanged)."
        )

    # Header metadata confirmation and count checks.
    hdr = preview.header_metadata
    if hdr["units"] and not str(hdr["units"]).strip().lower().startswith("mm"):
        warnings.append(f"Header declares units '{hdr['units']}'; internal calculations assume mm. Confirm units.")
        provisional_reasons.append("Header unit declaration is not mm.")
    if hdr["nominal_diameter_mm"] is not None and abs(float(hdr["nominal_diameter_mm"]) - diameter) > 1e-6:
        warnings.append(f"Header nominal diameter {hdr['nominal_diameter_mm']} mm differs from setup {diameter} mm.")
        provisional_reasons.append("Header nominal diameter differs from setup.")
    if hdr["height_mm"] is not None and abs(float(hdr["height_mm"]) - length) > 1e-6:
        warnings.append(f"Header height {hdr['height_mm']} mm differs from setup length {length} mm.")
        provisional_reasons.append("Header height differs from setup.")
    expected_total = sections * pps
    if preview.header_metadata["strategy_total_points"] and int(preview.header_metadata["strategy_total_points"]) != preview.accepted_count:
        warnings.append(
            f"Header strategy declares {preview.header_metadata['strategy_total_points']} points; "
            f"file contains {preview.accepted_count} accepted points."
        )
    if preview.accepted_count != expected_total:
        warnings.append(
            f"Expected {expected_total} unique points from setup, found {preview.accepted_count}."
        )
        if preview.accepted_count < expected_total:
            blocking_issues.append(
                f"missing points: {expected_total - preview.accepted_count} of {expected_total} expected point(s) absent"
            )
        else:
            blocking_issues.append(
                f"point count mismatch: {preview.accepted_count} accepted vs {expected_total} expected"
            )
    expected_sec_counts = {s: pps for s in section_names}
    section_mismatches: list[str] = []
    for sec in section_names:
        cnt = preview.section_counts.get(sec, 0)
        if cnt != pps:
            section_mismatches.append(f"{sec}: {cnt}/{pps}")
    for sec, cnt in preview.section_counts.items():
        if sec in expected_sec_counts and cnt != expected_sec_counts[sec]:
            warnings.append(f"Section {sec} has {cnt} points; expected {pps}.")
    if section_mismatches:
        blocking_issues.append("section point counts differ from setup (" + ", ".join(section_mismatches) + ")")
    unknown_sections = [s for s in preview.section_counts if s not in expected_sec_counts and s != "(unassigned)"]
    if unknown_sections:
        warnings.append(f"Unexpected section labels: {', '.join(unknown_sections)}")

    if preview.rejected_rows:
        if not settings.get("allow_rejected_rows", False):
            raise InspectionError(
                f"{len(preview.rejected_rows)} row(s) rejected. Explicitly confirm processing with rejected rows to continue."
            )
        provisional_reasons.append(
            f"{len(preview.rejected_rows)} rejected row(s) excluded from evaluation "
            "(exclusion explicitly confirmed by the user; rejected rows are listed for traceability)."
        )
        blocking_issues.append(f"{len(preview.rejected_rows)} rejected row(s) excluded from evaluation")

    if not settings.get("header_confirmed", False):
        provisional_reasons.append("Header metadata not confirmed by user.")

    if len(preview.records) < 8:
        raise InspectionError("Too few accepted points to fit a cylinder.")

    xyz = np.array([[r.x, r.y, r.z] for r in preview.records], dtype=float)
    ids = [r.id for r in preview.records]
    has_ijk = all(r.i is not None and r.j is not None and r.k is not None for r in preview.records)
    ijk = np.array([[r.i, r.j, r.k] for r in preview.records], dtype=float) if has_ijk else None

    # No default point mode or probe radius: an unselected/unconfirmed mode never yields PASS/FAIL.
    point_mode = settings.get("point_mode")
    if point_mode is not None and point_mode not in ("surface", "probe_centre", "unknown"):
        raise InspectionError("point_mode must be 'surface', 'probe_centre' or 'unknown'")
    surface_confirmed = bool(settings.get("surface_confirmed", False))
    probe_radius_raw = settings.get("probe_radius_mm")
    probe_radius = float(probe_radius_raw) if probe_radius_raw is not None else 0.0

    # Geometry compensation follows the selected mode whenever it is unambiguously defined.
    if point_mode == "probe_centre" and probe_radius > 0:
        compensation_mode = "probe_centre"
    elif point_mode == "surface":
        compensation_mode = "surface"
    else:
        compensation_mode = "unknown"

    # Verdict eligibility: mode must be selected, confirmed, and probe radius valid when needed.
    not_evaluated_reason: str | None = None
    if point_mode is None:
        not_evaluated_reason = (
            "Point mode not selected: no PASS/FAIL issued. Select and confirm surface or probe-centre mode."
        )
    elif point_mode == "unknown":
        not_evaluated_reason = "Point mode is 'unknown': geometry only, no PASS/FAIL verdict."
    elif not surface_confirmed:
        not_evaluated_reason = (
            f"Point mode '{point_mode}' has not been confirmed by the user: no PASS/FAIL issued."
        )
    elif point_mode == "probe_centre" and probe_radius <= 0:
        not_evaluated_reason = (
            "Probe radius is required and must be > 0 for probe-centre mode: no PASS/FAIL issued."
        )
    if not_evaluated_reason is not None:
        provisional_reasons.append(not_evaluated_reason)

    ijk_meaning = settings.get("ijk_meaning", "surface_normal")
    if ijk_meaning not in ("surface_normal", "approach_direction", "unused"):
        raise InspectionError("ijk_meaning must be 'surface_normal', 'approach_direction' or 'unused'")

    try:
        fit = fit_cylinder(
            xyz, nominal_diameter_mm=diameter, ijk=ijk,
            min_angular_coverage_deg=float(settings.get("min_angular_coverage_deg") or 270.0),
        )
    except DegenerateDataError as exc:
        raise InspectionError(f"Refused to evaluate degenerate data: {exc}") from exc

    axial_mode = settings.get("axial_datum_mode", "first_section_convention")
    datum_xyz = settings.get("end_face_datum_xyz")
    datum_z = settings.get("end_face_nominal_z_mm")
    known_start = settings.get("known_start_angle_deg")
    first_point = xyz[0] if (known_start is not None and settings.get("first_measured_point_is_start", False)) else None
    alignment = compute_alignment(
        fit, xyz, nominal_first_section_z_mm=float(nominal_section_z[0]),
        axial_datum_mode=axial_mode,
        end_face_datum_xyz=np.array(datum_xyz, dtype=float) if datum_xyz is not None else None,
        end_face_nominal_z_mm=float(datum_z) if datum_z is not None else None,
        known_start_angle_deg=float(known_start) if known_start is not None else None,
        measured_first_point_xyz=first_point,
        section_spacing_mm=spacing,
        grid_points_per_section=pps,
        grid_start_angle_deg=start_angle,
    )
    if alignment.axial_is_convention:
        provisional_reasons.append(
            f"Axial translation is a convention ('{axial_mode}'), not a measured end-face datum."
        )
    if alignment.roll_source == "sampling_grid_estimate":
        provisional_reasons.append(
            f"Roll about Z ({alignment.roll_deg:+.3f} deg) estimated from the measurement sampling grid "
            "using X,Y only (modulo angular point spacing); not a physical angular datum (PROVISIONAL)."
        )
    elif alignment.roll_is_convention:
        provisional_reasons.append("Roll about Z is fixed by convention (0 deg), not measured.")
    if fit.diagnostics["n_flagged_outliers"]:
        provisional_reasons.append(
            f"{fit.diagnostics['n_flagged_outliers']} point(s) flagged as outliers; retained in the verdict."
        )

    probe = compensate_probe(
        xyz, fit.axis_point, fit.axis_dir, fit.radius,
        mode=compensation_mode, probe_radius_mm=(probe_radius if compensation_mode == "probe_centre" else 0.0),
        ijk=None if ijk_meaning == "unused" else ijk,
        ijk_meaning=ijk_meaning,
    )
    if probe.ijk_sign_warning:
        provisional_reasons.append(probe.ijk_sign_warning)
    if probe.mode == "probe_centre" and not probe.ijk_compensation_used:
        provisional_reasons.append(
            "Probe compensation uses the fitted-normal method; "
            "IJK-based compensation was not applied (direction check or data availability)."
        )

    part_compensated = transform_points(probe.compensated_xyz, alignment.R, alignment.t)
    # Corrected theoretical points: nominal points mapped into the measured CMM
    # frame by the inverse of the estimated alignment (p_corr = R^T (p_nom - t)).
    # These are computed from nominal geometry, never from or into measured data.
    corrected_theoretical_xyz = transform_points(na["xyz"], alignment.R.T, -alignment.R.T @ alignment.t)
    corrected_normals = na["ijk"] @ alignment.R
    matched = match_points_to_nominal(
        part_compensated, na["xyz"], nominal_theta_per_section, na["xyz"][:, 2],
        nominal_ids=na["ids"], measured_ids=ids,
        section_tolerance_mm=(float(settings["section_tolerance_mm"])
                              if settings.get("section_tolerance_mm") is not None else spacing / 2.0),
    )
    if matched.unmatched_measured or matched.unmatched_nominal:
        provisional_reasons.append(
            f"Matching incomplete: {len(matched.unmatched_measured)} measured and "
            f"{len(matched.unmatched_nominal)} nominal slot(s) unmatched."
        )
        if matched.unmatched_measured:
            blocking_issues.append(f"{len(matched.unmatched_measured)} measured point(s) unmatched to nominal slots")
        if matched.unmatched_nominal:
            blocking_issues.append(f"{len(matched.unmatched_nominal)} nominal slot(s) without a measured point")
    if matched.ambiguous_measured:
        provisional_reasons.append(f"{len(matched.ambiguous_measured)} ambiguous point assignment(s).")
        blocking_issues.append(f"{len(matched.ambiguous_measured)} ambiguous point assignment(s)")

    deviations = compute_deviations(
        part_compensated, na["xyz"], nominal_theta_per_section, na["sections"], na["ids"],
        na["xyz"][:, 2], section_names, matched.measured_to_nominal,
        probe.fitted_diameter_mm / 2.0, fit.outlier_mask,
        measured_xyz=xyz, corrected_theoretical_xyz=corrected_theoretical_xyz,
        nominal_ijk=na["ijk"], alignment_R=alignment.R,
    )
    if not deviations.two_point_diameters:
        blocking_issues.append(
            "no opposite two-point diameters available (e.g. odd number of points per section or "
            "missing opposite slots): ovality/directional size cannot be verified, so PASS is withheld"
        )

    # Attach original imported coordinates to point rows for full traceability.
    for row in deviations.point_rows:
        idx = row["measured_index"]
        rec = preview.records[idx]
        row.update({
            "line_no": rec.line_no,
            "raw_id": rec.id,
            "raw_section": rec.section,
            "raw_x_mm": rec.x,
            "raw_y_mm": rec.y,
            "raw_z_mm": rec.z,
        })

    uncertainty_um = float(tolerance_spec.get("uncertainty_um") or 0.0)
    if not_evaluated_reason is not None:
        verdict_payload: dict[str, Any] = {
            "status": "NOT_EVALUATED",
            "reason": not_evaluated_reason,
            "criterion": DEFAULT_CRITERION_TEXT,
            "limits": None,
            "uncertainty_um": uncertainty_um,
            "checked_values": [],
            "causing_values": [],
            "provisional": True,
        }
    else:
        try:
            if tolerance_spec.get("kind") == "iso_h":
                limits = iso_h_limits(
                    diameter, tolerance_spec["grade"],
                    table_verified_by_user=bool(tolerance_spec.get("iso_table_verified", False)),
                )
            elif tolerance_spec.get("kind") == "custom":
                limits = custom_limits(
                    diameter,
                    float(tolerance_spec["upper_deviation_um"]),
                    float(tolerance_spec["lower_deviation_um"]),
                )
            else:
                raise ToleranceError("Tolerance specification is required: 'iso_h' or 'custom'")
            verdict_obj = evaluate_verdict(
                limits,
                [s.diameter_mm for s in deviations.section_diameters],
                [t.diameter_mm for t in deviations.two_point_diameters],
                uncertainty_um=uncertainty_um,
                include_fitted_diameter=bool(tolerance_spec.get("include_fitted_diameter", False)),
                fitted_diameter_mm=deviations.fitted_diameter_mm,
                criterion=str(tolerance_spec.get("criterion") or DEFAULT_CRITERION_TEXT),
                provisional=bool(provisional_reasons or blocking_issues),
            )
            verdict_payload = _jsonify(verdict_obj)
        except ToleranceError as exc:
            raise InspectionError(str(exc)) from exc

    # Missing, unmatched, ambiguous or rejected data must NEVER produce PASS.
    verdict_payload["completeness_issues"] = list(blocking_issues)
    if blocking_issues and verdict_payload["status"] == "PASS":
        verdict_payload["overridden_from"] = "PASS"
        verdict_payload["status"] = "INCONCLUSIVE"
        verdict_payload["provisional"] = True
        verdict_payload["reason"] = (
            "INCONCLUSIVE: data completeness is not demonstrated ("
            + "; ".join(blocking_issues)
            + "). A PASS is not allowed with missing, unmatched, ambiguous or rejected data. "
            "Candidate size check before this override: " + str(verdict_payload["reason"])
        )
        if not any("PASS withheld" in r for r in provisional_reasons):
            provisional_reasons.append(
                "PASS withheld because of incomplete data: " + "; ".join(blocking_issues)
            )
    elif blocking_issues and verdict_payload["status"] == "NOT_EVALUATED":
        verdict_payload["provisional"] = True
    if blocking_issues and not any(r.startswith("Data completeness issues") for r in provisional_reasons):
        provisional_reasons.append("Data completeness issues: " + "; ".join(blocking_issues))

    fingerprint_after = _records_fingerprint(preview)
    if fingerprint_before != fingerprint_after:
        raise RuntimeError("Imported coordinate immutability check FAILED")

    elapsed = time.perf_counter() - t0
    return {
        "version": __version__,
        "calculation_time_s": elapsed,
        "part": {"name": setup.get("name", "Unnamed part"), **{k: setup[k] for k in
                 ("nominal_diameter_mm", "length_mm", "sections", "points_per_section")}},
        "setup": dict(setup),
        "settings": dict(settings),
        "tolerance_spec": dict(tolerance_spec),
        "input": {
            "filename": preview.filename,
            "sha256": preview.sha256,
            "raw_bytes": preview.raw_bytes,
            "records_fingerprint": fingerprint_before,
            "records_fingerprint_unchanged": True,
            "delimiter": preview.delimiter,
            "decimal_comma": preview.decimal_comma,
            "header_metadata": preview.header_metadata,
            "column_mapping": preview.column_mapping,
            "detected_columns": preview.detected_columns,
            "accepted_count": preview.accepted_count,
            "derived_section_count": preview.derived_section_count,
            "rejected_rows": [asdict(r) for r in preview.rejected_rows],
            "warnings": warnings,
            "section_counts": preview.section_counts,
        },
        "fit": {
            "axis_direction": fit.axis_dir.tolist(),
            "axis_point_at_z0_mm": fit.axis_point.tolist(),
            "radius_mm": fit.radius,
            "fitted_diameter_mm": 2.0 * fit.radius,
            "radial_residuals_mm": fit.radial_residuals.tolist(),
            "rms_residual_mm": fit.rms_residual,
            "max_abs_residual_mm": fit.max_abs_residual,
            "jacobian_condition": fit.jacobian_condition,
            "singular_values": fit.singular_values.tolist(),
            "angular_coverage_deg": fit.angular_coverage_deg,
            "max_angular_gap_deg": fit.max_angular_gap_deg,
            "axial_span_mm": fit.axial_span_mm,
            "tilt_total_deg": fit.tilt_total_deg,
            "axis_offset_at_z0_mm": fit.axis_offset_at_z0_mm,
            "n_points": fit.n_points,
            "optimizer_success": fit.optimizer_success,
            "init_source": fit.init_source,
            "diagnostics": fit.diagnostics,
        },
        "alignment": {
            "R": alignment.R.tolist(),
            "t": alignment.t.tolist(),
            "transform_4x4": alignment.transform_4x4.tolist(),
            "tilt_x_deg": alignment.tilt_x_deg,
            "tilt_y_deg": alignment.tilt_y_deg,
            "tilt_total_deg": alignment.tilt_total_deg,
            "axis_offset_mm": alignment.axis_offset_mm,
            "axial_datum_mode": alignment.axial_datum_mode,
            "roll_deg": alignment.roll_deg,
            "roll_is_convention": alignment.roll_is_convention,
            "roll_source": alignment.roll_source,
            "axial_is_convention": alignment.axial_is_convention,
        },
        "probe": {
            "mode": probe.mode,
            "selected_point_mode": point_mode,
            "surface_confirmed": surface_confirmed,
            "probe_radius_input_mm": probe_radius_raw,
            "probe_radius_mm": probe.probe_radius_mm,
            "compensation_applied_mm": probe.compensation_applied_mm,
            "compensation_basis": probe.compensation_basis,
            "ijk_meaning": probe.ijk_meaning,
            "ijk_present": probe.ijk_present,
            "ijk_mean_dot_radial": probe.ijk_mean_dot_radial,
            "ijk_sign_consistent_fraction": probe.ijk_sign_consistent_fraction,
            "ijk_direction_check_fraction": probe.ijk_direction_check_fraction,
            "ijk_points_failed_direction_check": probe.ijk_points_failed_direction_check,
            "ijk_compensation_available": probe.ijk_compensation_available,
            "ijk_compensation_used": probe.ijk_compensation_used,
            "ijk_sign_warning": probe.ijk_sign_warning,
            "fitted_normal_diameter_mm": probe.fitted_normal_diameter_mm,
            "ijk_method_diameter_mm": probe.ijk_method_diameter_mm,
            "method_diameter_difference_um": probe.method_diameter_difference_um,
            "method_mean_point_offset_um": probe.method_mean_point_offset_um,
            "method_max_point_offset_um": probe.method_max_point_offset_um,
            "method_comparison_note": probe.method_comparison_note,
            "fitted_diameter_before_compensation_mm": probe.fitted_diameter_before_compensation_mm,
            "fitted_diameter_mm": probe.fitted_diameter_mm,
        },
        "matching": _jsonify(matched),
        "deviations": _jsonify(deviations),
        "nominal_points": _jsonify(nominal),
        "corrected_theoretical_points": [
            {
                "id": p.id,
                "section": p.section,
                "theta_deg": p.theta_deg,
                "theoretical_xyz_mm": [float(p.x), float(p.y), float(p.z)],
                "corrected_xyz_mm": corrected_theoretical_xyz[k].tolist(),
                "outward_normal_part": [float(p.i), float(p.j), float(p.k)],
                "outward_normal_cmm": corrected_normals[k].tolist(),
            }
            for k, p in enumerate(nominal)
        ],
        "equations_used": EQUATIONS_USED,
        "flowchart_steps": _flowchart_steps(
            accepted=preview.accepted_count, rejected=len(preview.rejected_rows),
            derived_sections=preview.derived_section_count,
            probe_basis=probe.compensation_basis,
            ijk_used=probe.ijk_compensation_used,
            matched=len(matched.measured_to_nominal),
            unmatched=len(matched.unmatched_measured) + len(matched.unmatched_nominal),
            completeness_issues=len(blocking_issues),
            status=verdict_payload["status"],
        ),
        "verdict": verdict_payload,
        "provisional": bool(provisional_reasons),
        "provisional_reasons": provisional_reasons,
        "assumptions": [
            "Internal length unit: mm; tolerances displayed in um.",
            "Nominal cylinder axis is +Z with bottom face at z = 0.",
            f"Nominal section z positions: {[float(z) for z in nominal_section_z]} mm (margin {margin:g} mm).",
            "Side-surface points cannot determine axial translation or roll about Z; "
            "these are fixed by the stated explicit convention and are not measured datums.",
            "IJK vectors are interpreted according to the explicit setting and their sign is verified.",
            "Two-point diameters are the sum of radial distances of opposite points from the part Z axis.",
            "Size comparison is performed after rounding diameters and limits to 1e-6 mm (half away from zero); "
            "limits are inclusive for U = 0 and a U guard band yields INCONCLUSIVE.",
            "A PASS verdict requires a selected and confirmed point mode and complete, one-to-one matched data; "
            "missing, unmatched, ambiguous or rejected points force INCONCLUSIVE.",
            "Corrected theoretical points are nominal points transformed by the inverse estimated alignment "
            "(R^T (p_nom - t)) into the measured CMM frame; they depend on the stated axial/roll conventions "
            "and never modify measured coordinates.",
            "Probe-centre compensation evaluates both the IJK direction-verified normal and the fitted-cylinder "
            "outward normal and reports their difference; surface-mode points receive no probe compensation.",
        ],
    }
