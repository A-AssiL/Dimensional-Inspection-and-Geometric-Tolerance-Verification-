import math

import numpy as np

from hns_re2sd.geometry import (
    angular_gap_deg,
    generate_nominal_points,
    radial_distance_to_axis,
    rotation_matrix_aligning,
    section_z_positions,
    transform_points,
)


def test_section_positions_match_expected_100pt_file():
    zs = section_z_positions(100.0, 10, 5.0)
    assert len(zs) == 10
    assert zs[0] == 5.0
    assert zs[1] == 15.0
    assert zs[-1] == 95.0


def test_nominal_points_geometry():
    pts = generate_nominal_points(50.0, 100.0, 10, 10, 5.0)
    assert len(pts) == 100
    assert pts[0].id == "PT_001" and pts[0].section == "SEC_01"
    assert pts[0].x == 25.0 and pts[0].y == 0.0 and pts[0].z == 5.0
    assert pts[0].i == 1.0 and pts[0].j == 0.0 and pts[0].k == 0.0
    p2 = pts[1]
    assert math.isclose(p2.x, 25 * math.cos(math.radians(36)), abs_tol=1e-12)
    assert math.isclose(p2.y, 25 * math.sin(math.radians(36)), abs_tol=1e-12)
    assert math.isclose(math.hypot(p2.i, p2.j, p2.k), 1.0, abs_tol=1e-12)
    assert pts[10].id == "PT_011" and pts[10].section == "SEC_02" and pts[10].z == 15.0


def test_alignment_and_transform():
    d = np.array([0.0, 0.0, 1.0])
    target = np.array([0.1, -0.2, 1.0])
    target /= np.linalg.norm(target)
    R = rotation_matrix_aligning(target, d)
    assert np.allclose(R @ target, d, atol=1e-12)
    assert np.allclose(R @ R.T, np.eye(3), atol=1e-12)
    p = np.array([[1.0, 2.0, 3.0]])
    t = np.array([0.5, -0.5, 1.0])
    q = transform_points(p, R, t)
    assert np.allclose(q, p @ R.T + t)


def test_radial_distance_and_angle_gap():
    xyz = np.array([[25.0, 0.0, 5.0], [0.0, 25.0, 15.0]])
    rad = radial_distance_to_axis(xyz, np.array([0.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
    assert np.allclose(rad, [25.0, 25.0])
    gaps = angular_gap_deg(np.array([1.0, 350.0]), np.array([359.0, 10.0]))
    assert np.allclose(gaps, [2.0, 20.0])
