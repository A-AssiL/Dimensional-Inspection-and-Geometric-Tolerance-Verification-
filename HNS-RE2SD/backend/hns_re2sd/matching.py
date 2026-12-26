"""One-to-one section and point matching in the aligned part frame.

IDs are used only as a cross-check, never as the sole matching key.
Assignment uses the Hungarian algorithm (linear_sum_assignment) on a combined
axial + angular cost, so every measured point is assigned to at most one
nominal slot and vice versa.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment

from .geometry import angular_gap_deg


@dataclass
class MatchResult:
    measured_to_nominal: dict[int, int]  # measured index -> nominal index
    unmatched_measured: list[int] = field(default_factory=list)
    unmatched_nominal: list[int] = field(default_factory=list)
    ambiguous_measured: list[int] = field(default_factory=list)
    id_agreement_count: int = 0
    id_checked_count: int = 0
    max_axial_assignment_error_mm: float = 0.0
    max_angular_assignment_error_deg: float = 0.0
    total_cost: float = 0.0


def match_points_to_nominal(
    part_xyz: np.ndarray,
    nominal_xyz: np.ndarray,
    nominal_theta_deg: np.ndarray,
    nominal_section_z: np.ndarray,
    nominal_ids: np.ndarray | None = None,
    measured_ids: list[str | None] | None = None,
    section_tolerance_mm: float | None = None,
    angular_tolerance_deg: float = 18.0,
    ambiguity_ratio: float = 1.05,
) -> MatchResult:
    """Assign measured points to nominal slots one-to-one after alignment."""
    q = np.asarray(part_xyz, dtype=float)
    nom = np.asarray(nominal_xyz, dtype=float)
    zs = np.asarray(nominal_section_z, dtype=float)
    if section_tolerance_mm is None:
        unique_z = np.unique(np.round(zs, 9))
        spacing = float(np.min(np.diff(unique_z))) if len(unique_z) > 1 else 10.0
        section_tolerance_mm = spacing / 2.0

    z_meas = q[:, 2]
    theta_meas = (np.degrees(np.arctan2(q[:, 1], q[:, 0])) % 360.0)
    theta_nom = np.asarray(nominal_theta_deg, dtype=float)
    radius_nom = float(np.mean(np.hypot(nom[:, 0], nom[:, 1])))
    if radius_nom <= 0:
        raise ValueError("Nominal radius must be > 0")

    n_m, n_n = len(q), len(nom)
    cost = np.full((n_m, n_n), 1e9, dtype=float)
    dz = np.abs(z_meas[:, None] - zs[None, :])
    dang = angular_gap_deg(theta_meas[:, None], theta_nom[None, :])
    arc = np.radians(dang) * radius_nom
    # Cost combines axial error (mm) and circumferential arc error (mm).
    cost = np.where(
        (dz <= section_tolerance_mm) & (dang <= angular_tolerance_deg),
        dz + arc,
        1e9,
    )

    if n_m <= n_n:
        ri, ci = linear_sum_assignment(cost)
    else:
        ri, ci = linear_sum_assignment(cost.T)
        ri, ci = ci, ri

    valid = cost[ri, ci] < 1e8
    pairs = {int(r): int(c) for r, c in zip(ri[valid], ci[valid])}
    result = MatchResult(measured_to_nominal=pairs)
    result.unmatched_measured = [i for i in range(n_m) if i not in pairs]
    result.unmatched_nominal = [j for j in range(n_n) if j not in set(pairs.values())]
    result.total_cost = float(np.sum(cost[ri[valid], ci[valid]]))
    if pairs:
        result.max_axial_assignment_error_mm = float(max(dz[r, c] for r, c in pairs.items()))
        result.max_angular_assignment_error_deg = float(max(dang[r, c] for r, c in pairs.items()))

    # Ambiguity check: is any alternative allowed nominal slot nearly as cheap?
    for r, c in pairs.items():
        alt = np.sort(cost[r, cost[r] < 1e8])
        if len(alt) > 1 and alt[0] > 0 and alt[1] / max(alt[0], 1e-9) < ambiguity_ratio:
            result.ambiguous_measured.append(r)

    # ID cross-check only.
    if nominal_ids is not None and measured_ids is not None:
        for r, c in pairs.items():
            mid = measured_ids[r] if r < len(measured_ids) else None
            nid = nominal_ids[c]
            if mid is not None and nid is not None:
                result.id_checked_count += 1
                if mid == nid:
                    result.id_agreement_count += 1
    return result
