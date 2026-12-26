"""ISO 286 shaft tolerance lookup, custom limits and PASS/FAIL/INCONCLUSIVE verdict.

Comparison rule (documented and printed in reports):
  * Diameters and limits are rounded to 1e-6 mm (0.001 um, decimal half away from zero)
    before comparison. This removes binary floating-point artefacts and matches the
    resolution of CMM text files; a value of 50.0000004 mm compares as 50.000000 mm.
  * Limits are inclusive: lower <= value <= upper passes when U = 0.
  * When U > 0, a value within U of either limit yields INCONCLUSIVE; a value
    outside the limits by more than U yields FAIL.
  * Display rounding (4 decimals for mm, 2 for um) is for presentation only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Iterable

TABLE_PATH = Path(__file__).parent / "data" / "iso286_shaft_h.json"
COMPARISON_DECIMALS = 6
COMPARISON_QUANTUM = Decimal("0.000001")  # 1e-6 mm = 0.001 um
ROUNDING_RULE = (
    "Diameter values and limits are rounded to 1e-6 mm (0.001 um, half away from zero) before comparison; "
    "limits inclusive when U = 0. With U > 0: any value within U of a limit -> INCONCLUSIVE; "
    "outside by > U -> FAIL. Display rounding: 4 decimals (mm), 2 decimals (um)."
)


def round_to_comparison_grid(value_mm: float) -> float:
    """Round a length in mm to the 1e-6 mm comparison grid (decimal, half away from zero)."""
    return float(Decimal(repr(float(value_mm))).quantize(COMPARISON_QUANTUM, rounding=ROUND_HALF_UP))
DEFAULT_CRITERION_TEXT = (
    "PASS only if every per-section diameter and every available two-point diameter "
    "is within the specified limits (size criterion; form/coaxiality/runout excluded)."
)


class ToleranceError(ValueError):
    """Raised for unverified ranges, unverified tables or invalid tolerance specs."""


@dataclass(frozen=True)
class ToleranceLimits:
    kind: str  # 'iso_h' or 'custom'
    label: str
    upper_deviation_um: float
    lower_deviation_um: float
    lower_mm: float
    upper_mm: float
    it_um: float | None = None
    source: str | None = None
    range_source: str | None = None
    table_verified_by_user: bool = False


@dataclass
class CheckedValue:
    category: str  # 'section_diameter' or 'two_point_diameter'
    name: str
    value_mm: float
    compared_value_mm: float
    margin_to_nearest_limit_mm: float
    within_limits: bool
    within_uncertainty_of_limit: bool
    outside_beyond_uncertainty: bool
    status: str = "PASS"  # PASS | FAIL | INCONCLUSIVE for this diameter


@dataclass
class Verdict:
    status: str  # PASS | FAIL | INCONCLUSIVE | NOT_EVALUATED
    reason: str
    criterion: str
    limits: ToleranceLimits
    uncertainty_um: float
    checked_values: list[CheckedValue] = field(default_factory=list)
    causing_values: list[CheckedValue] = field(default_factory=list)
    provisional: bool = False
    rounding_rule: str = ROUNDING_RULE


def load_iso_table() -> dict:
    with TABLE_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def iso_h_limits(
    nominal_diameter_mm: float,
    grade: str,
    table_verified_by_user: bool = False,
    table: dict | None = None,
) -> ToleranceLimits:
    """Return h-class shaft limits from the stored, citable ISO 286 data file."""
    if nominal_diameter_mm <= 0:
        raise ToleranceError("Nominal diameter must be > 0 mm")
    tbl = table or load_iso_table()
    if grade not in ("h5", "h6", "h7", "h8", "h11"):
        raise ToleranceError(f"Unsupported ISO grade: {grade}")
    match = None
    for r in tbl["ranges"]:
        if r["over_mm"] < nominal_diameter_mm <= r["up_to_and_including_mm"]:
            match = r
            break
    if match is None:
        raise ToleranceError(
            f"No verified ISO 286 size range for D = {nominal_diameter_mm:g} mm in the stored table. "
            "Select custom upper/lower limits or add and verify the required range; it will not be guessed."
        )
    if not table_verified_by_user:
        raise ToleranceError(
            "The ISO 286 tolerance table has not been verified by the user. "
            "Confirm the displayed IT values before an ISO-class verdict is issued."
        )
    it_um = float(match["IT_um"][grade])
    es_um = float(tbl["shaft_fundamental_deviation"]["es_um"])
    ei_um = es_um - it_um
    return ToleranceLimits(
        kind="iso_h",
        label=f"ISO 286 {grade} shaft ({match['over_mm']:g} < D <= {match['up_to_and_including_mm']:g} mm)",
        upper_deviation_um=es_um,
        lower_deviation_um=ei_um,
        lower_mm=nominal_diameter_mm + ei_um / 1000.0,
        upper_mm=nominal_diameter_mm + es_um / 1000.0,
        it_um=it_um,
        source=tbl["standard"],
        range_source=match.get("source"),
        table_verified_by_user=True,
    )


def custom_limits(
    nominal_diameter_mm: float,
    upper_deviation_um: float,
    lower_deviation_um: float,
) -> ToleranceLimits:
    if lower_deviation_um > upper_deviation_um:
        raise ToleranceError("Lower deviation must not exceed upper deviation")
    return ToleranceLimits(
        kind="custom",
        label=f"Custom ({lower_deviation_um:g} / {upper_deviation_um:g} um)",
        upper_deviation_um=float(upper_deviation_um),
        lower_deviation_um=float(lower_deviation_um),
        lower_mm=nominal_diameter_mm + lower_deviation_um / 1000.0,
        upper_mm=nominal_diameter_mm + upper_deviation_um / 1000.0,
        it_um=float(upper_deviation_um - lower_deviation_um),
        source="User-specified custom limits",
        table_verified_by_user=False,
    )


def evaluate_verdict(
    limits: ToleranceLimits,
    section_diameters_mm: Iterable[float],
    two_point_diameters_mm: Iterable[float],
    uncertainty_um: float = 0.0,
    include_fitted_diameter: bool = False,
    fitted_diameter_mm: float | None = None,
    criterion: str = DEFAULT_CRITERION_TEXT,
    provisional: bool = False,
) -> Verdict:
    """Evaluate size criterion with optional measurement uncertainty guard band."""
    if uncertainty_um < 0:
        raise ToleranceError("Measurement uncertainty U must be >= 0")
    U = uncertainty_um / 1000.0
    checked: list[CheckedValue] = []
    items: list[tuple[str, str, float]] = (
        [("section_diameter", f"SEC {i:02d}", float(v)) for i, v in enumerate(section_diameters_mm, 1)]
        + [("two_point_diameter", f"2PT {i:02d}", float(v)) for i, v in enumerate(two_point_diameters_mm, 1)]
    )
    if include_fitted_diameter and fitted_diameter_mm is not None:
        items.append(("fitted_diameter", "Least-squares fitted diameter", float(fitted_diameter_mm)))

    lo_cmp = round_to_comparison_grid(limits.lower_mm)
    hi_cmp = round_to_comparison_grid(limits.upper_mm)
    for category, name, val in items:
        val_cmp = round_to_comparison_grid(val)
        margin = min(val_cmp - lo_cmp, hi_cmp - val_cmp)
        outside = margin < -U
        guard = (not outside) and (U > 0 and margin <= U)
        checked.append(
            CheckedValue(
                category=category,
                name=name,
                value_mm=val,
                compared_value_mm=val_cmp,
                margin_to_nearest_limit_mm=margin,
                within_limits=(lo_cmp <= val_cmp <= hi_cmp),
                within_uncertainty_of_limit=guard,
                outside_beyond_uncertainty=outside,
                status="FAIL" if outside else ("INCONCLUSIVE" if guard else "PASS"),
            )
        )

    outside = [c for c in checked if c.outside_beyond_uncertainty]
    guard = [c for c in checked if c.within_uncertainty_of_limit]
    if outside:
        status = "FAIL"
        causing = outside
        worst = min(c.margin_to_nearest_limit_mm for c in outside)
        reason = (
            f"{len(outside)} checked diameter(s) outside [{lo_cmp:.6f}, {hi_cmp:.6f}] mm "
            f"by more than U = {uncertainty_um:g} um (worst margin {worst * 1000:+.3f} um); "
            f"first cause: {causing[0].name} = {causing[0].compared_value_mm:.6f} mm."
        )
    elif guard:
        status = "INCONCLUSIVE"
        causing = guard
        reason = (
            f"{len(guard)} checked diameter(s) lie within U = {uncertainty_um:g} um of a limit; "
            f"first guard-band value: {causing[0].name} = {causing[0].compared_value_mm:.6f} mm."
        )
    else:
        status = "PASS"
        causing = []
        reason = (
            f"All {len(checked)} checked diameters lie within [{lo_cmp:.6f}, "
            f"{hi_cmp:.6f}] mm with margin > U = {uncertainty_um:g} um."
        )
    return Verdict(
        status=status,
        reason=reason,
        criterion=criterion,
        limits=limits,
        uncertainty_um=float(uncertainty_um),
        checked_values=checked,
        causing_values=causing,
        provisional=provisional,
    )
