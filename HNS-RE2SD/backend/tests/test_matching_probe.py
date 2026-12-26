import math

import numpy as np

from hns_re2sd.deviations import compute_deviations
from hns_re2sd.fitting import compute_alignment, fit_cylinder
from hns_re2sd.geometry import generate_nominal_points, nominal_arrays, transform_points
from hns_re2sd.matching import match_points_to_nominal
from hns_re2sd.probe import compensate_probe
from hns_re2sd.synthetic import generate_synthetic_cmm


def _nominal():
    pts = generate_nominal_points(50.0, 100.0, 10, 10, 5.0)
    return pts, nominal_arrays(pts)


def test_matching_shuffled_rows_and_missing_ids():
    nominal, na = _nominal()
    tr = generate_synthetic_cmm(noise_sigma_mm=0.0005, seed=3)
    fit = fit_cylinder(tr.measured_xyz, nominal_diameter_mm=50.0)
    al = compute_alignment(fit, tr.measured_xyz, 5.0, section_spacing_mm=10.0)
    q = transform_points(tr.measured_xyz, al.R, al.t)
    rng = np.random.default_rng(9)
    order = rng.permutation(len(q))
    m = match_points_to_nominal(
        q[order], na["xyz"], na["theta_deg"], na["xyz"][:, 2],
        nominal_ids=na["ids"], measured_ids=[None] * len(q),
    )
    assert len(m.measured_to_nominal) == 100
    assert m.unmatched_measured == []
    assert m.unmatched_nominal == []
    assert m.id_checked_count == 0
    assert m.max_axial_assignment_error_mm < 0.01
    assert m.max_angular_assignment_error_deg < 2.0


def test_id_cross_check_on_unshuffled_ideal_data():
    nominal, na = _nominal()
    fit = fit_cylinder(nominal_arrays(nominal)["xyz"], nominal_diameter_mm=50.0)
    al = compute_alignment(fit, nominal_arrays(nominal)["xyz"], 5.0, section_spacing_mm=10.0)
    q = transform_points(nominal_arrays(nominal)["xyz"], al.R, al.t)
    m = match_points_to_nominal(
        q, na["xyz"], na["theta_deg"], na["xyz"][:, 2],
        nominal_ids=na["ids"], measured_ids=list(na["ids"]),
    )
    assert m.id_agreement_count == 100
    assert m.id_checked_count == 100


def test_probe_compensation_and_ijk_sign():
    tr = generate_synthetic_cmm(probe_centre=True, probe_radius_mm=2.0, noise_sigma_mm=0.0)
    fit = fit_cylinder(tr.measured_xyz, nominal_diameter_mm=50.0, ijk=tr.measured_ijk)
    pr = compensate_probe(
        tr.measured_xyz, fit.axis_point, fit.axis_dir, fit.radius,
        mode="probe_centre", probe_radius_mm=2.0, ijk=tr.measured_ijk,
        ijk_meaning="surface_normal",
    )
    assert abs(pr.fitted_diameter_before_compensation_mm - 54.0) < 1e-6
    assert abs(pr.fitted_diameter_mm - 50.0) < 1e-6
    assert pr.ijk_mean_dot_radial > 0.999
    assert pr.ijk_sign_consistent_fraction == 1.0
    assert pr.ijk_sign_warning is None

    # Wrong declared convention is flagged, not silently accepted.
    pr_bad = compensate_probe(
        tr.measured_xyz, fit.axis_point, fit.axis_dir, fit.radius,
        mode="probe_centre", probe_radius_mm=2.0, ijk=tr.measured_ijk,
        ijk_meaning="approach_direction",
    )
    assert pr_bad.ijk_sign_warning is not None


def test_surface_mode_compensation_is_zero():
    tr = generate_synthetic_cmm()
    fit = fit_cylinder(tr.measured_xyz)
    pr = compensate_probe(
        tr.measured_xyz, fit.axis_point, fit.axis_dir, fit.radius,
        mode="surface", probe_radius_mm=2.0,
    )
    assert np.array_equal(pr.compensated_xyz, tr.measured_xyz)
    assert pr.fitted_diameter_mm == 2 * fit.radius


def test_deviations_two_point_and_section_diameters_on_ideal_data():
    nominal, na = _nominal()
    fit = fit_cylinder(na["xyz"], nominal_diameter_mm=50.0)
    al = compute_alignment(fit, na["xyz"], 5.0, section_spacing_mm=10.0)
    q = transform_points(na["xyz"], al.R, al.t)
    m = match_points_to_nominal(
        q, na["xyz"], na["theta_deg"], na["xyz"][:, 2],
        nominal_ids=na["ids"], measured_ids=list(na["ids"]),
    )
    sec_names = [f"SEC_{i:02d}" for i in range(1, 11)]
    dev = compute_deviations(
        q, na["xyz"], na["theta_deg"], na["sections"], na["ids"], na["xyz"][:, 2],
        sec_names, m.measured_to_nominal, fit.radius,
    )
    assert abs(dev.fitted_diameter_mm - 50.0) < 1e-9
    assert len(dev.section_diameters) == 10
    assert len(dev.two_point_diameters) == 50
    assert all(abs(s.diameter_mm - 50.0) < 1e-9 for s in dev.section_diameters)
    assert all(abs(t.diameter_mm - 50.0) < 1e-9 for t in dev.two_point_diameters)
    assert abs(dev.radial_residual_stats.rms_mm) < 1e-9
