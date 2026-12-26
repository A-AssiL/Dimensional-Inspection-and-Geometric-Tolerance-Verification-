"""API request models."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SetupSpec(BaseModel):
    name: str = Field(default="Cylindrical Shaft", min_length=1, max_length=120)
    nominal_diameter_mm: float = Field(gt=0)
    length_mm: float = Field(gt=0)
    sections: int = Field(ge=2, le=50)
    points_per_section: int = Field(ge=8, le=720)
    margin_mm: float = Field(default=5.0, ge=0)
    start_angle_deg: float = Field(default=0.0)


class ToleranceSpec(BaseModel):
    kind: str = Field(description="'iso_h' or 'custom'")
    grade: str | None = None
    iso_table_verified: bool = False
    upper_deviation_um: float | None = None
    lower_deviation_um: float | None = None
    uncertainty_um: float = 0.0
    include_fitted_diameter: bool = False
    criterion: str | None = None


class InspectionSettings(BaseModel):
    # No silent defaults: absent point_mode or probe radius never yields PASS/FAIL.
    point_mode: str | None = Field(default=None, description="'surface', 'probe_centre', 'unknown' or null (not selected)")
    probe_radius_mm: float | None = Field(default=None, description="Probe radius in mm; required (> 0) for probe_centre")
    ijk_meaning: str = "surface_normal"
    axial_datum_mode: str = "first_section_convention"
    end_face_datum_xyz: list[float] | None = None
    end_face_nominal_z_mm: float | None = None
    known_start_angle_deg: float | None = None
    first_measured_point_is_start: bool = False
    allow_rejected_rows: bool = False
    header_confirmed: bool = False
    surface_confirmed: bool = False
    min_angular_coverage_deg: float = 270.0
    section_tolerance_mm: float | None = None


class CreateInspectionRequest(BaseModel):
    setup: SetupSpec
    settings: InspectionSettings
    tolerance: ToleranceSpec
    filename: str
    text: str | None = None
    raw_file_id: str | None = None
    column_mapping: dict[str, str] | None = None


class ImportPreviewRequest(BaseModel):
    filename: str = "uploaded.txt"
    text: str
    expected_radius_mm: float | None = None
    section_z: list[float] | None = None
    column_mapping: dict[str, str] | None = None


class ReevaluateRequest(BaseModel):
    tolerance: ToleranceSpec
    settings: InspectionSettings | None = None


class NominalPreviewRequest(BaseModel):
    setup: SetupSpec
