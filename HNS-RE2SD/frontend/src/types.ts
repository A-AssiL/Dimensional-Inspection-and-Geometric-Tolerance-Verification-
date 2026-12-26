export interface Setup {
  name: string
  nominal_diameter_mm: number
  length_mm: number
  sections: number
  points_per_section: number
  margin_mm: number
  start_angle_deg: number
}

export interface ToleranceSpec {
  kind: 'iso_h' | 'custom'
  grade?: string
  iso_table_verified?: boolean
  upper_deviation_um?: number
  lower_deviation_um?: number
  uncertainty_um: number
  include_fitted_diameter?: boolean
  criterion?: string
}

export interface InspectionSettings {
  point_mode: 'surface' | 'probe_centre' | 'unknown' | null
  probe_radius_mm: number | null
  ijk_meaning: 'surface_normal' | 'approach_direction' | 'unused'
  axial_datum_mode: 'first_section_convention' | 'zero' | 'end_face_datum'
  end_face_datum_xyz?: number[] | null
  end_face_nominal_z_mm?: number | null
  known_start_angle_deg?: number | null
  first_measured_point_is_start: boolean
  allow_rejected_rows: boolean
  header_confirmed: boolean
  surface_confirmed: boolean
  min_angular_coverage_deg: number
  section_tolerance_mm?: number | null
}

export interface CheckedValue {
  category: string
  name: string
  value_mm: number
  compared_value_mm: number
  margin_to_nearest_limit_mm: number
  within_limits: boolean
  within_uncertainty_of_limit: boolean
  outside_beyond_uncertainty: boolean
  status?: 'PASS' | 'FAIL' | 'INCONCLUSIVE'
}

export interface Verdict {
  status: 'PASS' | 'FAIL' | 'INCONCLUSIVE' | 'NOT_EVALUATED'
  reason: string
  criterion: string
  limits: {
    kind: string
    label: string
    upper_deviation_um: number
    lower_deviation_um: number
    lower_mm: number
    upper_mm: number
    it_um: number | null
    source: string | null
    range_source?: string | null
    table_verified_by_user: boolean
  } | null
  uncertainty_um: number
  checked_values: CheckedValue[]
  causing_values: CheckedValue[]
  provisional: boolean
  rounding_rule: string
  completeness_issues?: string[]
  overridden_from?: string
}

export interface PointRow {
  measured_index: number
  nominal_index: number | null
  assigned_nominal_id: string | null
  assigned_section: string | null
  nominal_theta_deg: number | null
  raw_x_mm: number
  raw_y_mm: number
  raw_z_mm: number
  part_x_mm: number
  part_y_mm: number
  part_z_mm: number
  radial_mm: number
  radial_residual_mm: number
  nominal_section_z_mm: number | null
  axial_residual_mm: number | null
  flagged_outlier: boolean
  line_no: number
  raw_id: string | null
  raw_section: string | null
  theoretical_x_mm?: number | null
  theoretical_y_mm?: number | null
  theoretical_z_mm?: number | null
  corrected_x_mm?: number | null
  corrected_y_mm?: number | null
  corrected_z_mm?: number | null
  dx_mm?: number | null
  dy_mm?: number | null
  dz_mm?: number | null
  radial_deviation_mm?: number | null
  cmm_radial_deviation_mm?: number | null
}

export interface InspectionResult {
  version: string
  calculation_time_s: number
  part: Record<string, unknown>
  setup: Setup
  settings: InspectionSettings
  tolerance_spec: ToleranceSpec
  input: {
    filename: string
    sha256: string
    raw_bytes: number
    records_fingerprint: string
    records_fingerprint_unchanged: boolean
    delimiter: string
    decimal_comma: boolean
    header_metadata: Record<string, string | number | null>
    column_mapping: Record<string, string | null>
    detected_columns: string[]
    accepted_count: number
    derived_section_count?: number
    rejected_rows: { line_no: number; raw: string; reason: string }[]
    warnings: string[]
    section_counts: Record<string, number>
  }
  fit: {
    axis_direction: number[]
    axis_point_at_z0_mm: number[]
    radius_mm: number
    fitted_diameter_mm: number
    rms_residual_mm: number
    max_abs_residual_mm: number
    jacobian_condition: number
    angular_coverage_deg: number
    axial_span_mm: number
    tilt_total_deg: number
    axis_offset_at_z0_mm: number
    init_source: string
    diagnostics: Record<string, number>
  }
  alignment: {
    R: number[][]
    t: number[]
    transform_4x4: number[][]
    tilt_x_deg: number
    tilt_y_deg: number
    tilt_total_deg: number
    axis_offset_mm: number
    axial_datum_mode: string
    roll_deg: number
    roll_is_convention: boolean
    axial_is_convention: boolean
  }
  probe: {
    mode: string
    selected_point_mode?: string | null
    surface_confirmed?: boolean
    probe_radius_input_mm?: number | null
    probe_radius_mm: number
    compensation_applied_mm: number
    ijk_meaning: string
    ijk_present: boolean
    ijk_mean_dot_radial: number | null
    ijk_sign_consistent_fraction: number | null
    ijk_sign_warning: string | null
    compensation_basis?: string
    ijk_direction_check_fraction?: number | null
    ijk_points_failed_direction_check?: number
    ijk_compensation_available?: boolean
    ijk_compensation_used?: boolean
    fitted_normal_diameter_mm?: number
    ijk_method_diameter_mm?: number | null
    method_diameter_difference_um?: number | null
    method_mean_point_offset_um?: number | null
    method_max_point_offset_um?: number | null
    method_comparison_note?: string
    fitted_diameter_before_compensation_mm: number
    fitted_diameter_mm: number
  }
  matching: {
    measured_to_nominal: Record<string, number>
    id_agreement_count: number
    id_checked_count: number
    unmatched_measured: number[]
    unmatched_nominal: number[]
    ambiguous_measured: number[]
    max_axial_assignment_error_mm: number
    max_angular_assignment_error_deg: number
  }
  deviations: {
    fitted_diameter_mm: number
    section_diameters: {
      section: string
      nominal_z_mm: number
      mean_z_mm: number
      n_points: number
      diameter_mm: number
    }[]
    two_point_diameters: {
      section: string
      id_a: string
      id_b: string
      nominal_angle_deg: number
      diameter_mm: number
    }[]
    radial_residual_stats: Record<string, number>
    axial_residual_stats: Record<string, number>
    point_rows: PointRow[]
  }
  nominal_points: {
    id: string
    section: string
    x: number
    y: number
    z: number
    i: number
    j: number
    k: number
    theta_deg: number
  }[]
  corrected_theoretical_points?: {
    id: string
    section: string
    theta_deg: number
    theoretical_xyz_mm: number[]
    corrected_xyz_mm: number[]
    outward_normal_part: number[]
    outward_normal_cmm: number[]
  }[]
  equations_used?: { name: string; equation: string; used_in: string; result_fields: string }[]
  flowchart_steps?: { kind: string; text: string }[]
  verdict: Verdict
  provisional: boolean
  provisional_reasons: string[]
  assumptions: string[]
}

export interface Evaluation {
  id: string
  sequence: number
  tolerance: ToleranceSpec
  settings: InspectionSettings
  result: InspectionResult
  verdict: string
  verdict_reason: string
  provisional: boolean
  created_at: string
}

export interface InspectionRecord {
  id: string
  setup_id: string
  raw_file_id: string
  verdict: string
  provisional: boolean
  created_at: string
  updated_at: string
  part_name: string
  nominal_diameter_mm: number
  length_mm: number
  sections: number
  points_per_section: number
  margin_mm: number
  start_angle_deg: number
  filename: string
  sha256: string
  size_bytes: number
  settings: InspectionSettings
  tolerance: ToleranceSpec
  result: InspectionResult
  evaluations: Evaluation[]
}

export interface InspectionListItem {
  id: string
  verdict: string
  provisional: number
  created_at: string
  updated_at: string
  name: string
  nominal_diameter_mm: number
  length_mm: number
  sections: number
  points_per_section: number
  filename: string
  sha256: string
  raw_file_id: string
  evaluation_count: number
}

export interface ImportPreviewData {
  filename: string
  sha256: string
  size_bytes: number
  delimiter: string
  decimal_comma: boolean
  header_comments: string[]
  header_metadata: Record<string, string | number | null>
  detected_columns: string[]
  column_mapping: Record<string, string | null>
  accepted_count: number
  section_counts: Record<string, number>
  warnings: string[]
  rejected_rows: { line_no: number; raw: string; reason: string }[]
  duplicate_ids: string[]
  duplicate_coordinates: number[]
  preview_rows: Record<string, string | number | null>[]
}

export interface IsoTable {
  standard: string
  citable_source?: string
  shaft_fundamental_deviation: Record<string, unknown>
  basis: Record<string, string>
  verification_status: string
  ranges: {
    over_mm: number
    up_to_and_including_mm: number
    step_D_geometric_mean_mm?: number
    i_um?: number
    IT_um: Record<string, number>
    verified_against_supplied_reference: boolean
    source?: string
  }[]
}
