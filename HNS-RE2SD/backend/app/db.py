"""SQLite persistence: immutable raw files, setups, inspections and re-evaluation history."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / "data" / "hns_re2sd.db"


def db_path() -> Path:
    return Path(os.environ.get("HNS_DB_PATH", str(DEFAULT_DB)))


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS raw_files (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                content BLOB NOT NULL,
                size_bytes INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS setups (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                nominal_diameter_mm REAL NOT NULL,
                length_mm REAL NOT NULL,
                sections INTEGER NOT NULL,
                points_per_section INTEGER NOT NULL,
                margin_mm REAL NOT NULL,
                start_angle_deg REAL NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS inspections (
                id TEXT PRIMARY KEY,
                setup_id TEXT NOT NULL REFERENCES setups(id),
                raw_file_id TEXT NOT NULL REFERENCES raw_files(id),
                settings_json TEXT NOT NULL,
                tolerance_json TEXT NOT NULL,
                result_json TEXT NOT NULL,
                verdict TEXT NOT NULL,
                provisional INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS evaluations (
                id TEXT PRIMARY KEY,
                inspection_id TEXT NOT NULL REFERENCES inspections(id),
                sequence INTEGER NOT NULL,
                tolerance_json TEXT NOT NULL,
                settings_json TEXT NOT NULL,
                result_json TEXT NOT NULL,
                verdict TEXT NOT NULL,
                verdict_reason TEXT NOT NULL,
                provisional INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(inspection_id, sequence)
            );
            CREATE INDEX IF NOT EXISTS idx_evaluations_inspection ON evaluations(inspection_id, sequence);
            """
        )


def save_raw_file(filename: str, content: bytes, sha256: str) -> str:
    rid = new_id("RAW")
    with connect() as conn:
        conn.execute(
            "INSERT INTO raw_files (id, filename, sha256, content, size_bytes, created_at) VALUES (?,?,?,?,?,?)",
            (rid, filename, sha256, sqlite3.Binary(content), len(content), now_iso()),
        )
    return rid


def get_raw_file(rid: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM raw_files WHERE id=?", (rid,)).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"], "filename": row["filename"], "sha256": row["sha256"],
        "content": bytes(row["content"]), "size_bytes": row["size_bytes"],
        "created_at": row["created_at"],
    }


def save_setup(setup: dict) -> str:
    sid = new_id("SET")
    with connect() as conn:
        conn.execute(
            """INSERT INTO setups (id, name, nominal_diameter_mm, length_mm, sections,
               points_per_section, margin_mm, start_angle_deg, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
            (sid, setup["name"], setup["nominal_diameter_mm"], setup["length_mm"],
             setup["sections"], setup["points_per_section"], setup.get("margin_mm", 5.0),
             setup.get("start_angle_deg", 0.0), now_iso()),
        )
    return sid


def save_inspection(setup_id: str, raw_file_id: str, settings: dict, tolerance: dict, result: dict) -> tuple[str, str]:
    iid = new_id("INS")
    eid = new_id("EVL")
    ts = now_iso()
    verdict = result["verdict"]["status"]
    provisional = 1 if result["provisional"] else 0
    with connect() as conn:
        conn.execute(
            """INSERT INTO inspections (id, setup_id, raw_file_id, settings_json, tolerance_json,
               result_json, verdict, provisional, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (iid, setup_id, raw_file_id, json.dumps(settings), json.dumps(tolerance),
             json.dumps(result), verdict, provisional, ts, ts),
        )
        conn.execute(
            """INSERT INTO evaluations (id, inspection_id, sequence, tolerance_json, settings_json,
               result_json, verdict, verdict_reason, provisional, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (eid, iid, 1, json.dumps(tolerance), json.dumps(settings), json.dumps(result),
             verdict, result["verdict"]["reason"], provisional, ts),
        )
    return iid, eid


def add_evaluation(inspection_id: str, sequence: int, settings: dict, tolerance: dict, result: dict) -> str:
    eid = new_id("EVL")
    ts = now_iso()
    verdict = result["verdict"]["status"]
    provisional = 1 if result["provisional"] else 0
    with connect() as conn:
        conn.execute(
            """INSERT INTO evaluations (id, inspection_id, sequence, tolerance_json, settings_json,
               result_json, verdict, verdict_reason, provisional, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (eid, inspection_id, sequence, json.dumps(tolerance), json.dumps(settings), json.dumps(result),
             verdict, result["verdict"]["reason"], provisional, ts),
        )
        conn.execute(
            "UPDATE inspections SET settings_json=?, tolerance_json=?, result_json=?, verdict=?, provisional=?, updated_at=? WHERE id=?",
            (json.dumps(settings), json.dumps(tolerance), json.dumps(result), verdict, provisional, ts, inspection_id),
        )
    return eid


def list_inspections() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT i.id, i.verdict, i.provisional, i.created_at, i.updated_at,
                      s.name, s.nominal_diameter_mm, s.length_mm, s.sections, s.points_per_section,
                      r.filename, r.sha256, r.id AS raw_file_id,
                      (SELECT COUNT(*) FROM evaluations e WHERE e.inspection_id = i.id) AS evaluation_count
               FROM inspections i
               JOIN setups s ON s.id = i.setup_id
               JOIN raw_files r ON r.id = i.raw_file_id
               ORDER BY i.created_at DESC, i.rowid DESC"""
        ).fetchall()
    return [dict(r) for r in rows]


def get_inspection(iid: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            """SELECT i.*, s.name AS part_name, s.nominal_diameter_mm, s.length_mm,
                      s.sections, s.points_per_section, s.margin_mm, s.start_angle_deg,
                      r.filename, r.sha256, r.size_bytes, r.content AS raw_content, r.id AS raw_file_id
               FROM inspections i
               JOIN setups s ON s.id = i.setup_id
               JOIN raw_files r ON r.id = i.raw_file_id
               WHERE i.id=?""",
            (iid,),
        ).fetchone()
        if row is None:
            return None
        evals = conn.execute(
            "SELECT * FROM evaluations WHERE inspection_id=? ORDER BY sequence", (iid,)
        ).fetchall()
    d = dict(row)
    d["raw_content"] = bytes(d["raw_content"])
    d["settings"] = json.loads(d.pop("settings_json"))
    d["tolerance"] = json.loads(d.pop("tolerance_json"))
    d["result"] = json.loads(d.pop("result_json"))
    d["provisional"] = bool(d["provisional"])
    d["evaluations"] = [
        {
            "id": e["id"], "sequence": e["sequence"],
            "tolerance": json.loads(e["tolerance_json"]),
            "settings": json.loads(e["settings_json"]),
            "result": json.loads(e["result_json"]),
            "verdict": e["verdict"], "verdict_reason": e["verdict_reason"],
            "provisional": bool(e["provisional"]), "created_at": e["created_at"],
        }
        for e in evals
    ]
    return d
