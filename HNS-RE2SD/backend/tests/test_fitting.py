import math

import numpy as np
import pytest

from hns_re2sd.fitting import DegenerateDataError, compute_alignment, fit_cylinder
from hns_re2sd.geometry import transform_points
from hns_re2sd.synthetic import generate_synthetic_cmm


def test_noise_free_recovery_within_1e_6():
    tr = generate_synthetic_cmm(
        diameter_mm=50.0,
        translation_mm=(1.25, -0.75, 0.4),
        tilt_x_deg=0.25,
        tilt_y_deg=-0.15,
        roll_deg=0.0,
        noise_sigma_mm=0.0,
    )
    fit = fit_cylinder(tr.measured_xyz, nominal_diameter_mm=50.0)
    assert abs(2 * fit.radius - 50.0) < 1e-6
    assert np.linalg.norm(fit.axis_dir - tr.R_to_cmm @ np.array([0.0, 0.0, 1.0])) < 1e-6
    # Axis point at CMM z=0 is the true axis line (origin + z*d) at z=0.
    z_at_0 = -tr.t_to_cmm[2] / tr.R_to_cmm[2, 2]
    expected_a = z_at_0 * tr.R_to_cmm[:, 2] + tr.t_to_cmm
    assert np.linalg.norm(fit.axis_point[:2] - expected_a[:2]) < 1e-6
    assert fit.rms_residual < 1e-6
    assert fit.jacobian_condition < 1e8


def test_alignment_recovers_known_transform():
    tr = generate_synthetic_cmm(
        diameter_mm=50.0,
        translation_mm=(1.25, -0.75, 0.4),
        tilt_x_deg=0.25,
        tilt_y_deg=-0.15,
        noise_sigma_mm=0.0,
    )
    fit = fit_cylinder(tr.measured_xyz, nominal_diameter_mm=50.0)
    al = compute_alignment(
        fit, tr.measured_xyz, nominal_first_section_z_mm=5.0,
        section_spacing_mm=10.0,
    )
    q = transform_points(tr.measured_xyz, al.R, al.t)
    # Tilt, radius and radial positions are recovered exactly. Roll about Z is
    # unobservable from side points and fixed by convention (tiny residual XY
    # rotation of order 1e-4 mm on a 25 mm radius); axial translation follows
    # the stated first-section convention.
    assert np.max(np.abs(np.hypot(q[:, 0], q[:, 1]) - np.hypot(tr.surface_xyz[:, 0], tr.surface_xyz[:, 1]))) < 1e-6
    z_diff = q[:, 2] - tr.surface_xyz[:, 2]
    assert np.ptp(z_diff) < 1e-6
    assert abs(float(np.mean(z_diff))) < 0.001
    assert al.axial_is_convention is True
    assert al.roll_is_convention is True
    assert al.axis_offset_mm > 1.0


def test_known_start_angle_recovers_roll_and_is_not_convention():
    tr = generate_synthetic_cmm(
        translation_mm=(0.0, 0.0, 0.0), tilt_x_deg=0.0, tilt_y_deg=0.0,
        roll_deg=30.0, noise_sigma_mm=0.0,
    )
    fit = fit_cylinder(tr.measured_xyz, nominal_diameter_mm=50.0)
    al = compute_alignment(
        fit, tr.measured_xyz, nominal_first_section_z_mm=5.0,
        section_spacing_mm=10.0,
        known_start_angle_deg=0.0, measured_first_point_xyz=tr.measured_xyz[0],
    )
    assert al.roll_is_convention is False
    assert al.roll_deg == pytest.approx(-30.0, abs=1e-6)
    q = transform_points(tr.measured_xyz, al.R, al.t)
    first_angle = math.degrees(math.atan2(q[0, 1], q[0, 0]))
    assert ((first_angle + 180.0) % 360.0) - 180.0 == pytest.approx(0.0, abs=1e-6)
    assert q[0, 2] == pytest.approx(5.0, abs=1e-6)


def test_explicit_end_face_datum_sets_axial_translation():
    tr = generate_synthetic_cmm(
        translation_mm=(1.25, -0.75, 0.4), tilt_x_deg=0.0, tilt_y_deg=0.0,
        noise_sigma_mm=0.0,
    )
    fit = fit_cylinder(tr.measured_xyz, nominal_diameter_mm=50.0)
    datum = np.array([1.25, -0.75, 0.4])  # measured position of the nominal end face z=0
    al = compute_alignment(
        fit, tr.measured_xyz, nominal_first_section_z_mm=5.0,
        axial_datum_mode="end_face_datum",
        end_face_datum_xyz=datum, end_face_nominal_z_mm=0.0,
        section_spacing_mm=10.0,
    )
    assert al.axial_is_convention is False
    q = transform_points(tr.measured_xyz, al.R, al.t)
    assert np.max(np.abs(q[:, 2] - tr.surface_xyz[:, 2])) < 1e-6
    qd = al.R @ datum + al.t
    assert abs(qd[2]) < 1e-9


def test_noisy_recovery_within_justified_bounds():
    sigma = 0.002
    tr = generate_synthetic_cmm(
        diameter_mm=50.0, noise_sigma_mm=sigma, seed=42,
        translation_mm=(1.25, -0.75, 0.4), tilt_x_deg=0.25, tilt_y_deg=-0.15,
    )
    fit = fit_cylinder(tr.measured_xyz, nominal_diameter_mm=50.0)
    # 100 points, orthogonal distance noise sigma -> sigma_R ~ sigma/sqrt(N) = 0.0002 mm
    assert abs(2 * fit.radius - 50.0) < 0.001
    axis_err = np.linalg.norm(fit.axis_dir - tr.R_to_cmm @ np.array([0.0, 0.0, 1.0]))
    assert axis_err < 1e-3  # radians
    assert fit.axis_offset_at_z0_mm == pytest.approx(math.hypot(1.25, -0.75), abs=0.05)


def test_probe_centre_fit_recovers_true_surface_diameter():
    tr = generate_synthetic_cmm(
        diameter_mm=50.0, probe_radius_mm=2.0, probe_centre=True, noise_sigma_mm=0.0
    )
    fit = fit_cylinder(tr.measured_xyz, nominal_diameter_mm=50.0)
    assert abs(2 * fit.radius - 54.0) < 1e-6
    assert abs((2 * fit.radius - 2 * 2.0) - 50.0) < 1e-6


def test_degenerate_cases_refused():
    one_sec = generate_synthetic_cmm(sections=10, section_filter=[0])
    with pytest.raises(DegenerateDataError, match="axial"):
        fit_cylinder(one_sec.measured_xyz)

    partial = generate_synthetic_cmm(max_angle_deg=180.0)
    with pytest.raises(DegenerateDataError, match="coverage"):
        fit_cylinder(partial.measured_xyz)

    few = generate_synthetic_cmm(sections=2, points_per_section=8).measured_xyz[:5]
    with pytest.raises(DegenerateDataError, match="Too few"):
        fit_cylinder(few)


def test_single_large_outlier_is_flagged_not_removed():
    tr = generate_synthetic_cmm(noise_sigma_mm=0.0005, seed=11,
                                outlier_indices={0: (1.5, 0.0, 0.0)})
    fit = fit_cylinder(tr.measured_xyz, nominal_diameter_mm=50.0)
    assert fit.outlier_mask[0]
    assert fit.n_points == len(tr.measured_xyz)
    assert fit.diagnostics["n_flagged_outliers"] >= 1
