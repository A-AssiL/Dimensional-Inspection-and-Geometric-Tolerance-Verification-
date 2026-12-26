"""Known-answer synthetic CMM datasets for verification and demonstration.

Synthetic data is ONLY for tests and explicitly labelled demonstration files.
It must never be presented as real experimental inspection data.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .geometry import (
    NominalPoint,
    generate_nominal_points,
    nominal_arrays,
    rotation_matrix_aligning,
)


@dataclass
class SyntheticTruth:
    nominal: list[NominalPoint]
    surface_xyz: np.ndarray  # part frame, before rigid motion
    measured_xyz: np.ndarray  # CMM frame, after rigid motion
    measured_ijk: np.ndarray | None  # outward normals rotated to CMM frame
    R_to_cmm: np.ndarray
    t_to_cmm: np.ndarray
    true_diameter_mm: float
    probe_radius_mm: float
    noise_sigma_mm: float
    seed: int


def _tilt_rotation(tilt_x_deg: float, tilt_y_deg: float, roll_deg: float) -> np.ndarray:
    """Rotation from part frame to CMM frame using tilt/roll angles (degrees)."""
    rx, ry, rz = (math.radians(a) for a in (tilt_x_deg, tilt_y_deg, roll_deg))
    Rx = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
    Ry = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
    Rz = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def generate_synthetic_cmm(
    diameter_mm: float = 50.0,
    length_mm: float = 100.0,
    sections: int = 10,
    points_per_section: int = 10,
    margin_mm: float = 5.0,
    translation_mm: tuple[float, float, float] = (1.25, -0.75, 0.4),
    tilt_x_deg: float = 0.25,
    tilt_y_deg: float = -0.15,
    roll_deg: float = 0.0,
    probe_radius_mm: float = 2.0,
    probe_centre: bool = False,
    noise_sigma_mm: float = 0.0,
    seed: int = 20261224,
    start_angle_deg: float = 0.0,
    max_angle_deg: float = 360.0,
    section_filter: list[int] | None = None,
    form_error_mm: float = 0.0,
    diameter_bias_mm: float = 0.0,
    outlier_indices: dict[int, tuple[float, float, float]] | None = None,
) -> SyntheticTruth:
    """Generate points from a known true cylinder plus a known rigid transform.

    For probe-centre data, centres lie on radius R + probe_radius along the
    outward normal; the recovered surface diameter is then D_true.
    """
    nominal = generate_nominal_points(
        diameter_mm, length_mm, sections, points_per_section, margin_mm, start_angle_deg
    )
    arr = nominal_arrays(nominal)
    xyz = arr["xyz"].copy()
    ijk = arr["ijk"].copy()

    # Restrict angular coverage if requested.
    if max_angle_deg < 360.0:
        keep = arr["theta_deg"] <= max_angle_deg + 1e-9
        nominal = [p for p, ok in zip(nominal, keep) if ok]
        xyz, ijk = xyz[keep], ijk[keep]
        arr = nominal_arrays(nominal)

    # Restrict to requested section indices (0-based), e.g. [0] for one-section data.
    if section_filter is not None:
        sec_names = sorted({p.section for p in nominal})
        allowed = {sec_names[s] for s in section_filter}
        keep = np.array([p.section in allowed for p in nominal])
        nominal = [p for p, ok in zip(nominal, keep) if ok]
        xyz, ijk = xyz[keep], ijk[keep]
        arr = nominal_arrays(nominal)

    R_true = diameter_mm / 2.0 + diameter_bias_mm / 2.0
    if form_error_mm:
        # Deterministic 2nd-harmonic lobing with zero mean over full circle.
        theta = np.radians(arr["theta_deg"])
        r = R_true + form_error_mm * np.cos(2 * theta)
    else:
        r = np.full(len(xyz), R_true)
    if probe_centre:
        r = r + probe_radius_mm
    surface = np.column_stack([r * ijk[:, 0], r * ijk[:, 1], xyz[:, 2]])

    rng = np.random.default_rng(seed)
    if noise_sigma_mm > 0:
        surface = surface + rng.normal(0.0, noise_sigma_mm, size=surface.shape)

    if outlier_indices:
        surface = surface.copy()
        for idx, delta in outlier_indices.items():
            surface[idx] = surface[idx] + np.asarray(delta, dtype=float)

    R_to_cmm = _tilt_rotation(tilt_x_deg, tilt_y_deg, roll_deg)
    t_to_cmm = np.asarray(translation_mm, dtype=float)
    measured = surface @ R_to_cmm.T + t_to_cmm
    measured_ijk = ijk @ R_to_cmm.T

    return SyntheticTruth(
        nominal=nominal,
        surface_xyz=surface,
        measured_xyz=measured,
        measured_ijk=measured_ijk,
        R_to_cmm=R_to_cmm,
        t_to_cmm=t_to_cmm,
        true_diameter_mm=diameter_mm,
        probe_radius_mm=probe_radius_mm,
        noise_sigma_mm=noise_sigma_mm,
        seed=seed,
    )


def truth_to_cmm_text(
    truth: SyntheticTruth,
    filename_label: str = "SYNTHETIC VERIFICATION DATASET",
    include_ids: bool = True,
    include_sections: bool = True,
    include_ijk: bool = True,
    shuffle: bool = False,
    seed: int = 7,
    decimal_comma: bool = False,
    delimiter: str = ";",
    decimals: int = 6,
) -> str:
    """Write synthetic truth into the standard CMM text format."""
    n_sec = len({p.section for p in truth.nominal})
    n_per = len(truth.nominal) // n_sec if n_sec else 0
    xs = [p.x for p in truth.nominal]
    zs = [p.z for p in truth.nominal]
    # Nominal length = axial span plus symmetric end margins (z = 5..95 mm -> 100 mm).
    length = max(zs) + min(zs)
    lines = [
        f"# FICHIER SYNTHETIQUE DE VERIFICATION - {filename_label}",
        f"# ELEMENT : CYLINDRE_EXT_01 | DIAMETRE NOMINAL : {2 * max(abs(x) for x in xs):.3f} mm | HAUTEUR : {length:.3f} mm",
        f"# STRATEGIE : {n_sec} SECTIONS x {n_per} POINTS = {len(truth.nominal)} POINTS",
        "# UNITES : mm | FORMAT : ID;SECTION;X;Y;Z;I;J;K",
        "ID;SECTION;X;Y;Z;I;J;K",
    ]
    rows = []
    for idx, p in enumerate(truth.nominal):
        cols = []
        if include_ids:
            cols.append(p.id)
        if include_sections:
            cols.append(p.section)
        v = truth.measured_xyz[idx]
        dec = "," if decimal_comma else "."
        fmt = (lambda a: f"{a:.{decimals}f}".replace(".", dec))
        cols.extend([fmt(v[0]), fmt(v[1]), fmt(v[2])])
        if include_ijk:
            n = truth.measured_ijk[idx]
            cols.extend([f"{n[0]:.{decimals}f}", f"{n[1]:.{decimals}f}", f"{n[2]:.{decimals}f}"])
        rows.append(delimiter.join(cols))
    if shuffle:
        np.random.default_rng(seed).shuffle(rows)
    return "\n".join(lines + rows) + "\n"
