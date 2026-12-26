"""Probe compensation and IJK direction verification.

There is NO silent default for the measurement point mode:
  * 'surface'        -> coordinates are already on the surface; no compensation.
  * 'probe_centre'   -> external cylinder, surface = centre - r * n_outward.
                        Two outward-normal sources are evaluated and compared:
                        1. IJK direction-verified outward normal (n_ijk, after
                           checking its sign against the declared IJK meaning);
                        2. outward radial normal from the fitted cylinder axis.
                        The IJK-compensated coordinates are used for the verdict
                        only when all accepted points pass the IJK direction check;
                        otherwise the fitted-normal method is used and flagged
                        PROVISIONAL.
  * 'unknown'        -> geometry only, no PASS/FAIL verdict.

IJK interpretation is an explicit setting ('surface_normal' or
'approach_direction'). For an external cylinder scanned radially:
  * surface normal points outward: dot(n_ijk, radial) > 0
  * approach direction points inward toward the axis: dot(n_ijk, radial) < 0
A predominant opposite sign is reported as a sign inconsistency (PROVISIONAL).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .fitting import DegenerateDataError, fit_cylinder
from .geometry import radial_vector_from_axis


@dataclass
class ProbeResult:
    mode: str
    probe_radius_mm: float
    compensated_xyz: np.ndarray
    compensation_applied_mm: float
    ijk_meaning: str
    ijk_present: bool
    ijk_mean_dot_radial: float | None
    ijk_sign_consistent_fraction: float | None
    ijk_sign_warning: str | None
    fitted_diameter_before_compensation_mm: float
    fitted_diameter_mm: float
    # IJK-based vs fitted-normal comparison (SRS 2.4)
    compensation_basis: str
    ijk_direction_check_fraction: float | None
    ijk_points_failed_direction_check: int
    ijk_compensation_available: bool
    ijk_compensation_used: bool
    fitted_normal_compensated_xyz: np.ndarray | None
    ijk_compensated_xyz: np.ndarray | None
    fitted_normal_diameter_mm: float
    ijk_method_diameter_mm: float | None
    method_diameter_difference_um: float | None
    method_mean_point_offset_um: float | None
    method_max_point_offset_um: float | None
    method_comparison_note: str


def compensate_probe(
    measured_xyz: np.ndarray,
    fit_axis_point: np.ndarray,
    fit_axis_dir: np.ndarray,
    fit_radius_mm: float,
    mode: str,
    probe_radius_mm: float = 0.0,
    ijk: np.ndarray | None = None,
    ijk_meaning: str = "surface_normal",
) -> ProbeResult:
    """Return compensated coordinates, IJK diagnostics and method comparison."""
    if mode not in ("surface", "probe_centre", "unknown"):
        raise ValueError("point_mode must be 'surface', 'probe_centre' or 'unknown'")
    if mode == "probe_centre":
        if probe_radius_mm <= 0:
            raise ValueError("A positive probe_radius_mm is required for probe_centre mode")
    else:
        probe_radius_mm = 0.0

    p = np.asarray(measured_xyz, dtype=float)
    rad = radial_vector_from_axis(p, fit_axis_point, fit_axis_dir)
    rad_norm = np.linalg.norm(rad, axis=1, keepdims=True)
    n_out = rad / np.maximum(rad_norm, 1e-12)

    mean_dot = None
    consistent = None
    warning = None
    unit_ijk = None
    valid_mask = None
    if ijk is not None and len(ijk) == len(p):
        arr = np.asarray(ijk, dtype=float)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        valid = norms[:, 0] > 0.5
        if np.any(valid):
            unit_ijk = np.zeros_like(arr)
            unit_ijk[valid] = arr[valid] / norms[valid]
            valid_mask = valid
            dots = np.sum(unit_ijk[valid] * n_out[valid], axis=1)
            mean_dot = float(np.mean(dots))
            expected_sign = 1.0 if ijk_meaning == "surface_normal" else -1.0
            consistent = float(np.mean(np.sign(dots) == expected_sign))
            if consistent < 0.8:
                warning = (
                    f"IJK sign check failed: mean dot(IJK, outward radial) = {mean_dot:+.4f}; "
                    f"only {100 * consistent:.1f}% agree with '{ijk_meaning}' convention. "
                    "Review probe/approach convention; result is PROVISIONAL."
                )
            if mean_dot < -0.99 and mode == "probe_centre":
                warning = (warning or "") + " IJK vectors point inward; compensation uses the fitted cylinder outward normal."

    fitted_normal_xyz = p - probe_radius_mm * n_out if mode == "probe_centre" else p.copy()
    fitted_normal_diameter = 2.0 * (float(fit_radius_mm) - probe_radius_mm)
    compensated = fitted_normal_xyz.copy()
    compensation_basis = "none (surface coordinates)" if mode != "probe_centre" else "fitted cylinder outward normal"
    ijk_used = False
    ijk_available = False
    direction_fraction = None
    n_failed = 0
    ijk_compensated = None
    ijk_diameter = None
    diff_um = None
    mean_off_um = None
    max_off_um = None
    note = (
        "Surface mode: no probe compensation applied; IJK directions are checked only when supplied."
        if mode != "probe_centre" else
        "Fitted-normal method: p_surface = p_centre - r * n_outward(fitted cylinder)."
    )

    if mode == "probe_centre" and unit_ijk is not None and valid_mask is not None and np.all(valid_mask):
        expected_sign = 1.0 if ijk_meaning == "surface_normal" else -1.0
        n_out_ijk = expected_sign * unit_ijk
        outward_dots = np.sum(n_out_ijk * n_out, axis=1)
        ok = outward_dots > 0.0
        direction_fraction = float(np.mean(ok))
        n_failed = int(np.sum(~ok))
        ijk_compensated = p - probe_radius_mm * n_out_ijk
        method_offsets_mm = np.linalg.norm(ijk_compensated - fitted_normal_xyz, axis=1)
        mean_off_um = float(np.mean(method_offsets_mm) * 1000.0)
        max_off_um = float(np.max(method_offsets_mm) * 1000.0)
        try:
            fit_ijk = fit_cylinder(ijk_compensated, nominal_diameter_mm=fitted_normal_diameter,
                                   ijk=None, min_angular_coverage_deg=270.0)
            ijk_diameter = 2.0 * float(fit_ijk.radius)
            diff_um = (ijk_diameter - fitted_normal_diameter) * 1000.0
        except DegenerateDataError as exc:
            note += f" IJK-compensated refit unavailable: {exc}"
        ijk_available = direction_fraction >= 0.8
        if ijk_available and n_failed == 0:
            compensated = ijk_compensated.copy()
            compensation_basis = "IJK direction-verified outward normal"
            ijk_used = True
            note = (
                f"IJK method used (all {len(p)} directions verified against '{ijk_meaning}'): "
                f"p_surface = p_centre - r * n_outward(IJK). "
                f"Comparison with fitted-normal method: diameter difference {diff_um:+.4f} um (IJK - fitted), "
                f"mean/max point offset {mean_off_um:.4f}/{max_off_um:.4f} um."
            )
        elif ijk_available:
            warning = (warning + " " if warning else "") + (
                f"IJK direction check passed for only {direction_fraction * 100:.1f}% of points "
                f"({n_failed} failed); using the fitted-normal method and flagging PROVISIONAL."
            )
            note = (
                f"IJK method compared but not used ({n_failed} direction check failure(s)): "
                f"diameter difference {diff_um:+.4f} um (IJK - fitted), "
                f"mean/max point offset {mean_off_um:.4f}/{max_off_um:.4f} um."
            )
        else:
            note = (
                f"IJK direction check failed ({100 * direction_fraction:.1f}% passed); "
                "fitted-normal compensation retained."
            )
    elif mode == "probe_centre":
        note = (
            "Fitted-normal method used (IJK absent or incomplete): "
            "p_surface = p_centre - r * n_outward(fitted cylinder)."
        )

    final_diameter = ijk_diameter if ijk_used and ijk_diameter is not None else fitted_normal_diameter

    return ProbeResult(
        mode=mode,
        probe_radius_mm=probe_radius_mm,
        compensated_xyz=compensated,
        compensation_applied_mm=probe_radius_mm,
        ijk_meaning=ijk_meaning,
        ijk_present=ijk is not None,
        ijk_mean_dot_radial=mean_dot,
        ijk_sign_consistent_fraction=consistent,
        ijk_sign_warning=warning,
        fitted_diameter_before_compensation_mm=2.0 * float(fit_radius_mm),
        fitted_diameter_mm=final_diameter,
        compensation_basis=compensation_basis,
        ijk_direction_check_fraction=direction_fraction,
        ijk_points_failed_direction_check=n_failed,
        ijk_compensation_available=ijk_available,
        ijk_compensation_used=ijk_used,
        fitted_normal_compensated_xyz=fitted_normal_xyz,
        ijk_compensated_xyz=ijk_compensated,
        fitted_normal_diameter_mm=fitted_normal_diameter,
        ijk_method_diameter_mm=ijk_diameter,
        method_diameter_difference_um=diff_um,
        method_mean_point_offset_um=mean_off_um,
        method_max_point_offset_um=max_off_um,
        method_comparison_note=note,
    )
