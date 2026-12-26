"""FastAPI application for HNS-RE2SD."""

from __future__ import annotations

import hashlib
from contextlib import asynccontextmanager
from pathlib import Path

from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from hns_re2sd import __version__
from hns_re2sd.cmm_io import auto_map_columns, export_nominal_csv, export_points_table, parse_cmm_text
from hns_re2sd.geometry import generate_nominal_points
from hns_re2sd.pipeline import InspectionError, run_inspection
from hns_re2sd.tolerances import load_iso_table

from . import db
from .reports import build_pdf_report
from .schemas import (
    CreateInspectionRequest,
    ImportPreviewRequest,
    NominalPreviewRequest,
    ReevaluateRequest,
)

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = ROOT / "frontend" / "dist"

@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="HNS-RE2SD Cylindrical Inspection API", version=__version__, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _decode(bytes_data: bytes) -> str:
    try:
        return bytes_data.decode("utf-8")
    except UnicodeDecodeError:
        return bytes_data.decode("latin-1")


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "version": __version__,
        "database": str(db.db_path()),
        "iso_table": load_iso_table(),
    }


@app.get("/api/iso-table")
def iso_table():
    return load_iso_table()


@app.get("/api/samples/{name}")
def get_sample(name: str):
    safe = Path(name).name
    path = ROOT / "samples" / safe
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Sample file not found")
    return Response(content=path.read_bytes(), media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{safe}"'})


@app.post("/api/nominal/preview")
def nominal_preview(req: NominalPreviewRequest):
    s = req.setup
    pts = generate_nominal_points(
        s.nominal_diameter_mm, s.length_mm, s.sections, s.points_per_section,
        s.margin_mm, s.start_angle_deg,
    )
    return {
        "count": len(pts),
        "points": [p.__dict__ for p in pts],
        "section_z": sorted({p.z for p in pts}),
    }


@app.post("/api/nominal/export")
def nominal_export(req: NominalPreviewRequest, format: Literal["csv", "txt"] = "csv"):
    """Export nominal points as semicolon CSV or comma TXT (both re-importable)."""
    s = req.setup
    pts = generate_nominal_points(
        s.nominal_diameter_mm, s.length_mm, s.sections, s.points_per_section,
        s.margin_mm, s.start_angle_deg,
    )
    ext = "txt" if format == "txt" else "csv"
    sep = "," if format == "txt" else ";"
    path = export_nominal_csv(
        pts, ROOT / "samples" / f"nominal_points.{ext}",
        title=s.name.upper(), diameter_mm=s.nominal_diameter_mm, length_mm=s.length_mm,
        delimiter=sep,
    )
    return Response(
        content=path.read_text(encoding="utf-8").encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="nominal_points.{ext}"'},
    )


@app.post("/api/import/preview")
def import_preview(req: ImportPreviewRequest):
    try:
        raw = req.text.encode("utf-8")
        pv = parse_cmm_text(
            req.text, filename=req.filename,
            column_mapping=req.column_mapping, expected_radius_mm=req.expected_radius_mm,
            section_z_hint=req.section_z,
        )
        return {
            "filename": req.filename,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size_bytes": len(raw),
            "delimiter": pv.delimiter,
            "decimal_comma": pv.decimal_comma,
            "header_comments": pv.header_comments,
            "header_metadata": pv.header_metadata,
            "detected_columns": pv.detected_columns,
            "column_mapping": pv.column_mapping,
            "accepted_count": pv.accepted_count,
            "section_counts": pv.section_counts,
            "warnings": pv.warnings,
            "rejected_rows": [r.__dict__ for r in pv.rejected_rows],
            "duplicate_ids": pv.duplicate_ids,
            "duplicate_coordinates": pv.duplicate_coordinates,
            "preview_rows": [r.__dict__ for r in pv.records[:25]],
        }
    except Exception as exc:  # pragma: no cover - defensive
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/inspections")
def create_inspection(req: CreateInspectionRequest):
    try:
        if req.raw_file_id:
            rf = db.get_raw_file(req.raw_file_id)
            if rf is None:
                raise HTTPException(status_code=404, detail="raw_file_id not found")
            content, filename = rf["content"], rf["filename"]
        elif req.text is not None:
            content, filename = req.text.encode("utf-8"), req.filename
        else:
            raise HTTPException(status_code=400, detail="Provide text or raw_file_id")

        text = _decode(content)
        sha = hashlib.sha256(content).hexdigest()
        setup = req.setup.model_dump()
        settings = req.settings.model_dump()
        tolerance = req.tolerance.model_dump()
        result = run_inspection(setup, text, filename, settings, tolerance)
        result["input"]["sha256"] = sha  # exact uploaded byte hash
        if req.column_mapping:
            result["input"]["column_mapping"] = req.column_mapping

        setup_id = db.save_setup(setup)
        raw_id = db.save_raw_file(filename, content, sha)
        iid, eid = db.save_inspection(setup_id, raw_id, settings, tolerance, result)
        return {
            "inspection_id": iid,
            "evaluation_id": eid,
            "verdict": result["verdict"]["status"],
            "provisional": result["provisional"],
            "result": result,
        }
    except InspectionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Inspection failed: {exc}") from exc


@app.get("/api/inspections")
def list_inspections():
    return {"inspections": db.list_inspections()}


@app.get("/api/inspections/{iid}")
def get_inspection(iid: str):
    rec = db.get_inspection(iid)
    if rec is None:
        raise HTTPException(status_code=404, detail="Inspection not found")
    rec.pop("raw_content", None)
    return rec


@app.get("/api/inspections/{iid}/export/points")
def export_points(iid: str, format: Literal["csv", "txt"] = "csv"):
    """Export theoretical, corrected and measured points with matched IDs and deviations."""
    rec = db.get_inspection(iid)
    if rec is None:
        raise HTTPException(status_code=404, detail="Inspection not found")
    ext = "txt" if format == "txt" else "csv"
    sep = "," if format == "txt" else ";"
    path = export_points_table(
        rec["result"]["deviations"]["point_rows"],
        ROOT / "data" / "reports" / f"points_{iid}.{ext}",
        delimiter=sep,
    )
    return Response(
        content=path.read_text(encoding="utf-8").encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="points_{iid}.{ext}"'},
    )


@app.get("/api/inspections/{iid}/raw")
def download_raw(iid: str):
    rec = db.get_inspection(iid)
    if rec is None:
        raise HTTPException(status_code=404, detail="Inspection not found")
    return Response(
        content=rec["raw_content"], media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{rec["filename"]}"'},
    )


@app.get("/api/inspections/{iid}/history")
def history(iid: str):
    rec = db.get_inspection(iid)
    if rec is None:
        raise HTTPException(status_code=404, detail="Inspection not found")
    return {"inspection_id": iid, "evaluations": rec["evaluations"]}


@app.post("/api/inspections/{iid}/reevaluate")
def reevaluate(iid: str, req: ReevaluateRequest):
    rec = db.get_inspection(iid)
    if rec is None:
        raise HTTPException(status_code=404, detail="Inspection not found")
    settings = req.settings.model_dump() if req.settings else rec["settings"]
    tolerance = req.tolerance.model_dump()
    setup = {
        "name": rec["part_name"],
        "nominal_diameter_mm": rec["nominal_diameter_mm"],
        "length_mm": rec["length_mm"],
        "sections": rec["sections"],
        "points_per_section": rec["points_per_section"],
        "margin_mm": rec["margin_mm"],
        "start_angle_deg": rec["start_angle_deg"],
    }
    text = _decode(rec["raw_content"])
    try:
        result = run_inspection(setup, text, rec["filename"], settings, tolerance)
    except InspectionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    result["input"]["sha256"] = hashlib.sha256(rec["raw_content"]).hexdigest()
    sequence = len(rec["evaluations"]) + 1
    eid = db.add_evaluation(iid, sequence, settings, tolerance, result)
    return {
        "inspection_id": iid, "evaluation_id": eid, "sequence": sequence,
        "verdict": result["verdict"]["status"], "provisional": result["provisional"],
        "result": result,
    }


@app.get("/api/inspections/{iid}/pdf")
def pdf_report(iid: str, evaluation_id: str | None = None):
    rec = db.get_inspection(iid)
    if rec is None:
        raise HTTPException(status_code=404, detail="Inspection not found")
    ev = None
    if evaluation_id:
        ev = next((e for e in rec["evaluations"] if e["id"] == evaluation_id), None)
        if ev is None:
            raise HTTPException(status_code=404, detail="Evaluation not found")
    try:
        data = build_pdf_report(rec, ev)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"PDF generation failed: {exc}") from exc
    suffix = f"_eval{ev['sequence']}" if ev else ""
    return Response(
        content=data, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="HNS-RE2SD_{iid}{suffix}.pdf"'},
    )


if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
