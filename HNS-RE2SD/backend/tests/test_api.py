import os
import tempfile

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from hns_re2sd.synthetic import generate_synthetic_cmm, truth_to_cmm_text

TMP = tempfile.mkdtemp(prefix="hns_api_test_")
os.environ["HNS_DB_PATH"] = os.path.join(TMP, "test.db")
os.environ["HNS_REPORT_DIR"] = os.path.join(TMP, "reports")
db.init_db()

client = TestClient(app)

SETUP = {
    "name": "API Verification Shaft",
    "nominal_diameter_mm": 50.0,
    "length_mm": 100.0,
    "sections": 10,
    "points_per_section": 10,
    "margin_mm": 5.0,
    "start_angle_deg": 0.0,
}
SETTINGS = {
    "point_mode": "surface",
    "surface_confirmed": True,
    "header_confirmed": True,
    "ijk_meaning": "surface_normal",
    "axial_datum_mode": "first_section_convention",
}
TOL = {"kind": "custom", "upper_deviation_um": 1.0, "lower_deviation_um": -25.0, "uncertainty_um": 0.0}


def test_health_and_iso_table():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    it = client.get("/api/iso-table").json()
    r50 = next(r for r in it["ranges"] if (r["over_mm"], r["up_to_and_including_mm"]) == (30, 50))
    assert r50["IT_um"]["h7"] == 25


def test_nominal_preview_and_export():
    r = client.post("/api/nominal/preview", json={"setup": SETUP})
    assert r.status_code == 200
    assert r.json()["count"] == 100
    e = client.post("/api/nominal/export", json={"setup": SETUP})
    assert e.status_code == 200
    assert "ID;SECTION;X;Y;Z;I;J;K" in e.text
    assert "PT_001;SEC_01;25.0000;0.0000;5.0000" in e.text


def test_import_preview_header_parsing():
    text = truth_to_cmm_text(generate_synthetic_cmm())
    r = client.post("/api/import/preview", json={"filename": "demo.txt", "text": text})
    assert r.status_code == 200
    d = r.json()
    assert d["accepted_count"] == 100
    assert d["header_metadata"]["nominal_diameter_mm"] == 50.0
    assert d["header_metadata"]["strategy_total_points"] == 100
    assert len(d["preview_rows"]) == 25
    assert d["rejected_rows"] == []


def test_full_workflow_reevaluation_and_pdf():
    tr = generate_synthetic_cmm(diameter_bias_mm=0.010, noise_sigma_mm=0.0005, seed=17)
    text = truth_to_cmm_text(tr)
    payload = {
        "setup": SETUP, "settings": SETTINGS,
        "tolerance": {"kind": "iso_h", "grade": "h7", "iso_table_verified": True},
        "filename": "synthetic_api.txt", "text": text,
    }
    r = client.post("/api/inspections", json=payload)
    assert r.status_code == 200, r.text
    d = r.json()
    iid = d["inspection_id"]
    assert d["verdict"] == "FAIL"
    raw_sha = d["result"]["input"]["sha256"]

    rr = client.post(f"/api/inspections/{iid}/reevaluate", json={
        "tolerance": {"kind": "custom", "upper_deviation_um": 20.0, "lower_deviation_um": -25.0}
    })
    assert rr.status_code == 200, rr.text
    assert rr.json()["verdict"] == "PASS"
    assert rr.json()["sequence"] == 2
    assert rr.json()["result"]["input"]["sha256"] == raw_sha

    hist = client.get(f"/api/inspections/{iid}/history").json()["evaluations"]
    assert len(hist) == 2
    assert hist[0]["verdict"] == "FAIL" and hist[1]["verdict"] == "PASS"

    full = client.get(f"/api/inspections/{iid}").json()
    assert len(full["evaluations"]) == 2
    assert full["result"]["input"]["records_fingerprint_unchanged"] is True

    raw = client.get(f"/api/inspections/{iid}/raw")
    assert raw.status_code == 200
    assert raw.text == text

    pdf = client.get(f"/api/inspections/{iid}/pdf")
    assert pdf.status_code == 200
    assert pdf.content[:5] == b"%PDF-"
    assert len(pdf.content) > 15000
    pdf_first = client.get(f"/api/inspections/{iid}/pdf?evaluation_id={hist[0]['id']}")
    assert pdf_first.status_code == 200 and pdf_first.content[:5] == b"%PDF-"

    listed = client.get("/api/inspections").json()["inspections"]
    assert any(x["id"] == iid for x in listed)


def test_invalid_settings_rejected():
    r = client.post("/api/inspections", json={
        "setup": SETUP,
        "settings": {**SETTINGS, "point_mode": "unknown"},
        "tolerance": SETTINGS and {"kind": "iso_h", "grade": "h7", "iso_table_verified": False},
        "filename": "x.txt",
        "text": truth_to_cmm_text(generate_synthetic_cmm()),
    })
    assert r.status_code == 200
    assert r.json()["verdict"] == "NOT_EVALUATED"


def test_api_no_point_mode_default_gives_not_evaluated():
    text = truth_to_cmm_text(generate_synthetic_cmm(noise_sigma_mm=0.0), decimals=9)
    # point_mode and probe_radius_mm are omitted entirely from the request.
    settings = {k: v for k, v in SETTINGS.items() if k != "point_mode"}
    r = client.post("/api/inspections", json={
        "setup": SETUP,
        "settings": settings,
        "tolerance": {"kind": "iso_h", "grade": "h7", "iso_table_verified": True},
        "filename": "no_mode.txt",
        "text": text,
    })
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["verdict"] == "NOT_EVALUATED"
    verdict = d["result"]["verdict"]
    assert verdict["status"] == "NOT_EVALUATED"
    assert verdict["limits"] is None
    assert verdict["checked_values"] == []
    assert d["result"]["probe"]["selected_point_mode"] is None
    assert d["result"]["probe"]["mode"] == "unknown"
    assert d["result"]["probe"]["probe_radius_input_mm"] is None

    # Even re-evaluating with an ISO h7 tolerance keeps NOT_EVALUATED (no mode = no verdict).
    rr = client.post(f"/api/inspections/{d['inspection_id']}/reevaluate", json={
        "tolerance": {"kind": "iso_h", "grade": "h7", "iso_table_verified": True}
    })
    assert rr.status_code == 200, rr.text
    assert rr.json()["verdict"] == "NOT_EVALUATED"


def test_pdf_rejected_rows_are_excluded_not_included():
    fitz = pytest.importorskip("fitz")
    text = truth_to_cmm_text(generate_synthetic_cmm(noise_sigma_mm=0.0), decimals=9)
    bad = text + "PT_BAD;SEC_01;NOTANUMBER;0;5;1;0;0\n"
    r = client.post("/api/inspections", json={
        "setup": SETUP,
        "settings": {**SETTINGS, "allow_rejected_rows": True},
        "tolerance": {"kind": "iso_h", "grade": "h7", "iso_table_verified": True},
        "filename": "rejected_rows.txt",
        "text": bad,
    })
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["verdict"] == "INCONCLUSIVE"
    assert d["result"]["verdict"].get("overridden_from") == "PASS"
    assert len(d["result"]["input"]["rejected_rows"]) == 1

    pdf = client.get(f"/api/inspections/{d['inspection_id']}/pdf")
    assert pdf.status_code == 200
    assert pdf.content[:5] == b"%PDF-"
    doc = fitz.open(stream=pdf.content, filetype="pdf")
    flat = " ".join("\n".join(page.get_text() for page in doc).split())
    assert "explicitly confirmed to be excluded" in flat
    assert "explicitly confirmed to be included" not in flat
    assert "excluded from evaluation" in flat
    assert "INCONCLUSIVE" in flat
    assert "A PASS is not allowed" in flat
    assert "Compared @1e-6" in flat
    assert "rounded to 1e-6 mm" in flat
