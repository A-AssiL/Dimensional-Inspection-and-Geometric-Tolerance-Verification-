"""CMM point-file import/export with full traceability.

Rules enforced here:
  * Original imported coordinates are NEVER modified (no scaling, rounding, filtering).
  * '#' header lines are parsed for metadata, never silently ignored.
  * Every rejected row carries its 1-based line number and raw text.
  * Only X, Y, Z are required; ID, SECTION and I, J, K are optional.
  * Semicolon, comma, tab or whitespace (space-separated) delimiters; decimal commas
    are accepted with semicolon or whitespace delimiters.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import re

import numpy as np
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping

from .geometry import NominalPoint

HEADER_PATTERNS = {
    "nominal_diameter_mm": re.compile(r"(?:DIAM[EÈ]TRE\s*NOMINAL|NOMINAL\s*DIAMETER)\s*[:=]\s*([-+]?\d+(?:[.,]\d+)?)", re.I),
    "height_mm": re.compile(r"(?:HAUTEUR|HEIGHT|LONGUEUR|LENGTH)\s*[:=]\s*([-+]?\d+(?:[.,]\d+)?)", re.I),
    "strategy": re.compile(r"STRAT[EÉ]GIE|STRATEGY", re.I),
    "units": re.compile(r"UNIT[EÉ]S|UNITS", re.I),
}

CANONICAL_COLUMNS = {
    "id": ("id", "pt", "point", "point_id", "ident"),
    "section": ("section", "sec", "sec_id", "section_id", "z_section", "coupe"),
    "x": ("x", "x_mm"),
    "y": ("y", "y_mm"),
    "z": ("z", "z_mm"),
    "i": ("i", "nx", "ni"),
    "j": ("j", "ny", "nj"),
    "k": ("k", "nz", "nk"),
}


@dataclass(frozen=True)
class MeasuredRecord:
    line_no: int
    id: str | None
    section: str | None
    x: float
    y: float
    z: float
    i: float | None
    j: float | None
    k: float | None
    derived_section: str | None = None


@dataclass(frozen=True)
class RejectedRow:
    line_no: int
    raw: str
    reason: str


@dataclass
class ImportPreview:
    filename: str
    sha256: str
    raw_bytes: int
    delimiter: str
    decimal_comma: bool
    header_comments: list[str]
    header_metadata: dict[str, str | float | None]
    detected_columns: list[str]
    column_mapping: dict[str, str | None]
    records: list[MeasuredRecord]
    rejected_rows: list[RejectedRow]
    warnings: list[str]
    section_counts: dict[str, int]
    duplicate_ids: list[str] = field(default_factory=list)
    duplicate_coordinates: list[int] = field(default_factory=list)
    derived_section_count: int = 0

    @property
    def accepted_count(self) -> int:
        return len(self.records)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse_number(token: str, decimal_comma: bool) -> float:
    t = token.strip()
    if not t:
        raise ValueError("empty numeric field")
    if decimal_comma:
        t = t.replace(",", ".")
    elif "," in t:
        # Only possible for a quoted decimal-comma field in a comma-delimited file.
        if t.count(",") == 1 and "." not in t:
            t = t.replace(",", ".")
        else:
            raise ValueError(f"malformed numeric field '{token}'")
    val = float(t)
    if not math.isfinite(val):
        raise ValueError(f"non-finite value '{token}'")
    return val


def parse_header_metadata(comment_lines: Iterable[str]) -> dict[str, str | float | None]:
    text = "\n".join(comment_lines)
    meta: dict[str, str | float | None] = {
        "nominal_diameter_mm": None,
        "height_mm": None,
        "strategy": None,
        "units": None,
        "strategy_sections": None,
        "strategy_points_per_section": None,
        "strategy_total_points": None,
    }
    m = HEADER_PATTERNS["nominal_diameter_mm"].search(text)
    if m:
        meta["nominal_diameter_mm"] = float(m.group(1).replace(",", "."))
    m = HEADER_PATTERNS["height_mm"].search(text)
    if m:
        meta["height_mm"] = float(m.group(1).replace(",", "."))
    for line in comment_lines:
        if HEADER_PATTERNS["strategy"].search(line):
            meta["strategy"] = line.lstrip("# \t").strip()
            break
    for line in comment_lines:
        if HEADER_PATTERNS["units"].search(line):
            tail = line.split(":", 1)[-1].strip() if ":" in line else line.lstrip("# \t").strip()
            meta["units"] = tail
            break
    if meta["strategy"]:
        s = re.search(r"(\d+)\s*(?:SECTIONS|SECTIONS?|COUPES?)", meta["strategy"], re.I)
        p = re.search(r"(\d+)\s*(?:POINTS|PTS|POINTS?)", meta["strategy"], re.I)
        t = re.search(r"=\s*(\d+)\s*(?:POINTS|PTS)?", meta["strategy"], re.I)
        if s:
            meta["strategy_sections"] = int(s.group(1))
        if p:
            meta["strategy_points_per_section"] = int(p.group(1))
        if t:
            meta["strategy_total_points"] = int(t.group(1))
    return meta


def detect_delimiter(data_lines: list[str]) -> tuple[str, bool]:
    """Return (delimiter, decimal_comma).

    Supports ';' (decimal comma), tab, ',' and whitespace/space-separated TXT
    (with '.' or ',' decimals). Space-separated rows split on runs of whitespace.
    """
    lines = [ln.strip() for ln in data_lines if ln.strip()]
    if not lines:
        return ";", False
    if any(";" in ln for ln in lines):
        return ";", True
    if any("\t" in ln for ln in lines):
        return "\t", False
    # Whitespace-separated layout (with or without a column header): every row
    # splits into at least 3 non-empty tokens, unlike comma-delimited headers.
    if all(len(ln.split()) >= 3 for ln in lines[:min(len(lines), 5)]):
        decimal_comma = any(re.search(r"(?<=\d),(?=\d)", ln) for ln in lines)
        return " ", decimal_comma
    if any("," in ln for ln in lines):
        return ",", False
    return ";", False


def _split_cells(line: str, delimiter: str) -> list[str]:
    if delimiter == " ":
        return line.split()
    return next(csv.reader([line], delimiter=delimiter))


def auto_map_columns(columns: list[str]) -> dict[str, str | None]:
    norm = {c.strip().lower(): c for c in columns}
    mapping: dict[str, str | None] = {}
    for canonical, aliases in CANONICAL_COLUMNS.items():
        found = None
        for alias in aliases:
            if alias in norm:
                found = norm[alias]
                break
        mapping[canonical] = found
    return mapping


HEADERLESS_LAYOUTS = {
    3: ["X", "Y", "Z"],
    5: ["ID", "X", "Y", "Z", "EXTRA"],
    6: ["X", "Y", "Z", "I", "J", "K"],
    7: ["ID", "X", "Y", "Z", "I", "J", "K"],
    8: ["ID", "SECTION", "X", "Y", "Z", "I", "J", "K"],
    9: ["ID", "SECTION", "X", "Y", "Z", "I", "J", "K", "EXTRA"],
}


def parse_cmm_text(
    text: str,
    filename: str = "uploaded.txt",
    column_mapping: Mapping[str, str] | None = None,
    expected_radius_mm: float | None = None,
    section_z_hint: Iterable[float] | None = None,
) -> ImportPreview:
    """Parse CMM text without altering any accepted coordinate.

    `section_z_hint` (nominal section z positions in mm) enables deriving a
    SECTION label from Z for files that have no SECTION column. Raw coordinates
    are never modified; the derived label is recorded as diagnostic metadata.
    """
    raw_bytes = text.encode("utf-8")
    sha = sha256_bytes(raw_bytes)
    lines = text.lstrip("\ufeff").splitlines()
    comments = [ln for ln in lines if ln.lstrip().startswith("#")]
    data_lines = [ln for ln in lines if not ln.lstrip().startswith("#") and ln.strip()]
    meta = parse_header_metadata(comments)
    delimiter, decimal_comma = detect_delimiter(data_lines)

    warnings: list[str] = []
    rejected: list[RejectedRow] = []
    records: list[MeasuredRecord] = []

    if not data_lines:
        return ImportPreview(
            filename=filename, sha256=sha, raw_bytes=len(raw_bytes), delimiter=delimiter,
            decimal_comma=decimal_comma, header_comments=comments, header_metadata=meta,
            detected_columns=[], column_mapping={}, records=[], rejected_rows=[],
            warnings=["No data rows found"], section_counts={},
        )

    header_line_no = next(i + 1 for i, ln in enumerate(lines) if ln == data_lines[0])
    header_cells = _split_cells(data_lines[0], delimiter)
    looks_like_header = any(c.strip().lower() in {a for aliases in CANONICAL_COLUMNS.values() for a in aliases} for c in header_cells)
    if looks_like_header:
        columns = [c.strip() for c in header_cells]
        body = [(header_line_no + idx + 1, ln) for idx, ln in enumerate(data_lines[1:])]
    else:
        # Headerless file: assign positional names according to column count.
        # Files with no ID or SECTION (e.g. X;Y;Z or X;Y;Z;I;J;K) are supported.
        n = len(header_cells)
        positional = HEADERLESS_LAYOUTS.get(n)
        if positional is None:
            return ImportPreview(
                filename=filename, sha256=sha, raw_bytes=len(raw_bytes), delimiter=delimiter,
                decimal_comma=decimal_comma, header_comments=comments, header_metadata=meta,
                detected_columns=[c.strip() for c in header_cells], column_mapping={},
                records=[], rejected_rows=[RejectedRow(header_line_no, data_lines[0],
                                                       f"unsupported headerless column count {n}")],
                warnings=warnings, section_counts={},
            )
        columns = positional
        body = [(header_line_no + idx + 1, ln) for idx, ln in enumerate(data_lines)]
        warnings.append(f"No column header detected; assumed positional columns: {', '.join(positional)}")

    mapping = auto_map_columns(columns) if column_mapping is None else {
        k: column_mapping.get(k) for k in CANONICAL_COLUMNS
    }
    for req in ("x", "y", "z"):
        if not mapping.get(req):
            return ImportPreview(
                filename=filename, sha256=sha, raw_bytes=len(raw_bytes), delimiter=delimiter,
                decimal_comma=decimal_comma, header_comments=comments, header_metadata=meta,
                detected_columns=columns, column_mapping=mapping, records=[],
                rejected_rows=[RejectedRow(header_line_no, data_lines[0], f"Required column '{req.upper()}' not mapped")],
                warnings=warnings, section_counts={},
            )

    idx = {c: i for i, c in enumerate(columns)}

    def cell(cells: list[str], key: str) -> str | None:
        col = mapping.get(key)
        if col is None or col not in idx or idx[col] >= len(cells):
            return None
        return cells[idx[col]].strip()

    for line_no, line in body:
        try:
            cells = _split_cells(line, delimiter)
            if len(cells) < len(columns) - 1:
                raise ValueError(f"expected {len(columns)} columns, found {len(cells)}")
            sx, sy, sz = cell(cells, "x"), cell(cells, "y"), cell(cells, "z")
            if sx is None or sy is None or sz is None:
                raise ValueError("missing required X/Y/Z field")
            x, y, z = (_parse_number(v, decimal_comma) for v in (sx, sy, sz))
            ijk = []
            for key in ("i", "j", "k"):
                raw = cell(cells, key)
                ijk.append(None if raw is None or raw == "" else _parse_number(raw, decimal_comma))
            rid = cell(cells, "id") or None
            sec = cell(cells, "section") or None
            records.append(MeasuredRecord(line_no, rid, sec, x, y, z, ijk[0], ijk[1], ijk[2]))
        except (ValueError, StopIteration, csv.Error) as exc:
            rejected.append(RejectedRow(line_no, line, str(exc)))

    seen_ids: dict[str, int] = {}
    duplicate_ids: list[str] = []
    for rec in records:
        if rec.id is not None:
            if rec.id in seen_ids:
                duplicate_ids.append(rec.id)
                rejected.append(RejectedRow(rec.line_no, f"{rec.id} (duplicate ID)", f"duplicate ID already seen at line {seen_ids[rec.id]}"))
            else:
                seen_ids[rec.id] = rec.line_no
    # Remove records whose IDs were rejected as duplicates, preserving order.
    bad_lines = {r.line_no for r in rejected}
    records = [r for r in records if r.line_no not in bad_lines]

    seen_coords: dict[tuple[float, float, float], int] = {}
    duplicate_coordinates: list[int] = []
    for rec in records:
        key = (rec.x, rec.y, rec.z)
        if key in seen_coords:
            duplicate_coordinates.append(rec.line_no)
            rejected.append(RejectedRow(rec.line_no, f"XYZ={key}", f"duplicate coordinates already seen at line {seen_coords[key]}"))
        else:
            seen_coords[key] = rec.line_no
    bad_lines = {r.line_no for r in rejected}
    records = [r for r in records if r.line_no not in bad_lines]

    # Derive a section label from Z for files without a SECTION column, using
    # the nominal section z positions. Only metadata is added; raw XYZ stay exact.
    derived_sections: list[MeasuredRecord] = []
    derived_count = 0
    z_refs = sorted(float(z) for z in (section_z_hint or []))
    for rec in records:
        if rec.section is None and z_refs:
            nearest = min(z_refs, key=lambda z: abs(rec.z - z))
            label = f"SEC_{z_refs.index(nearest) + 1:02d}"
            derived_sections.append(
                MeasuredRecord(rec.line_no, rec.id, rec.section, rec.x, rec.y, rec.z,
                               rec.i, rec.j, rec.k, derived_section=label)
            )
            derived_count += 1
        else:
            derived_sections.append(rec)
    records = derived_sections
    if derived_count:
        warnings.append(
            f"Section missing for {derived_count} row(s): section label derived from nearest nominal Z "
            "(metadata only; raw coordinates unchanged)."
        )

    section_counts: dict[str, int] = {}
    for rec in records:
        key = rec.section or rec.derived_section or "(unassigned)"
        section_counts[key] = section_counts.get(key, 0) + 1

    # Unit sanity check: compare median XY radius to header/setup nominal radius.
    header_d = meta.get("nominal_diameter_mm") or 0.0
    radius_ref = expected_radius_mm or (float(header_d) / 2.0 if header_d else None)
    if radius_ref and radius_ref > 0 and records:
        radii = [math.hypot(r.x, r.y) for r in records]
        med = float(np.median(radii))
        ratio = med / radius_ref
        if 900 < ratio < 1100:
            warnings.append(f"Median XY radius ratio {ratio:.1f} suggests micrometres; values were NOT converted.")
        elif 24 < ratio < 26:
            warnings.append(f"Median XY radius ratio {ratio:.3f} suggests inches; values were NOT converted.")
        elif ratio < 0.1 or ratio > 10:
            warnings.append(f"Median XY radius {med:.4g} mm differs strongly from expected {radius_ref:.4g} mm (ratio {ratio:.3g}); verify units.")

    return ImportPreview(
        filename=filename, sha256=sha, raw_bytes=len(raw_bytes), delimiter=delimiter,
        decimal_comma=decimal_comma, header_comments=comments, header_metadata=meta,
        detected_columns=columns, column_mapping=mapping, records=records,
        rejected_rows=sorted(rejected, key=lambda r: r.line_no), warnings=warnings,
        section_counts=section_counts, duplicate_ids=duplicate_ids,
        duplicate_coordinates=duplicate_coordinates, derived_section_count=derived_count,
    )


def records_to_arrays(records: list[MeasuredRecord]) -> dict[str, object]:
    xyz = [[r.x, r.y, r.z] for r in records]
    has_ijk = all(r.i is not None and r.j is not None and r.k is not None for r in records)
    ijk = [[r.i or 0.0, r.j or 0.0, r.k or 0.0] for r in records] if has_ijk else None
    return {
        "xyz": xyz,
        "ijk": ijk,
        "ids": [r.id for r in records],
        "sections": [r.section for r in records],
        "line_numbers": [r.line_no for r in records],
        "sections": [r.section or r.derived_section for r in records],
        "derived_sections": [r.derived_section for r in records],
        "has_ijk": has_ijk,
    }


def export_nominal_csv(
    points: Iterable[NominalPoint],
    path: str | Path,
    title: str = "NOMINAL POINTS",
    diameter_mm: float | None = None,
    length_mm: float | None = None,
    delimiter: str = ";",
) -> Path:
    pts = list(points)
    n_sections = len({p.section for p in pts})
    n_per = len(pts) // n_sections if n_sections else 0
    zs = [p.z for p in pts]
    diam = diameter_mm if diameter_mm is not None else 2 * max(math.hypot(p.x, p.y) for p in pts)
    if length_mm is not None:
        length = length_mm
    elif zs and min(zs) > 0:
        length = max(zs) + min(zs)  # symmetric end margins
    else:
        length = max(zs) - min(zs) if zs else 0.0
    out = Path(path)
    sep = delimiter
    lines = [
        "# FICHIER NOMINAL - HNS-RE2SD",
        f"# ELEMENT : {title}",
        f"# DIAMETRE NOMINAL : {diam:.3f} mm | HAUTEUR : {length:.3f} mm",
        f"# STRATEGIE : {n_sections} SECTIONS x {n_per} POINTS = {len(pts)} POINTS",
        f"# UNITES : mm | FORMAT : {sep.join(['ID', 'SECTION', 'X', 'Y', 'Z', 'I', 'J', 'K'])}",
        sep.join(["ID", "SECTION", "X", "Y", "Z", "I", "J", "K"]),
    ]
    for p in pts:
        lines.append(sep.join([
            p.id, p.section, f"{p.x:.4f}", f"{p.y:.4f}", f"{p.z:.4f}",
            f"{p.i:.6f}", f"{p.j:.6f}", f"{p.k:.6f}",
        ]))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def export_points_table(point_rows: Iterable[Mapping[str, object]], path: str | Path,
                        delimiter: str = ";") -> Path:
    """Export theoretical, corrected and measured point coordinates and deviations.

    Only computed/derived values are exported; raw XYZ are copied without rounding.
    """
    rows = list(point_rows)
    cols = [
        "line_no", "raw_id", "raw_section", "assigned_nominal_id", "assigned_section",
        "theoretical_x_mm", "theoretical_y_mm", "theoretical_z_mm",
        "corrected_x_mm", "corrected_y_mm", "corrected_z_mm",
        "raw_x_mm", "raw_y_mm", "raw_z_mm",
        "dx_mm", "dy_mm", "dz_mm", "radial_deviation_mm",
        "part_x_mm", "part_y_mm", "part_z_mm", "radial_mm",
        "radial_residual_mm", "axial_residual_mm", "flagged_outlier",
    ]
    lines = [
        "# HNS-RE2SD - THEORETICAL, CORRECTED AND MEASURED POINTS (mm)",
        "# Corrected theoretical = inverse alignment applied to nominal points; measured XYZ never modified.",
        delimiter.join(cols),
    ]
    for r in rows:
        cells = []
        for c in cols:
            v = r.get(c)
            if v is None or v == "":
                cells.append("")
            elif isinstance(v, float):
                cells.append(repr(v) if c.startswith("raw_") else f"{v:.9f}")
            elif isinstance(v, bool):
                cells.append("YES" if v else "NO")
            else:
                cells.append(str(v))
        lines.append(delimiter.join(cells))
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
