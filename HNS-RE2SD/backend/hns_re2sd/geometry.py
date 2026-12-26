"""Nominal cylinder geometry and rigid-body transform utilities.

Convention (all lengths in mm):
  * Nominal cylinder axis is +Z, bottom face at z = 0.
  * Nominal radius R = D / 2.
  * Nominal point k in section s:
        (R cos(theta_k), R sin(theta_k), z_s)
        theta_k = start_angle_deg + 360 * k / points_per_section
  * Outward unit normal: (cos(theta_k), sin(theta_k), 0).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

import numpy as np


@dataclass(frozen=True)
class NominalPoint:
    id: str
    section: str
    x: float
    y: float
    z: float
    i: float
    j: float
    k: float
    theta_deg: float


def section_z_positions(length_mm: float, sections: int, margin_mm: float) -> list[float]:
    """Equally spaced section z positions with an end margin.

    For L=100, sections=10, margin=5 -> 5, 15, ..., 95 (matches the target file).
    """
    if length_mm <= 0:
        raise ValueError("Length must be > 0 mm")
    if sections < 2:
        raise ValueError("At least 2 sections are required")
    if margin_mm < 0 or 2 * margin_mm >= length_mm:
        raise ValueError("End margin must satisfy 0 <= margin < L/2")
    span = length_mm - 2.0 * margin_mm
    return [margin_mm + span * s / (sections - 1) for s in range(sections)]


def generate_nominal_points(
    diameter_mm: float,
    length_mm: float,
    sections: int,
    points_per_section: int,
    margin_mm: float = 5.0,
    start_angle_deg: float = 0.0,
    section_ids: list[str] | None = None,
    id_prefix: str = "PT",
) -> list[NominalPoint]:
    """Generate ideal cylindrical surface points and outward unit normals."""
    if diameter_mm <= 0:
        raise ValueError("Nominal diameter must be > 0 mm")
    if points_per_section < 8:
        raise ValueError("At least 8 points per section are required by default")
    radius = diameter_mm / 2.0
    zs = section_z_positions(length_mm, sections, margin_mm)
    pts: list[NominalPoint] = []
    for s, z in enumerate(zs):
        sec_id = section_ids[s] if section_ids else f"SEC_{s + 1:02d}"
        for k in range(points_per_section):
            theta_deg = start_angle_deg + 360.0 * k / points_per_section
            th = math.radians(theta_deg)
            nx, ny, nz = math.cos(th), math.sin(th), 0.0
            pts.append(
                NominalPoint(
                    id=f"{id_prefix}_{len(pts) + 1:03d}",
                    section=sec_id,
                    x=radius * nx,
                    y=radius * ny,
                    z=z,
                    i=nx,
                    j=ny,
                    k=nz,
                    theta_deg=theta_deg % 360.0,
                )
            )
    return pts


def nominal_arrays(points: Iterable[NominalPoint]) -> dict[str, np.ndarray]:
    pts = list(points)
    return {
        "xyz": np.array([[p.x, p.y, p.z] for p in pts], dtype=float),
        "ijk": np.array([[p.i, p.j, p.k] for p in pts], dtype=float),
        "ids": np.array([p.id for p in pts]),
        "sections": np.array([p.section for p in pts]),
        "theta_deg": np.array([p.theta_deg for p in pts], dtype=float),
    }


def rotation_matrix_aligning(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Rodrigues minimal rotation R such that R @ (a/|a|) = b/|b|."""
    u = np.asarray(a, dtype=float)
    v = np.asarray(b, dtype=float)
    nu = np.linalg.norm(u)
    nv = np.linalg.norm(v)
    if nu == 0 or nv == 0:
        raise ValueError("Cannot align zero-length vector")
    u = u / nu
    v = v / nv
    c = float(np.clip(np.dot(u, v), -1.0, 1.0))
    if c > 1.0 - 1e-14:
        return np.eye(3)
    if c < -1.0 + 1e-14:
        # 180-degree rotation about any axis perpendicular to u
        ref = np.array([1.0, 0.0, 0.0]) if abs(u[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        w = np.cross(u, ref)
        w = w / np.linalg.norm(w)
        return 2.0 * np.outer(w, w) - np.eye(3)
    axis = np.cross(u, v)
    s = np.linalg.norm(axis)
    axis = axis / s
    kx, ky, kz = axis
    K = np.array([[0.0, -kz, ky], [kz, 0.0, -kx], [-ky, kx, 0.0]])
    return np.eye(3) + s * K + (1.0 - c) * (K @ K)


def transform_points(xyz: np.ndarray, R: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Apply p' = R @ p + t to an (N,3) array."""
    return np.asarray(xyz, dtype=float) @ R.T + np.asarray(t, dtype=float)


def transform_matrix(R: np.ndarray, t: np.ndarray) -> np.ndarray:
    """4x4 homogeneous transform mapping measured coordinates to the part frame."""
    T = np.eye(4)
    T[:3, :3] = R
    T[:3, 3] = t
    return T


def radial_distance_to_axis(
    xyz: np.ndarray, axis_point: np.ndarray, axis_dir: np.ndarray
) -> np.ndarray:
    """Orthogonal (radial) distance of each point to an infinite line."""
    d = np.asarray(axis_dir, dtype=float)
    d = d / np.linalg.norm(d)
    rel = np.asarray(xyz, dtype=float) - np.asarray(axis_point, dtype=float)
    cross = np.cross(rel, d)
    return np.linalg.norm(cross, axis=1)


def radial_vector_from_axis(
    xyz: np.ndarray, axis_point: np.ndarray, axis_dir: np.ndarray
) -> np.ndarray:
    """Outward radial component (perpendicular to axis) of each point."""
    d = np.asarray(axis_dir, dtype=float)
    d = d / np.linalg.norm(d)
    rel = np.asarray(xyz, dtype=float) - np.asarray(axis_point, dtype=float)
    return rel - np.outer(np.dot(rel, d), d)


def angular_gap_deg(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Smallest absolute angular difference in degrees for arrays of angles."""
    diff = np.abs(np.asarray(a, dtype=float) - np.asarray(b, dtype=float)) % 360.0
    return np.minimum(diff, 360.0 - diff)
