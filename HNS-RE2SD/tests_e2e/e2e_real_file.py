"""Real-browser end-to-end verification of HNS-RE2SD against the supplied CMM file.

Uses Playwright (Chromium, headless) against the production build served by
FastAPI (default http://127.0.0.1:8000). Saves real screenshots to
docs/screenshots and real PDFs (downloaded through the browser) to docs/reports.

Prerequisites:
  * backend running (serves frontend/dist at /)
  * pip install playwright==1.65.3 && playwright install chromium

Environment overrides:
  HNS_E2E_BASE_URL   default http://127.0.0.1:8000
  HNS_E2E_REAL_FILE  default ../points_bruts_cylindricite_100pts.txt (workspace root)

Note: the uploaded coordinates are never modified. The script only reads the file
and verifies the downloaded original is byte-identical (same SHA-256).
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

try:  # Windows console may default to cp1252; keep output lossless for symbols like µm/θ.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[1]
REAL_FILE = Path(os.environ.get("HNS_E2E_REAL_FILE", str(ROOT.parent / "points_bruts_cylindricite_100pts.txt")))
SHOTS = ROOT / "docs" / "screenshots"
REPORTS = ROOT / "docs" / "reports"
TMP = Path(tempfile.gettempdir()) / "hns_re2sd_e2e"
SHOTS.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)
TMP.mkdir(parents=True, exist_ok=True)
BASE = os.environ.get("HNS_E2E_BASE_URL", "http://127.0.0.1:8000").rstrip("/")

SUMMARY: dict = {"steps": [], "screenshots": [], "downloads": [], "console": []}


def log(step: str, ok: bool = True, detail: str = "") -> None:
    print(("OK  " if ok else "FAIL") + f" | {step}" + (f" | {detail}" if detail else ""), flush=True)
    SUMMARY["steps"].append({"step": step, "ok": ok, "detail": detail})
    if not ok:
        raise AssertionError(f"{step} :: {detail}")


def shot(page, name: str, full_page: bool = True) -> None:
    path = SHOTS / name
    page.screenshot(path=str(path), full_page=full_page)
    SUMMARY["screenshots"].append(name)
    print(f"     screenshot -> {path.name}", flush=True)


def pdf_text(path: Path) -> str:
    import warnings
    warnings.filterwarnings("ignore")
    import fitz
    doc = fitz.open(str(path))
    try:
        return "\n".join(p.get_text() for p in doc)
    finally:
        doc.close()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    real_sha = sha256(REAL_FILE)
    real_bytes = REAL_FILE.read_bytes()
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
        )
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        page = context.new_page()
        console: list[str] = []
        page.on("console", lambda m: console.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: console.append(f"pageerror: {e}"))

        # ------------------------------------------------------------------
        # 1. Inspections list
        # ------------------------------------------------------------------
        page.goto(BASE, wait_until="networkidle")
        expect(page.locator("h2").first).to_have_text("Inspections")
        log("Inspections list loads", True, "h2 = Inspections")
        shot(page, "01_inspections_list_start.png")

        # ------------------------------------------------------------------
        # 2. Part setup & nominal points
        # ------------------------------------------------------------------
        page.get_by_role("button", name="New inspection").click()
        expect(page.locator("h2").first).to_contain_text("Part Setup")
        page.wait_for_selector("table tbody tr")
        rows = page.locator(".card").nth(1).locator("tbody tr").count()
        log("Setup screen shows nominal preview", rows > 0, f"{rows} preview rows")
        kv = page.locator(".kv").inner_text()
        log("Nominal preview values", "100" in kv and "5.0, 15.0, 25.0, 35.0, 45.0, 55.0, 65.0, 75.0, 85.0, 95.0" in kv, kv.replace("\n", " | ")[:160])

        # Export nominal CSV (real download)
        with page.expect_download() as dl:
            page.get_by_role("button", name="Export nominal CSV").click()
        d = dl.value
        csv_path = TMP / d.suggested_filename
        d.save_as(str(csv_path))
        csv_lines = csv_path.read_text(encoding="utf-8").splitlines()
        data_rows = [l for l in csv_lines if l and not l.startswith("#") and not l.startswith("ID;")]
        log("Export nominal CSV", len(data_rows) == 100 and "ID;SECTION;X;Y;Z;I;J;K" in csv_lines,
            f"{d.suggested_filename}: {len(data_rows)} data rows")
        SUMMARY["downloads"].append({"name": d.suggested_filename, "rows": len(data_rows)})

        # Export nominal TXT (real download)
        with page.expect_download() as dl:
            page.get_by_role("button", name="Export nominal TXT").click()
        d = dl.value
        txt_path = TMP / d.suggested_filename
        d.save_as(str(txt_path))
        txt_lines = txt_path.read_text(encoding="utf-8").splitlines()
        txt_data = [l for l in txt_lines if l and not l.startswith("#") and not l.startswith("ID,")]
        log("Export nominal TXT", len(txt_data) == 100 and "ID,SECTION,X,Y,Z,I,J,K" in txt_lines,
            f"{d.suggested_filename}: {len(txt_data)} data rows")
        SUMMARY["downloads"].append({"name": d.suggested_filename, "rows": len(txt_data)})

        # Rename the part for traceability (all other setup values stay default D50 x L100, 10x10).
        name_input = page.locator("label", has_text="Part name").locator("input")
        name_input.fill("Real CMM shaft D50x100 - points_bruts")
        shot(page, "02_setup_nominal.png")
        page.get_by_role("button", name="Continue to Import").click()
        expect(page.locator("h2").first).to_contain_text("Import & Validation")

        # ------------------------------------------------------------------
        # 3. Import: Fix 1 - no default point mode / probe radius
        # ------------------------------------------------------------------
        radios = page.locator('input[name="point_mode"]')
        checked = [radios.nth(i).is_checked() for i in range(radios.count())]
        log("Import screen: no point mode preselected", radios.count() == 3 and not any(checked), f"radio checked = {checked}")
        log("Import screen: no probe radius input shown before selection",
            page.locator("label", has_text="Probe radius r (mm)").count() == 0)
        warn_text = page.locator(".warn-box").first.inner_text()
        log("Import screen: warns NOT_EVALUATED until point mode selected", "NOT_EVALUATED" in warn_text, warn_text)
        shot(page, "03_import_no_point_mode.png")

        # Upload the real CMM file (never modified).
        page.set_input_files('input[type="file"]', str(REAL_FILE))
        page.wait_for_selector("text=Accepted points")
        page.wait_for_function("() => document.body.innerText.includes('100 (expected 100)')")
        kv_import = page.locator(".kv").first.inner_text()
        log("Real file preview: 100 accepted / 100 expected", "100 (expected 100)" in kv_import,
            page.locator(".small.mono").first.inner_text())
        log("Real file preview: SHA-256 matches file", real_sha in page.locator(".card").nth(1).inner_text(), real_sha)
        log("Real file preview: no rejected rows block", page.locator("h4", has_text="Rejected rows").count() == 0)
        hdr_text = page.locator(".card").nth(1).inner_text()
        log("Real file header metadata parsed", "50" in hdr_text and "100" in hdr_text and "10 SECTIONS x 10 POINTS" in hdr_text)
        shot(page, "04_import_real_file_preview.png")

        # Header confirmation
        page.locator("label.check-line", has_text="I confirm the header diameter").locator("input").check()

        # Probe-centre branch: radius field appears EMPTY (no default 2.0), warning shown.
        page.locator("label.radio-line", has_text="probe_centre").locator("input").check()
        r_input = page.locator("label", has_text="Probe radius r (mm)").locator("input")
        log("Probe-centre: radius input appears empty (no default)", r_input.count() == 1 and r_input.input_value() == "",
            f"value='{r_input.input_value() if r_input.count() else 'n/a'}'")
        confirm_cb = page.locator("label.check-line", has_text="I confirm the point mode").locator("input")
        log("Probe-centre: confirm checkbox enabled, unchecked", confirm_cb.is_enabled() and not confirm_cb.is_checked())
        log("Probe-centre: warning that radius must be entered",
            page.locator(".warn-box", has_text="Probe radius must be entered").count() == 1)
        shot(page, "05_import_probe_centre_empty_radius.png")

        # Back to surface mode: confirmation must have been reset.
        page.locator("label.radio-line", has_text="surface").locator("input").check()
        log("Switching mode resets confirmation", not confirm_cb.is_checked())
        log("Surface mode hides probe radius input",
            page.locator("label", has_text="Probe radius r (mm)").count() == 0)
        log("Unconfirmed mode warning shown",
            page.locator(".warn-box", has_text="Point mode not confirmed yet").count() == 1)
        confirm_cb.check()
        log("Confirm checkbox checked", confirm_cb.is_checked())
        log("No unconfirmed warning after check",
            page.locator(".warn-box", has_text="Point mode not confirmed yet").count() == 0)

        # Roll datum: the first-point declaration appears only when a known start angle is entered.
        roll_input = page.locator("label", has_text="Known start angle for roll").locator("input")
        roll_cb = page.locator("label.check-line", has_text="First accepted measured point")
        log("Roll: first-point declaration hidden while start angle is blank", roll_cb.count() == 0)
        roll_input.fill("0")
        page.wait_for_timeout(120)
        log("Roll: declaration appears unchecked after entering a known start angle",
            roll_cb.count() == 1 and not roll_cb.locator("input").is_checked())
        roll_cb.locator("input").check()
        page.wait_for_timeout(80)
        log("Roll: first-point declaration can be checked", roll_cb.locator("input").is_checked())
        roll_input.fill("")
        page.wait_for_timeout(120)
        log("Roll: clearing the start angle hides the declaration again", roll_cb.count() == 0)

        # Tolerance: ISO 286 h7, user verifies the table values.
        iso_select = page.locator("label", has_text="Class").locator("select")
        log("ISO class defaults to h7", iso_select.input_value() == "h7", iso_select.input_value())
        iso_box = page.locator(".iso-table-box").inner_text()
        log("ISO table box shows supplied range + IT values + honest source statement",
            "30" in iso_box and "50" in iso_box and "25" in iso_box
            and "No ISO 286 standard document was opened" in iso_box,
            iso_box.replace("\n", " | ")[:240])
        page.locator("label.check-line", has_text="I have verified the ISO 286 IT values shown above").locator("input").check()
        shot(page, "06_import_ready_to_run.png")

        # ------------------------------------------------------------------
        # 4. Run the real inspection -> Results (FAIL h7)
        # ------------------------------------------------------------------
        page.get_by_role("button", name="Run Inspection").click()
        page.wait_for_selector(".verdict-banner", timeout=60000)
        status = page.locator(".verdict-status").inner_text().strip()
        reason = page.locator(".verdict-banner").inner_text()
        log("Real file h7 verdict = FAIL", status == "FAIL", status)
        log("Verdict reason: 29 outside [49.975000, 50.000000], first cause SEC 06 = 50.001493",
            "29 checked diameter(s) outside [49.975000, 50.000000]" in reason and "first cause: SEC 06 = 50.001493" in reason,
            reason.replace("\n", " | ")[:260])
        log("PROVISIONAL badge shown (axial/roll conventions)", page.locator(".badge-provisional").count() >= 1)
        banner_text = page.locator(".verdict-banner").inner_text()
        log("Verdict banner states the 1e-6 mm comparison rule", "rounded to 1e-6 mm" in banner_text)
        flat_banner = " ".join(banner_text.split())
        log("Verdict banner shows the full size criterion (not 'None')",
            "PASS only if every per-section diameter and every available two-point diameter is within the specified limits" in flat_banner
            and "Size criterion: None" not in flat_banner and "None |" not in flat_banner,
            flat_banner[:300])
        prov = page.locator(".warn-box", has_text="Provisional conditions").inner_text()
        log("Provisional reasons list axial and roll conventions",
            "Axial translation is a convention" in prov and "Roll about Z is fixed by convention" in prov,
            prov.replace("\n", " | ")[:220])
        log("No import warnings for real file",
            page.locator(".warn-box", has_text="Import warnings").count() == 0)

        metrics = page.locator(".metric-row").inner_text().replace("\n", " | ")
        log("Metrics: fitted D 49.99969, range 49.9750-50.0000, matched 100/100",
            "49.99969" in metrics and "49.9750" in metrics and "50.0000" in metrics and "100 / 100" in metrics, metrics)
        log("Tolerance band chart rendered",
            page.locator('svg[aria-label="Tolerance band chart"]').count() == 1)

        # Extract inspection id from the header
        header_text = page.locator("h2").first.inner_text()
        inspection_id = header_text.split()[-1].strip()
        log("Inspection created and opened", inspection_id.startswith("INS_"), inspection_id)
        SUMMARY["inspection_id"] = inspection_id

        # 3D canvas present?
        page.wait_for_selector(".viewer-canvas canvas", timeout=20000)
        canvas = page.locator(".viewer-canvas canvas")
        canvas.scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        box = canvas.bounding_box()
        log("3D WebGL canvas rendered", box is not None and box["width"] > 300 and box["height"] > 200,
            f"{box['width']:.0f}x{box['height']:.0f}" if box else "no box")
        shot(page, "07_results_h7_fail.png")

        # Orbit drag + zoom + reset + magnification + toggles
        cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(cx, cy)
        page.mouse.down()
        page.mouse.move(cx + 140, cy + 60, steps=8)
        page.mouse.up()
        page.mouse.wheel(0, -400)
        page.wait_for_timeout(400)
        page.get_by_role("button", name="Reset view").click()
        sl = page.locator(".slider-label input[type=range]")
        sl.evaluate("(el) => { const set = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set; set.call(el, '120'); el.dispatchEvent(new Event('input', {bubbles:true})); el.dispatchEvent(new Event('change', {bubbles:true})); }")
        log("Magnification slider updates (display only)", "×120" in page.locator(".slider-label").inner_text(),
            page.locator(".slider-label").inner_text().replace("\n", " "))
        toggles = page.locator('.viewer-toggles input[type="checkbox"]')
        for i in range(toggles.count()):
            toggles.nth(i).uncheck()
            toggles.nth(i).check()
        log("3D visibility toggles operable", True, f"{toggles.count()} toggles")

        # Click on canvas until a measured point is hit
        selected_text = ""
        hit_at = None
        for fx in (0.5, 0.42, 0.58, 0.35, 0.65, 0.47, 0.53, 0.3, 0.7):
            for fy in (0.5, 0.35, 0.65, 0.25, 0.75, 0.42, 0.58):
                page.mouse.click(box["x"] + box["width"] * fx, box["y"] + box["height"] * fy)
                page.wait_for_timeout(60)
                txt = page.locator(".selected-detail").inner_text()
                if "Selected point:" in txt:
                    selected_text = txt.replace("\n", " | ")
                    hit_at = (fx, fy)
                    break
            if selected_text:
                break
        log("Clicking a measured point in the 3D view selects it", bool(selected_text), f"at {hit_at}: {selected_text[:230]}")
        log("Selected point shows theoretical, corrected XYZ, dX/dY/dZ and radial deviation",
            all(k in selected_text for k in ("Theoretical XYZ", "Corrected theoretical XYZ",
                                             "dX / dY / dZ", "Radial deviation from theoretical surface")),
            selected_text[:330])
        SUMMARY["selected_point_3d"] = selected_text
        # Bring 3D view into viewport for the screenshot
        page.locator(".viewer-card").scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        shot(page, "08_results_3d_selected_point.png", full_page=False)

        # ------------------------------------------------------------------
        # 5. Tabs / tables
        # ------------------------------------------------------------------
        tabs_card = page.locator(".card", has=page.locator(".tab-bar"))
        page.get_by_role("button", name="Diameters & residuals").click()
        page.wait_for_selector("h4:has-text('Per-section diameters')")
        sec_table = tabs_card.locator("table").nth(0)
        sec_rows = [[c.inner_text() for c in r.locator("td").all()] for r in sec_table.locator("tbody tr").all()]
        log("Per-section diameters table has 10 sections", len(sec_rows) == 10, str(len(sec_rows)))
        log("Section diameters match expected values (SEC_01 49.99336 ... SEC_10 50.00754)",
            sec_rows[0][3] == "49.99336" and sec_rows[5][3] == "50.00149" and sec_rows[9][3] == "50.00754",
            f"SEC_01={sec_rows[0][3]}, SEC_06={sec_rows[5][3]}, SEC_10={sec_rows[9][3]}")
        sec_status = [r[4] for r in sec_rows]
        log("Every section diameter shows PASS/FAIL badge", all(s in ("PASS", "FAIL", "INCONCLUSIVE") for s in sec_status)
            and sec_status[:5] == ["PASS"] * 5 and sec_status[5:] == ["FAIL"] * 5, " | ".join(sec_status))
        SUMMARY["section_diameters_ui"] = [(r[0], r[3], r[4]) for r in sec_rows]
        tp_table = tabs_card.locator("table").nth(2)
        tp_rows = [[c.inner_text() for c in r.locator("td").all()] for r in tp_table.locator("tbody tr").all()]
        log("Two-point diameters table has 50 pairs", len(tp_rows) == 50, str(len(tp_rows)))
        tp_status = [r[4] for r in tp_rows]
        log("Every two-point diameter shows PASS/FAIL badge",
            all(s in ("PASS", "FAIL", "INCONCLUSIVE") for s in tp_status)
            and tp_status.count("FAIL") == 24 and tp_status.count("PASS") == 26,
            f"PASS={tp_status.count('PASS')}, FAIL={tp_status.count('FAIL')}")
        diam_kv = tabs_card.locator(".kv").inner_text()
        log("Diameters tab shows overall result and PASS/FAIL totals",
            "Overall result" in diam_kv and "FAIL" in diam_kv, diam_kv.replace("\n", " | ")[:200])
        tp_map = {(r[1]): r[3] for r in tp_rows}
        log("Two-point diameters match expected values (PT_001/PT_006 50.00230, PT_004/PT_009 49.98544, PT_011/PT_016 50.00220)",
            tp_map.get("PT_001 / PT_006") == "50.00230" and tp_map.get("PT_004 / PT_009") == "49.98544"
            and tp_map.get("PT_011 / PT_016") == "50.00220",
            f"PT_001/PT_006={tp_map.get('PT_001 / PT_006')}, PT_004/PT_009={tp_map.get('PT_004 / PT_009')}, PT_011/PT_016={tp_map.get('PT_011 / PT_016')}")
        tp_vals = [float(r[3]) for r in tp_rows]
        log("Two-point diameter range 49.981460 .. 50.016300", min(tp_vals) == 49.98146 and max(tp_vals) == 50.0163,
            f"{min(tp_vals):.6f} .. {max(tp_vals):.6f}")
        SUMMARY["two_point_extremes_ui"] = [min(tp_vals), max(tp_vals)]
        shot(page, "09_results_diameters_tab.png")

        page.get_by_role("button", name="Alignment, probe & assumptions").click()
        page.wait_for_timeout(200)
        align_flat = " ".join(tabs_card.inner_text().split())
        log("Alignment tab: selected point mode surface / confirmed yes",
            "Selected point mode / confirmed surface / yes" in align_flat,
            align_flat[align_flat.find("Probe & matching"):align_flat.find("Probe & matching") + 170])
        log("Alignment tab: no probe compensation (surface basis / 0 mm)",
            "surface / none (surface coordinates)" in align_flat and "Probe r applied 0 mm" in align_flat)
        log("Alignment tab: IJK vs fitted-normal comparison fields shown",
            "IJK vs fitted-normal diameter" in align_flat and "Method difference / mean, max offset" in align_flat)
        log("Alignment tab: ID cross-check 100 / 100", "ID cross-check 100 / 100" in align_flat)
        log("Alignment tab: assumptions include 1e-6 mm rounding and completeness rule",
            "after rounding diameters and limits to 1e-6 mm" in align_flat
            and "missing, unmatched, ambiguous or rejected points force INCONCLUSIVE" in align_flat)
        eq_text = page.locator(".card", has=page.locator("h3", has_text="Equations Really Used")).inner_text()
        flow_text = page.locator(".card", has=page.locator("h3", has_text="Executed Process Flowchart")).inner_text()
        log("Equations really used and executed flowchart rendered on screen",
            "p_corrected_k" in eq_text and "Geometric least-squares cylinder fit" in eq_text
            and "Parse CMM text" in flow_text and "VERDICT: FAIL" in flow_text,
            f"{len(eq_text)} chars equations, {len(flow_text)} chars flowchart")
        shot(page, "10_results_alignment_tab.png")

        page.get_by_role("button", name="Point table").click()
        page.wait_for_timeout(250)
        pt_rows = page.locator(".tall-table").nth(0).locator("tbody tr").count()
        dev_rows = page.locator(".tall-table").nth(1).locator("tbody tr").count()
        log("Point table and deviation table both have 100 rows", pt_rows == 100 and dev_rows == 100,
            f"{pt_rows} + {dev_rows}")
        dev_header = page.locator(".tall-table").nth(1).locator("thead").inner_text()
        log("Deviation table shows theoretical, corrected, measured XYZ, matched ID, dX/dY/dZ, radial deviation",
            all(k in dev_header for k in ("Th X", "Corr X", "Meas X", "Matched nominal ID", "dX", "dY", "dZ", "Radial dev.")),
            dev_header.replace("\n", " | "))
        search = page.locator(".filter-row input").first
        search.fill("PT_051")
        page.wait_for_timeout(150)
        log("Point search filters (PT_051 -> 1 of 100)", "1 of 100 points" in page.locator(".filter-row").inner_text(),
            page.locator(".filter-row").inner_text().replace("\n", " | "))
        first_row = [c.inner_text() for c in page.locator(".tall-table").nth(0).locator("tbody tr").first.locator("td").all()]
        dev_first = [c.inner_text() for c in page.locator(".tall-table").nth(1).locator("tbody tr").first.locator("td").all()]
        log("Point row keeps raw values and matched theoretical/corrected XYZ + deviations (PT_051, SEC_06)",
            first_row[1] == "PT_051" and first_row[2] == "SEC_06" and dev_first[2] == "PT_051"
            and "-" not in dev_first[4:10], " | ".join(dev_first[:16]))
        search.fill("")
        sec_select = page.locator(".filter-row select")
        sec_select.select_option("SEC_06")
        page.wait_for_timeout(150)
        log("Section filter (SEC_06 -> 10 points)", "10 of 100 points" in page.locator(".filter-row").inner_text())
        shot(page, "11_results_point_table.png")
        sec_select.select_option("ALL")

        # Download theoretical/corrected/measured point tables (CSV + TXT)
        with page.expect_download() as dl:
            page.get_by_role("link", name="Points CSV").click()
        d = dl.value
        pts_csv = TMP / d.suggested_filename
        d.save_as(str(pts_csv))
        csv_pt_lines = pts_csv.read_text(encoding="utf-8").splitlines()
        log("Points CSV export has 100 rows and all required columns",
            len(csv_pt_lines) == 103 and all(k in csv_pt_lines[2] for k in
                ("assigned_nominal_id", "theoretical_x_mm", "corrected_x_mm", "raw_x_mm",
                 "dx_mm", "dy_mm", "dz_mm", "radial_deviation_mm")),
            f"{d.suggested_filename}: {len(csv_pt_lines) - 3} data rows")
        SUMMARY["downloads"].append({"name": d.suggested_filename, "bytes": pts_csv.stat().st_size})
        with page.expect_download() as dl:
            page.get_by_role("link", name="Points TXT").click()
        d = dl.value
        pts_txt = TMP / d.suggested_filename
        d.save_as(str(pts_txt))
        log("Points TXT export has 100 rows", len(pts_txt.read_text(encoding="utf-8").splitlines()) == 103,
            f"{d.suggested_filename}: {pts_txt.stat().st_size} bytes")
        SUMMARY["downloads"].append({"name": d.suggested_filename, "bytes": pts_txt.stat().st_size})

        # Scroll back to top for a "selected point" banner check
        page.evaluate("window.scrollTo(0, 0)")

        # ------------------------------------------------------------------
        # 6. Download the FAIL PDF (evaluation #1)
        # ------------------------------------------------------------------
        with page.expect_download() as dl:
            page.get_by_role("link", name="Download PDF report").click()
        d = dl.value
        fail_pdf = REPORTS / "real_file_h7_FAIL_eval1.pdf"
        d.save_as(str(fail_pdf))
        log("PDF #1 (h7 FAIL) downloaded through browser", fail_pdf.exists() and fail_pdf.read_bytes()[:5] == b"%PDF-" and fail_pdf.stat().st_size > 15000,
            f"{fail_pdf.name}: {fail_pdf.stat().st_size} bytes, suggested={d.suggested_filename}")
        SUMMARY["downloads"].append({"name": fail_pdf.name, "bytes": fail_pdf.stat().st_size, "suggested": d.suggested_filename})
        flat1 = " ".join(pdf_text(fail_pdf).split())
        log("PDF #1 text: FAIL (PROVISIONAL), h7 range 49.9750..50.0000, 29 values outside, first cause SEC 06, rounding rule, full criterion",
            "VERDICT: FAIL (PROVISIONAL)" in flat1
            and "29 checked diameter(s) outside [49.975000, 50.000000]" in flat1
            and "first cause: SEC 06 = 50.001493 mm" in flat1
            and "49.9750 to 50.0000 mm" in flat1
            and "Size criterion: PASS only if every per-section diameter and every available two-point diameter is within the specified limits" in flat1
            and "Size criterion: None" not in flat1
            and "Comparison / rounding rule: Diameter values and limits are rounded to 1e-6 mm" in flat1
            and "Accepted / rejected rows 100 / 0" in flat1
            and "Raw columns are the exact imported values (never modified)" in flat1
            and "Axial translation is a convention ('first_section_convention')" in flat1
            and "Roll about Z is fixed by convention (0 deg), not measured." in flat1
            and "Evaluation History (All Evaluations Retained)" in flat1
            and "to be included" not in flat1.lower()
            and "Process Flowchart (Executed Steps)" in flat1
            and "Theoretical Geometry and All Generated Points" in flat1
            and "Equations Really Used (Code Traceability)" in flat1
            and "p_corrected_k" in flat1
            and "Inverse alignment" in flat1
            and "Calculation time" in flat1
            and "Theoretical, corrected and measured XYZ" in flat1
            and "Matched IDs and point deviations dX, dY, dZ" in flat1
            and "Per-section diameters (each checked against the limits)" in flat1
            and "Two-point diameters (50 opposite pairs, each checked against the limits)" in flat1
            and all(f"PT_{k:03d}" in flat1 for k in range(1, 101)),
            f"{len(flat1)} chars of PDF text checked")

        # Verify original file download from Results is byte-identical
        with page.expect_download() as dl:
            page.get_by_role("link", name="Download original file").click()
        d = dl.value
        orig_copy = TMP / "downloaded_original.txt"
        d.save_as(str(orig_copy))
        log("Download original file is byte-identical to source", orig_copy.read_bytes() == real_bytes, d.suggested_filename)

        # ------------------------------------------------------------------
        # 7. History & re-evaluation (explicit user action)
        # ------------------------------------------------------------------
        page.get_by_role("button", name="Re-evaluation history").click()
        page.wait_for_selector("h2:has-text('Re-evaluation History')")
        history_card = page.locator(".card", has=page.locator("h3", has_text="Evaluation history"))
        hist1 = history_card.inner_text()
        log("History shows evaluation #1 h7 FAIL", "ISO h7" in hist1 and "FAIL" in hist1 and "(U=0 µm)" in hist1)
        shot(page, "12_history_after_eval1.png")

        page.locator("label.radio-line", has_text="Custom deviations").locator("input").check()
        page.locator("label", has_text="Upper deviation (µm)").locator("input").fill("20")
        page.locator("label", has_text="Lower deviation (µm)").locator("input").fill("-25")
        page.get_by_role("button", name="Create New Evaluation").click()
        page.wait_for_selector(".ok-box", timeout=30000)
        ok_text = page.locator(".ok-box").inner_text()
        log("Re-evaluation #2 created with explicit custom +20/-25 um limits -> PASS",
            "New evaluation #2 created: PASS" in ok_text and "unchanged" in ok_text, ok_text)
        page.wait_for_timeout(500)
        hist_rows = [[c.inner_text() for c in r.locator("td").all()] for r in history_card.locator("tbody tr").all()]
        log("History table retains both evaluations (#1 FAIL h7, #2 PASS custom)",
            len(hist_rows) == 2 and hist_rows[0][2] == "FAIL" and hist_rows[1][2] == "PASS"
            and "ISO h7" in hist_rows[0][1] and "Custom -25/20" in hist_rows[1][1],
            f"#1 {hist_rows[0][1]} -> {hist_rows[0][2]}; #2 {hist_rows[1][1]} -> {hist_rows[1][2]}")
        reasons = history_card.inner_text()
        log("Verdict reasons retained for both evaluations",
            "#1 (FAIL):" in reasons and "#2 (PASS):" in reasons and "first cause: SEC 06 = 50.001493" in reasons)
        side = page.locator(".card", has=page.locator("h3", has_text="Original and alternative evaluations")).inner_text()
        log("Original and alternative evaluations shown side by side",
            "Evaluation #1" in side and "Evaluation #2" in side and "FAIL" in side and "PASS" in side
            and "Overall verdict" in side and "PASS / FAIL / INCONCLUSIVE diameters" in side,
            side.replace("\n", " | ")[:240])
        shot(page, "13_history_reevaluation_pass.png")

        # Download PDF #2 (PASS) and PDF #1 again from history
        with page.expect_download() as dl:
            page.get_by_role("link", name="PDF #2").click()
        d = dl.value
        pass_pdf = REPORTS / "real_file_custom_plus20_minus25_PASS_eval2.pdf"
        d.save_as(str(pass_pdf))
        log("PDF #2 (custom PASS) downloaded through browser", pass_pdf.exists() and pass_pdf.read_bytes()[:5] == b"%PDF-" and pass_pdf.stat().st_size > 15000,
            f"{pass_pdf.name}: {pass_pdf.stat().st_size} bytes, suggested={d.suggested_filename}")
        SUMMARY["downloads"].append({"name": pass_pdf.name, "bytes": pass_pdf.stat().st_size, "suggested": d.suggested_filename})
        flat2 = " ".join(pdf_text(pass_pdf).split())
        log("PDF #2 text: PASS (PROVISIONAL), custom -25/+20 um limits, 60 values within [49.975000, 50.020000], original FAIL evaluation retained",
            "VERDICT: PASS (PROVISIONAL)" in flat2
            and "All 60 checked diameters lie within [49.975000, 50.020000]" in flat2
            and "Custom (-25 / 20 um)" in flat2
            and "49.9750 to 50.0200 mm" in flat2
            and "Size criterion: None" not in flat2
            and "EVL_" in flat2 and "ISO h7 FAIL YES" in flat2
            and "Original and alternative evaluations side by side" in flat2
            and "Evaluation #1" in flat2 and "Evaluation #2" in flat2
            and "Process Flowchart (Executed Steps)" in flat2
            and "Equations Really Used (Code Traceability)" in flat2,
            f"{len(flat2)} chars of PDF text checked")

        with page.expect_download() as dl:
            page.get_by_role("link", name="PDF #1").click()
        d = dl.value
        fail_pdf2 = TMP / "real_file_h7_FAIL_eval1_from_history.pdf"
        d.save_as(str(fail_pdf2))
        # PDFs are regenerated per request, so the generation timestamp (and the
        # side-by-side evaluation table once eval #2 exists) differs; content checked below.
        flat_regen = " ".join(pdf_text(fail_pdf2).split())
        log("PDF #1 re-download from history is a valid regenerated PDF (now with side-by-side comparison)",
            fail_pdf2.read_bytes()[:5] == b"%PDF-"
            and abs(fail_pdf2.stat().st_size - fail_pdf.stat().st_size) < 2000
            and "VERDICT: FAIL (PROVISIONAL)" in flat_regen
            and "Original and alternative evaluations side by side" in flat_regen,
            f"{fail_pdf.stat().st_size} vs {fail_pdf2.stat().st_size} bytes")

        page.get_by_role("button", name="Back to Results").click()
        page.wait_for_selector(".verdict-banner")
        status2 = page.locator(".verdict-status").inner_text().strip()
        banner2 = page.locator(".verdict-banner").inner_text()
        metrics2 = page.locator(".metric-row").inner_text().replace("\n", " | ")
        log("Results screen after re-evaluation shows PASS (PROVISIONAL) with custom limits",
            status2 == "PASS" and "49.9750" in metrics2 and "50.0200" in metrics2, f"{status2} | {metrics2}")
        log("PASS reason references rounded limits [49.975000, 50.020000] and 60 checked diameters",
            "All 60 checked diameters lie within [49.975000, 50.020000]" in banner2,
            banner2.replace("\n", " | ")[:200])
        shot(page, "14_results_after_reeval_pass.png")

        # Selected point marker still OK after switching record
        page.get_by_role("button", name="Re-evaluation history").click()
        page.wait_for_selector("h2:has-text('Re-evaluation History')")
        page.locator("nav .nav-item", has_text="Inspections").click()
        page.wait_for_selector("h2:has-text('Inspections')")
        page.get_by_role("button", name="Refresh").click()
        page.wait_for_timeout(600)
        list_text = page.locator("table").inner_text()
        log("Inspections list shows the real inspection (2 evaluations, latest PASS)",
            inspection_id in list_text and "points_bruts_cylindricite_100pts.txt" in list_text
            and "Real CMM shaft D50x100" in list_text, f"id present={inspection_id in list_text}")
        row = page.locator("tbody tr", has_text=inspection_id)
        cells = [c.inner_text() for c in row.locator("td").all()]
        log("Inspections list row: latest verdict PASS, evaluations 2",
            cells[2].startswith("PASS") and cells[5] == "2", " | ".join(cells[:7]))
        shot(page, "15_inspections_list_after.png")
        row.get_by_role("button", name="Open").click()
        page.wait_for_selector(".verdict-banner")
        log("Open from list restores results", page.locator(".verdict-status").inner_text().strip() == "PASS")

        # ------------------------------------------------------------------
        # 8. Demo file: no auto-selected point mode -> NOT_EVALUATED (no PASS/FAIL)
        # ------------------------------------------------------------------
        page.locator("nav .nav-item", has_text="Import & Validation").click()
        page.wait_for_selector("h2:has-text('Import & Validation')")
        page.get_by_role("button", name="Load synthetic demo (surface)").click()
        page.wait_for_function("() => document.body.innerText.includes('100 (expected 100)')")
        radios = page.locator('input[name="point_mode"]')
        checked = [radios.nth(i).is_checked() for i in range(radios.count())]
        log("Demo load does NOT auto-select point mode or probe radius", not any(checked),
            f"radio checked = {checked}, probe radius input count = {page.locator('label', has_text='Probe radius r (mm)').count()}")
        page.locator("label.check-line", has_text="I confirm the header diameter").locator("input").check()
        page.locator("label.check-line", has_text="I have verified the ISO 286 IT values shown above").locator("input").check()
        shot(page, "16_import_demo_no_autoselect.png")
        page.get_by_role("button", name="Run Inspection").click()
        page.wait_for_selector(".verdict-banner", timeout=60000)
        st = page.locator(".verdict-status").inner_text().strip()
        reason_demo = page.locator(".verdict-banner").inner_text()
        log("Demo run without point mode -> NOT_EVALUATED (no PASS/FAIL issued)",
            st == "NOT_EVALUATED" and "not selected" in reason_demo.lower(), f"{st}: {reason_demo.splitlines()[1][:140]}")
        log("No tolerance band chart for NOT_EVALUATED",
            page.locator('svg[aria-label="Tolerance band chart"]').count() == 0
            and page.locator("text=No tolerance band chart").count() == 1)
        log("Metric 'Accepted range' shows 'not issued'", "not issued" in page.locator(".metric-row").inner_text())
        demo_id = page.locator("h2").first.inner_text().split()[-1].strip()
        SUMMARY["demo_not_evaluated_id"] = demo_id
        shot(page, "17_results_demo_not_evaluated.png")

        # ------------------------------------------------------------------
        # 9. Final console error check
        # ------------------------------------------------------------------
        log("No browser console errors or uncaught page errors", len(console) == 0, "; ".join(console[:5]))
        SUMMARY["console"] = console
        browser.close()

    # API cross-check of the stored real inspection
    import urllib.request
    with urllib.request.urlopen(f"{BASE}/api/inspections/{SUMMARY['inspection_id']}") as r:
        rec = json.loads(r.read().decode("utf-8"))
    SUMMARY["api_record"] = {
        "id": rec["id"],
        "filename": rec["filename"],
        "sha256": rec["sha256"],
        "verdict": rec["verdict"],
        "evaluations": [
            {"sequence": e["sequence"], "verdict": e["verdict"], "tolerance": e["tolerance"],
             "input_sha256": e["result"]["input"]["sha256"],
             "records_fingerprint": e["result"]["input"]["records_fingerprint"],
             "records_fingerprint_unchanged": e["result"]["input"]["records_fingerprint_unchanged"],
             "provisional": e["result"]["provisional"],
             "completeness_issues": e["result"]["verdict"].get("completeness_issues", []),
             "reason": e["result"]["verdict"]["reason"],
             "n_checked": len(e["result"]["verdict"]["checked_values"]),
            }
            for e in rec["evaluations"]
        ],
    }
    log("Stored record: original SHA-256 unchanged across evaluations",
        rec["sha256"] == real_sha and all(e["result"]["input"]["sha256"] == real_sha for e in rec["evaluations"]),
        real_sha)
    log("Stored evaluations: #1 NOT_PASS (FAIL), #2 PASS; fingerprints identical across evaluations",
        len(rec["evaluations"]) == 2 and rec["evaluations"][0]["verdict"] == "FAIL"
        and rec["evaluations"][1]["verdict"] == "PASS"
        and rec["evaluations"][0]["result"]["input"]["records_fingerprint"] == rec["evaluations"][1]["result"]["input"]["records_fingerprint"])
    log("Stored evaluations carry no completeness defects (100 accepted, 0 rejected, 0 unmatched)",
        all(e["result"]["verdict"].get("completeness_issues", []) == [] for e in rec["evaluations"]))

    out = REPORTS / "e2e_summary.json"
    out.write_text(json.dumps(SUMMARY, indent=1), encoding="utf-8")
    print(f"\nE2E PASSED: {len(SUMMARY['steps'])} checks, {len(SUMMARY['screenshots'])} screenshots, summary -> {out}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        print("\nE2E FAILED:", type(exc).__name__, exc, flush=True)
        try:
            (TMP / "e2e_summary_failed.json").write_text(
                json.dumps(SUMMARY, indent=1), encoding="utf-8")
        except Exception:
            pass
        raise
