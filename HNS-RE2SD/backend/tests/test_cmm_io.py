import math

import pytest

from hns_re2sd.cmm_io import export_nominal_csv, parse_cmm_text, sha256_bytes
from hns_re2sd.geometry import generate_nominal_points
from hns_re2sd.synthetic import generate_synthetic_cmm, truth_to_cmm_text

HEADER = """# FICHIER BRUT DES POINTS MESURES - MMT
# ELEMENT : CYLINDRE_EXT_01 | DIAMETRE NOMINAL : 50.000 mm | HAUTEUR : 100.000 mm
# STRATEGIE : 10 SECTIONS x 10 POINTS = 100 POINTS
# UNITES : mm | FORMAT : ID;SECTION;X;Y;Z;I;J;K
ID;SECTION;X;Y;Z;I;J;K
PT_001;SEC_01;25.0017;0.0000;5.0000;1.000000;0.000000;0.000000
PT_002;SEC_01;20.2233;14.6931;5.0000;0.809017;0.587785;0.000000
"""


def test_header_metadata_and_two_rows():
    pv = parse_cmm_text(HEADER, "example.txt")
    assert pv.header_metadata["nominal_diameter_mm"] == 50.0
    assert pv.header_metadata["height_mm"] == 100.0
    assert pv.header_metadata["units"] == "mm | FORMAT : ID;SECTION;X;Y;Z;I;J;K"
    assert pv.header_metadata["strategy_sections"] == 10
    assert pv.header_metadata["strategy_points_per_section"] == 10
    assert pv.header_metadata["strategy_total_points"] == 100
    assert pv.delimiter == ";"
    assert pv.accepted_count == 2
    assert pv.records[0].id == "PT_001"
    assert pv.records[0].section == "SEC_01"
    assert pv.records[0].x == 25.0017
    assert pv.records[0].i == 1.0
    assert pv.sha256 == sha256_bytes(HEADER.encode("utf-8"))


def test_comma_delimiter_and_decimal_comma():
    text = "ID,SECTION,X,Y,Z,I,J,K\nPT_001,SEC_01,\"25,0017\",0.0,5.0,1.0,0.0,0.0\n"
    pv = parse_cmm_text(text)
    assert pv.delimiter == ","
    assert pv.decimal_comma is False
    assert pv.accepted_count == 1
    assert pv.records[0].x == 25.0017

    s = truth_to_cmm_text(generate_synthetic_cmm(sections=2, points_per_section=8), decimal_comma=True)
    pv2 = parse_cmm_text(s)
    assert pv2.delimiter == ";"
    assert pv2.decimal_comma is True
    assert pv2.accepted_count == 16
    assert pv2.rejected_rows == []


def test_rejected_rows_have_line_numbers_and_do_not_mutate_good_rows():
    bad = HEADER + "PT_003;SEC_01;NaN;1;5;1;0;0\nPT_001;SEC_01;25.0;0;5;1;0;0\nPT_004;SEC_01;25.0;0\n"
    pv = parse_cmm_text(bad)
    assert pv.accepted_count == 2
    assert [r.line_no for r in pv.rejected_rows] == [8, 9, 10]
    assert any("non-finite" in r.reason for r in pv.rejected_rows)
    assert any("duplicate ID" in r.reason for r in pv.rejected_rows)
    assert any("columns" in r.reason for r in pv.rejected_rows)
    assert pv.records[0].x == 25.0017  # original coordinates untouched


def test_duplicate_coordinates_detected():
    text = "X;Y;Z\n25;0;5\n25;0;5\n"
    pv = parse_cmm_text(text)
    assert pv.accepted_count == 1
    assert pv.duplicate_coordinates == [3]


def test_unit_mistake_warning_without_conversion():
    text = "ID;SECTION;X;Y;Z\nPT_001;SEC_01;25001.7;0;5\nPT_002;SEC_01;0;25001.7;5\n" \
           "PT_003;SEC_01;-25001.7;0;5\nPT_004;SEC_01;0;-25001.7;5\n"
    pv = parse_cmm_text(text, expected_radius_mm=25.0)
    assert any("micrometres" in w for w in pv.warnings)
    assert pv.records[0].x == 25001.7  # never auto-converted


def test_optional_id_section_ijk():
    text = "X;Y;Z\n25;0;5\n0;25;5\n-25;0;5\n0;-25;5\n25;0;15\n0;25;15\n-25;0;15\n0;-25;15\n"
    pv = parse_cmm_text(text)
    assert pv.accepted_count == 8
    assert all(r.id is None and r.section is None and r.i is None for r in pv.records)
    assert pv.section_counts == {"(unassigned)": 8}


def test_export_nominal_roundtrip(tmp_path):
    pts = generate_nominal_points(50.0, 100.0, 10, 10, 5.0)
    path = export_nominal_csv(pts, tmp_path / "nominal.csv")
    pv = parse_cmm_text(path.read_text(encoding="utf-8"), path.name)
    assert pv.accepted_count == 100
    assert pv.header_metadata["nominal_diameter_mm"] == 50.0
    assert pv.header_metadata["height_mm"] == 100.0
    assert pv.header_metadata["strategy_total_points"] == 100
    assert pv.section_counts == {f"SEC_{i:02d}": 10 for i in range(1, 11)}
    for rec, p in zip(pv.records, pts):
        assert math.isclose(rec.x, p.x, abs_tol=1e-4)
        assert math.isclose(rec.i, p.i, abs_tol=1e-6)
