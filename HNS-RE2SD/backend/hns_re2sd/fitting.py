"""Least-squares cylinder fitting, datum alignment and degeneracy checks.

The fitted cylinder has 5 free parameters:
    axis direction d = normalize([ux, uy, 1])   (tilt relative to nominal +Z)
    axis point a = [ax, ay, 0]                   (axis intersection with z = 0)
    radius R > 0
The axial coordinate of 'a' is deliberately not fitted: side-surface points
cannot determine translation along the axis.

Residual model (orthogonal radial distance):
    r_i = ||(p_i - a) x d|| - R
The cylindrical diameter comes from 2*R of this geometric fit, NEVER from
rigid point-to-point registration to nominal points.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import least_squares

from .geometry import rotation_matrix_aligning


class DegenerateDataError(ValueError):
    """Raised when the data cannot support a valid cylinder fit."""


@dataclass
class CylinderFit:
    axis_dir: np.ndarray  # unit vector in CMM frame
    axis_point: np.ndarray  # point on axis at z = 0 in CMM frame
    radius: float  # mm (fitted surface or probe-centre radius)
    radial_residuals: np.ndarray  # signed, mm
    robust_radial_residuals: np.ndarray  # for outlier flagging only
    outlier_mask: np.ndarray  # bool, flagged outliers (NOT removed)
    jacobian_condition: float
    singular_values: np.ndarray
    rms_residual: float
    max_abs_residual: float
    angular_coverage_deg: float
    max_angular_gap_deg: float
    axial_span_mm: float
    tilt_total_deg: float
    axis_offset_at_z0_mm: float
    n_points: int
    optimizer_success: bool
    init_source: str
    diagnostics: dict[str, object] = field(default_factory=dict)


@dataclass
class Alignment:
    R: np.ndarray  # 3x3, measured -> part
    t: np.ndarray  # 3, measured -> part
    tilt_x_deg: float
    tilt_y_deg: float
    tilt_total_deg: float
    axis_offset_mm: float  # perpendicular axis offset in CMM frame
    axial_datum_mode: str
    roll_deg: float
    roll_is_convention: bool
    roll_source: str = "convention"  # convention | start_angle_datum | sampling_grid_estimate
    axial_is_convention: bool = True
    transform_4x4: np.ndarray = field(default_factory=lambda: np.eye(4))


def _orthonormal_basis(d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    ref = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(d, ref)
    u /= np.linalg.norm(u)
    v = np.cross(d, u)
    return u, v


def _kasa_circle(uv: np.ndarray) -> tuple[float, float, float]:
    """Algebraic least-squares circle fit in a 2-D plane."""
    x, y = uv[:, 0], uv[:, 1]
    A = np.column_stack([2 * x, 2 * y, np.ones(len(x))])
    b = x * x + y * y
    sol, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
    cx, cy, c = sol
    radius = math.sqrt(max(c + cx * cx + cy * cy, 1e-12))
    return cx, cy, radius


def _axis_from_ijk(ijk: np.ndarray, nominal_axis: np.ndarray) -> tuple[np.ndarray, str]:
    """Estimate axis direction from radial IJK vectors (SVD of normals)."""
    n = ijk / np.linalg.norm(ijk, axis=1, keepdims=True)
    _, _, vt = np.linalg.svd(n - n.mean(axis=0), full_matrices=False)
    direction = vt[-1]
    if np.dot(direction, nominal_axis) < 0:
        direction = -direction
    return direction / np.linalg.norm(direction), "IJK_SVD"


def _angular_coverage(uv: np.ndarray) -> tuple[float, float]:
    """Largest angular gap in degrees around the fitted axis; coverage = 360 - gap."""
    ang = np.degrees(np.arctan2(uv[:, 1], uv[:, 0])) % 360.0
    ang = np.sort(ang)
    gaps = np.diff(np.concatenate([ang, [ang[0] + 360.0]]))
    max_gap = float(np.max(gaps))
    return 360.0 - max_gap, max_gap


def fit_cylinder(
    xyz: np.ndarray,
    nominal_diameter_mm: float | None = None,
    nominal_axis: np.ndarray | None = None,
    ijk: np.ndarray | None = None,
    min_points: int = 8,
    min_sections: int = 2,
    min_angular_coverage_deg: float = 270.0,
    min_axial_span_mm: float = 1.0,
    max_tilt_deg: float = 15.0,
    max_condition: float = 1e8,
) -> CylinderFit:
    """Geometric orthogonal-distance least-squares cylinder fit.

    Raises DegenerateDataError for insufficient, single-section, narrow-coverage
    or ill-conditioned data. Never discards outliers from the primary fit.
    """
    p = np.asarray(xyz, dtype=float)
    if p.ndim != 2 or p.shape[1] != 3:
        raise DegenerateDataError("Coordinates must be an (N,3) array")
    n = len(p)
    if n < min_points:
        raise DegenerateDataError(f"Too few points: {n} < {min_points}")
    if not np.all(np.isfinite(p)):
        raise DegenerateDataError("Non-finite coordinates in fit input")

    nominal_axis = np.asarray(nominal_axis if nominal_axis is not None else [0.0, 0.0, 1.0], dtype=float)
    nominal_axis /= np.linalg.norm(nominal_axis)
    r_nom = (nominal_diameter_mm or 50.0) / 2.0

    init_source = "nominal_+Z"
    d0 = nominal_axis.copy()
    if ijk is not None and len(ijk) == n:
        arr = np.asarray(ijk, dtype=float)
        if np.all(np.isfinite(arr)) and np.all(np.linalg.norm(arr, axis=1) > 0.5):
            try:
                cand, src = _axis_from_ijk(arr, nominal_axis)
                # Accept IJK seed only if it agrees with nominal axis within max_tilt_deg.
                if math.degrees(math.acos(float(np.clip(np.dot(cand, nominal_axis), -1, 1)))) <= max_tilt_deg:
                    d0, init_source = cand, src
            except np.linalg.LinAlgError:
                pass

    u, v = _orthonormal_basis(d0)
    uv = np.column_stack([p @ u, p @ v])
    axial = p @ d0
    cx, cy, r0 = _kasa_circle(uv)
    # Initial axis point is (cx,cy,0) in the (u,v,d0) basis, expressed in XYZ.
    a0 = cx * u + cy * v
    if nominal_diameter_mm is not None and abs(r0 - r_nom) > 0.5 * r_nom:
        r0 = r_nom  # guard against a wildly wrong algebraic circle on bad data

    def unpack(par: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
        ux, uy, ax, ay, radius = par
        d = np.array([ux, uy, 1.0])
        d /= np.linalg.norm(d)
        return d, np.array([ax, ay, 0.0]), radius

    def residuals(par: np.ndarray) -> np.ndarray:
        d, a, radius = unpack(par)
        return np.linalg.norm(np.cross(p - a, d), axis=1) - radius

    x0 = np.array([0.0, 0.0, a0[0], a0[1], r0], dtype=float)
    tilt_bound = math.tan(math.radians(max_tilt_deg))
    lower = [-tilt_bound, -tilt_bound, -np.inf, -np.inf, 1e-6]
    upper = [tilt_bound, tilt_bound, np.inf, np.inf, np.inf]
    sol = least_squares(
        residuals, x0, bounds=(lower, upper), method="trf",
        x_scale=[0.01, 0.01, 1.0, 1.0, r0], ftol=1e-13, xtol=1e-13, gtol=1e-13,
        max_nfev=5000,
    )
    d, a, radius = unpack(sol.x)
    r_ls = residuals(sol.x)

    # Robust fit ONLY for outlier flagging; primary fit above retains every point.
    mad = float(np.median(np.abs(r_ls - np.median(r_ls))))
    scale = max(1.4826 * mad, 0.001)  # mm
    sol_rob = least_squares(
        residuals, sol.x, bounds=(lower, upper), method="trf", loss="soft_l1",
        f_scale=2.0 * scale, x_scale=[0.01, 0.01, 1.0, 1.0, radius],
        ftol=1e-12, xtol=1e-12, gtol=1e-12, max_nfev=5000,
    )
    r_rob = residuals(sol_rob.x)
    robust_sigma = max(1.4826 * float(np.median(np.abs(r_rob - np.median(r_rob)))), 0.001)
    outlier_mask = (np.abs(r_rob) > max(5.0 * robust_sigma, 0.02)) | (
        np.abs(r_ls - r_rob) > max(3.0 * robust_sigma, 0.01)
    )

    u_f, v_f = _orthonormal_basis(d)
    uv_f = np.column_stack([(p - a) @ u_f, (p - a) @ v_f])
    coverage, max_gap = _angular_coverage(uv_f)
    axial_span = float(np.ptp(p @ d))
    tilt_total = math.degrees(math.acos(float(np.clip(np.dot(d, nominal_axis), -1, 1))))
    axis_offset = float(np.linalg.norm(a[:2]))

    J = sol.jac
    singular_values = np.linalg.svd(J, compute_uv=False)
    cond = float(singular_values[0] / singular_values[-1]) if singular_values[-1] > 0 else np.inf

    # Distinct axial bands (proxy for sections when ID/section are absent).
    n_bands = len(set(np.round((p @ d) / max(min_axial_span_mm / 2.0, 1e-3)).astype(int)))
    if n_bands < min_sections or axial_span < min_axial_span_mm:
        raise DegenerateDataError(
            f"Degenerate axial distribution: {n_bands} axial band(s), span {axial_span:.4f} mm "
            f"(need >= {min_sections} bands and span >= {min_axial_span_mm} mm)"
        )
    if coverage < min_angular_coverage_deg:
        raise DegenerateDataError(
            f"Narrow angular coverage: {coverage:.1f} deg < {min_angular_coverage_deg:.1f} deg"
        )
    if not np.isfinite(cond) or cond > max_condition:
        raise DegenerateDataError(f"Ill-conditioned cylinder fit: Jacobian condition {cond:.3g}")
    if tilt_total > max_tilt_deg + 1e-6:
        raise DegenerateDataError(f"Fitted axis tilt {tilt_total:.3f} deg exceeds {max_tilt_deg} deg limit")
    if radius <= 0:
        raise DegenerateDataError("Non-positive fitted radius")

    return CylinderFit(
        axis_dir=d,
        axis_point=a,
        radius=float(radius),
        radial_residuals=r_ls,
        robust_radial_residuals=r_rob,
        outlier_mask=outlier_mask,
        jacobian_condition=cond,
        singular_values=singular_values,
        rms_residual=float(np.sqrt(np.mean(r_ls ** 2))),
        max_abs_residual=float(np.max(np.abs(r_ls))),
        angular_coverage_deg=coverage,
        max_angular_gap_deg=max_gap,
        axial_span_mm=axial_span,
        tilt_total_deg=tilt_total,
        axis_offset_at_z0_mm=axis_offset,
        n_points=n,
        optimizer_success=bool(sol.success),
        init_source=init_source,
        diagnostics={
            "n_axial_bands": n_bands,
            "robust_sigma_mm": robust_sigma,
            "n_flagged_outliers": int(np.sum(outlier_mask)),
            "fit_diameter_mm": 2.0 * float(radius),
        },
    )


def estimate_grid_roll_deg(
    angles_deg: np.ndarray,
    points_per_section: int,
    start_angle_deg: float = 0.0,
) -> float:
    """Estimate the phase of a regular pps-point sampling grid (modulo step).

    Returns the roll about Z (deg, in [-step/2, step/2)) that maps the measured
    angular grid onto start_angle_deg + k*360/pps. This is ONLY a sampling-grid
    phase inferred from X,Y so that rotated parts can be matched to nominal
    slots; it is not a physical angular datum.
    """
    p = int(points_per_section)
    a = np.asarray(angles_deg, dtype=float)
    if p < 3 or len(a) == 0:
        return 0.0
    z = np.mean(np.exp(1j * np.radians(p * (a - start_angle_deg))))
    phase_deg = math.degrees(math.atan2(z.imag, z.real)) / p
    step = 360.0 / p
    return ((-phase_deg + step / 2.0) % step) - step / 2.0


def compute_alignment(
    fit: CylinderFit,
    measured_xyz: np.ndarray,
    nominal_first_section_z_mm: float,
    axial_datum_mode: str = "first_section_convention",
    end_face_datum_xyz: np.ndarray | None = None,
    end_face_nominal_z_mm: float | None = None,
    known_start_angle_deg: float | None = None,
    measured_first_point_xyz: np.ndarray | None = None,
    section_spacing_mm: float | None = None,
    grid_points_per_section: int | None = None,
    grid_start_angle_deg: float = 0.0,
    grid_roll_threshold_deg: float = 1.0,
) -> Alignment:
    """Build the rigid transform mapping measured CMM coordinates to part frame.

    Perpendicular translation and tilt are measured by the fit.
    Axial translation (tz) and roll about Z are NOT observable from side points:
      * first_section_convention: align mean z of the first axial band to nominal
        first section z (explicit convention, not a measured datum).
      * end_face_datum: requires an explicit end-face datum point.
      * zero: no axial shift.
    Roll is measured only when a known start angle + first measured point are
    supplied. Otherwise, when a sampling grid is given, a small roll is inferred
    from the X,Y angular phase (modulo point spacing) so a rotated part can be
    matched; this is flagged PROVISIONAL and is not an angular datum.
    """
    d = fit.axis_dir
    R = rotation_matrix_aligning(d, np.array([0.0, 0.0, 1.0]))
    ra = R @ fit.axis_point
    tx, ty = -ra[0], -ra[1]

    axial_is_convention = True
    if axial_datum_mode == "end_face_datum":
        if end_face_datum_xyz is None or end_face_nominal_z_mm is None:
            raise ValueError("end_face_datum requires end_face_datum_xyz and end_face_nominal_z_mm")
        p_datum = np.asarray(end_face_datum_xyz, dtype=float)
        tz = end_face_nominal_z_mm - (R @ p_datum)[2]
        # The full transformed z of the datum is (R@p_datum)[2] + tz.
        axial_is_convention = False
    elif axial_datum_mode == "first_section_convention":
        q = measured_xyz @ R.T + np.array([tx, ty, 0.0])
        z_rot = q @ np.array([0.0, 0.0, 1.0])
        z_min = np.min(z_rot)
        band_limit = (section_spacing_mm / 2.0) if section_spacing_mm else max(1.0, np.percentile(z_rot, 5) - z_min + 1.0)
        band = z_rot <= z_min + band_limit
        if np.sum(band) == 0:
            band = np.zeros(len(z_rot), dtype=bool)
            band[np.argmin(z_rot)] = True
        tz = nominal_first_section_z_mm - float(np.mean(z_rot[band]))
    elif axial_datum_mode == "zero":
        tz = 0.0
    else:
        raise ValueError(f"Unknown axial_datum_mode: {axial_datum_mode}")

    t = np.array([tx, ty, tz], dtype=float)

    roll_deg = 0.0
    roll_is_convention = True
    roll_source = "convention"
    if known_start_angle_deg is not None and measured_first_point_xyz is not None:
        q0 = R @ np.asarray(measured_first_point_xyz, dtype=float) + t
        meas_ang = math.degrees(math.atan2(q0[1], q0[0])) % 360.0
        roll_deg = (known_start_angle_deg - meas_ang + 180.0) % 360.0 - 180.0
        roll_is_convention = False
        roll_source = "start_angle_datum"
    elif grid_points_per_section and grid_points_per_section >= 3:
        q_all = measured_xyz @ R.T + t
        angles = np.degrees(np.arctan2(q_all[:, 1], q_all[:, 0])) % 360.0
        grid_roll = estimate_grid_roll_deg(angles, grid_points_per_section, grid_start_angle_deg)
        if abs(grid_roll) > grid_roll_threshold_deg:
            roll_deg = grid_roll
            roll_is_convention = False
            roll_source = "sampling_grid_estimate"

    if roll_deg != 0.0:
        Rz = np.array([
            [math.cos(math.radians(roll_deg)), -math.sin(math.radians(roll_deg)), 0.0],
            [math.sin(math.radians(roll_deg)), math.cos(math.radians(roll_deg)), 0.0],
            [0.0, 0.0, 1.0],
        ])
        R = Rz @ R
        # Re-apply perpendicular translation for the rolled frame.
        ra = R @ fit.axis_point
        t = np.array([-ra[0], -ra[1], tz], dtype=float)

    # Tilt decomposition of fitted axis direction: rotation about X then Y
    # mapping +Z -> d approximately (small-angle decomposition).
    tilt_x = math.degrees(math.atan2(d[1], d[2]))
    tilt_y = math.degrees(math.atan2(-d[0], math.hypot(d[1], d[2])))

    return Alignment(
        R=R,
        t=t,
        tilt_x_deg=tilt_x,
        tilt_y_deg=tilt_y,
        tilt_total_deg=fit.tilt_total_deg,
        axis_offset_mm=fit.axis_offset_at_z0_mm,
        axial_datum_mode=axial_datum_mode,
        roll_deg=roll_deg,
        roll_is_convention=roll_is_convention,
        roll_source=roll_source,
        axial_is_convention=axial_is_convention,
        transform_4x4=np.array([
            [R[0, 0], R[0, 1], R[0, 2], t[0]],
            [R[1, 0], R[1, 1], R[1, 2], t[1]],
            [R[2, 0], R[2, 1], R[2, 2], t[2]],
            [0.0, 0.0, 0.0, 1.0],
        ]),
    )
