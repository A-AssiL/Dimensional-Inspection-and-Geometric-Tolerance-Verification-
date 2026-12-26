"""Size, form and position deviation calculations (kept strictly separate)."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .geometry import angular_gap_deg


@dataclass
class TwoPointDiameter:
    section: str
    id_a: str | None
    id_b: str | None
    nominal_angle_deg: float
    diameter_mm: float
    radial_a_mm: float
    radial_b_mm: float


@dataclass
class SectionDiameter:
    section: str
    nominal_z_mm: float
    mean_z_mm: float
    n_points: int
    diameter_mm: float
    radial_min_mm: float
    radial_max_mm: float


@dataclass
class ResidualStats:
    min_mm: float
    max_mm: float
    mean_mm: float
    std_mm: float
    rms_mm: float
    range_mm: float


@dataclass
class Deviations:
    fitted_diameter_mm: float
    section_diameters: list[SectionDiameter]
    two_point_diameters: list[TwoPointDiameter]
    radial_residual_stats: ResidualStats
    axial_residual_stats: ResidualStats
    point_rows: list[dict[str, object]] = field(default_factory=list)


def compute_deviations(
    part_xyz: np.ndarray,
    nominal_xyz: np.ndarray,
    nominal_theta_deg: np.ndarray,
    nominal_sections: np.ndarray,
    nominal_ids: np.ndarray,
    nominal_section_z: np.ndarray,
    nominal_section_names: list[str],
    matched: dict[int, int],
    fitted_radius_surface_mm: float,
    outlier_mask: np.ndarray | None = None,
    two_point_angle_tol_deg: float = 1.0,
    measured_xyz: np.ndarray | None = None,
    corrected_theoretical_xyz: np.ndarray | None = None,
    nominal_ijk: np.ndarray | None = None,
    alignment_R: np.ndarray | None = None,
) -> Deviations:
    """Compute separate size (diameters) and form/position (residuals)."""
    q = np.asarray(part_xyz, dtype=float)
    r = np.hypot(q[:, 0], q[:, 1])  # radial distance from the part Z axis
    radial_res = r - fitted_radius_surface_mm

    sec_stats: list[SectionDiameter] = []
    section_indices: dict[str, list[int]] = {name: [] for name in nominal_section_names}
    assigned_sections: dict[int, str] = {}
    for meas_idx, nom_idx in matched.items():
        sec = str(nominal_sections[nom_idx])
        assigned_sections[meas_idx] = sec
        section_indices.setdefault(sec, []).append(meas_idx)

    for sec in nominal_section_names:
        idx = section_indices.get(sec, [])
        if not idx:
            continue
        zs = nominal_section_z[np.array([list(nominal_sections).index(sec)])]
        sec_stats.append(
            SectionDiameter(
                section=sec,
                nominal_z_mm=float(zs[0]),
                mean_z_mm=float(np.mean(q[idx, 2])),
                n_points=len(idx),
                diameter_mm=float(2.0 * np.mean(r[idx])),
                radial_min_mm=float(np.min(r[idx])),
                radial_max_mm=float(np.max(r[idx])),
            )
        )

    # Two-point diameters: opposite nominal angular slots (180 degrees apart).
    nom_by_section: dict[str, list[int]] = {}
    for j, sec in enumerate(nominal_sections):
        nom_by_section.setdefault(str(sec), []).append(j)
    inv_match = {nom_idx: meas_idx for meas_idx, nom_idx in matched.items()}
    two_point: list[TwoPointDiameter] = []
    for sec in nominal_section_names:
        slots = sorted(nom_by_section.get(sec, []), key=lambda j: float(nominal_theta_deg[j]))
        used: set[int] = set()
        for a in slots:
            if a in used or a not in inv_match:
                continue
            for b in slots:
                if b == a or b in used or b not in inv_match:
                    continue
                gap = float(angular_gap_deg(np.array([nominal_theta_deg[a]]), np.array([nominal_theta_deg[b]]))[0])
                if abs(gap - 180.0) <= two_point_angle_tol_deg:
                    ma, mb = inv_match[a], inv_match[b]
                    two_point.append(
                        TwoPointDiameter(
                            section=sec,
                            id_a=str(nominal_ids[a]),
                            id_b=str(nominal_ids[b]),
                            nominal_angle_deg=float(nominal_theta_deg[a]),
                            diameter_mm=float(r[ma] + r[mb]),
                            radial_a_mm=float(r[ma]),
                            radial_b_mm=float(r[mb]),
                        )
                    )
                    used.add(a)
                    used.add(b)
                    break

    def stats(arr: np.ndarray) -> ResidualStats:
        return ResidualStats(
            min_mm=float(np.min(arr)),
            max_mm=float(np.max(arr)),
            mean_mm=float(np.mean(arr)),
            std_mm=float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0,
            rms_mm=float(np.sqrt(np.mean(arr ** 2))),
            range_mm=float(np.max(arr) - np.min(arr)),
        )

    nom_z_by_meas = np.array([nominal_section_z[matched[i]] for i in sorted(matched)])
    axial_res = q[sorted(matched), 2] - nom_z_by_meas

    rows: list[dict[str, object]] = []
    nom_sec_lookup = {str(sec): float(z) for sec, z in zip(nominal_sections, nominal_section_z)}
    raw_meas = np.asarray(measured_xyz, dtype=float) if measured_xyz is not None else q
    corr = np.asarray(corrected_theoretical_xyz, dtype=float) if corrected_theoretical_xyz is not None else nominal_xyz
    ijk = np.asarray(nominal_ijk, dtype=float) if nominal_ijk is not None else np.zeros_like(nominal_xyz)
    R = np.asarray(alignment_R, dtype=float) if alignment_R is not None else np.eye(3)
    for i in range(len(q)):
        j = matched.get(i)
        row: dict[str, object] = {
            "measured_index": i,
            "nominal_index": j,
            "assigned_nominal_id": str(nominal_ids[j]) if j is not None else None,
            "assigned_section": assigned_sections.get(i),
            "nominal_theta_deg": float(nominal_theta_deg[j]) if j is not None else None,
            "part_x_mm": float(q[i, 0]),
            "part_y_mm": float(q[i, 1]),
            "part_z_mm": float(q[i, 2]),
            "radial_mm": float(r[i]),
            "radial_residual_mm": float(radial_res[i]),
            "nominal_section_z_mm": nom_sec_lookup.get(assigned_sections.get(i, ""), None),
            "axial_residual_mm": float(q[i, 2] - nom_sec_lookup[assigned_sections[i]]) if i in assigned_sections else None,
            "flagged_outlier": bool(outlier_mask[i]) if outlier_mask is not None else False,
        }
        if j is not None:
            d_cmm = raw_meas[i] - corr[j]  # measured CMM point minus corrected theoretical point
            d_part = q[i] - nominal_xyz[j]  # aligned/compensated point minus nominal point
            n_part = ijk[j]
            n_cmm = R.T @ n_part
            row.update({
                "theoretical_x_mm": float(nominal_xyz[j, 0]),
                "theoretical_y_mm": float(nominal_xyz[j, 1]),
                "theoretical_z_mm": float(nominal_xyz[j, 2]),
                "corrected_x_mm": float(corr[j, 0]),
                "corrected_y_mm": float(corr[j, 1]),
                "corrected_z_mm": float(corr[j, 2]),
                "dx_mm": float(d_cmm[0]),
                "dy_mm": float(d_cmm[1]),
                "dz_mm": float(d_cmm[2]),
                "part_dx_mm": float(d_part[0]),
                "part_dy_mm": float(d_part[1]),
                "part_dz_mm": float(d_part[2]),
                # Signed radial deviation from the theoretical surface along its outward normal.
                "radial_deviation_mm": float(np.dot(d_part, n_part)),
                "cmm_radial_deviation_mm": float(np.dot(d_cmm, n_cmm)),
            })
        else:
            row.update({k: None for k in (
                "theoretical_x_mm", "theoretical_y_mm", "theoretical_z_mm",
                "corrected_x_mm", "corrected_y_mm", "corrected_z_mm",
                "dx_mm", "dy_mm", "dz_mm", "part_dx_mm", "part_dy_mm", "part_dz_mm",
                "radial_deviation_mm", "cmm_radial_deviation_mm",
            )})
        rows.append(row)

    return Deviations(
        fitted_diameter_mm=float(2.0 * fitted_radius_surface_mm),
        section_diameters=sec_stats,
        two_point_diameters=two_point,
        radial_residual_stats=stats(radial_res),
        axial_residual_stats=stats(axial_res) if len(axial_res) else stats(np.array([0.0])),
        point_rows=rows,
    )
