# HNS-RE2SD — Cylindrical Shaft Inspection

Local web application that inspects a cylindrical shaft from raw CMM point coordinates against explicit diameter limits. It reports per-section diameters, opposite-point two-point diameters, a geometric cylinder fit, residuals, an interactive 3D view, an immutable re-evaluation history and an engineering PDF report.

The design rule throughout is: **never issue a wrong PASS**. Imported coordinates are never modified, missing or ambiguous data cannot produce a PASS, and every convention that is not measured from the data is labelled `PROVISIONAL`.

- Backend: Python 3.12, FastAPI, NumPy, SciPy, Pydantic, SQLite, ReportLab
- Frontend: React 18, TypeScript, Vite, Three.js (production build served by FastAPI)
- Verified on Windows with Python 3.12.10 and Node 22.14.0

---

## 1. SRS status and requirements source

**SRS v1.1 is available and authoritative** (§1, §2.1–2.8, §3, §4, §6–7 supplied inline by the supervisor on 2026-12-25). No SRS file exists in the workspace; none is needed. The existing app was audited clause by clause against SRS v1.1 by reading the code and running the app (STEP 1), then improved — not rewritten — to close the gaps listed in §2. The final requirement table is in §9.

- The supplied CMM file **is present** and was used unchanged for the end-to-end run: `..\points_bruts_cylindricite_100pts.txt` (6,854 bytes, 100 points, SHA-256 `f927b747a782ed4566e01ff654804b90504376d264f4463eed5e45b1510442a3`). A browser download of the original from the app was verified byte-identical.
- Quantities that cannot be established from the supplied inputs (required tolerance class, CMM point mode/probe radius, end-face datum, coaxiality/runout inclusion) are reported as `NOT VERIFIED` / `PROVISIONAL` and put to the supervisor rather than invented.
- ISO 286 shaft `h` values: **only `30 < D ≤ 50 mm` (h5 = 11, h6 = 16, h7 = 25, h8 = 39, h11 = 160 µm; `es = 0`, `ei = −IT`) is stored**, taken from the reference values supplied with the requirements and cross-checked with the ISO 286-1 standard tolerance unit formula `i = 0.45·D^(1/3) + 0.001·D` µm. **No ISO 286 publication was opened**; the previously added 12 size ranges were removed because no source document was read for them. The stored step remains blocked until the user explicitly verifies the displayed IT values (`iso_table_verified = true`); all other diameter ranges are blocked until a verified source and values are supplied.

---

## 2. Fixes delivered (prior correction round + SRS v1.1 gap closure)

| # | Problem before | Implemented behaviour | Evidence |
|---|---|---|---|
| 1 | UI silently preselected point mode "surface" and probe radius 2.0 mm | `point_mode` and `probe_radius_mm` default to `null` in schema and UI. The user must select `surface`, `probe_centre` or `unknown`, then explicitly confirm. Probe radius only appears for `probe_centre` and is empty (no default). Changing mode resets confirmation. Synthetic demo load does not preselect anything. Missing/unconfirmed mode, `unknown`, or probe-centre with radius ≤ 0 yields `NOT_EVALUATED` (no limits, no checked values, no tolerance chart, `PROVISIONAL`). | `backend/app/schemas.py`, `backend/hns_re2sd/pipeline.py`, `frontend/src/screens/ImportScreen.tsx`; tests `test_no_point_mode_selected_gives_not_evaluated`, `test_unconfirmed_point_mode_gives_not_evaluated`, `test_probe_centre_without_valid_radius_gives_not_evaluated`, `test_unknown_point_mode_gives_no_verdict`, `test_api_no_point_mode_default_gives_not_evaluated`; screenshots 03, 05, 16, 17 |
| 2 | Missing, unmatched or rejected data could still leave a PASS | Blocking completeness defects (point count mismatch, section count mismatch, no explicit confirmation for rejected rows, unmatched measured/nominal points, ambiguous assignments, rejected rows) are collected. Any candidate `PASS` is overridden to `INCONCLUSIVE` with `overridden_from: "PASS"`, the defects listed and the result marked `PROVISIONAL`. A size `FAIL` stays `FAIL`; `NOT_EVALUATED` stays `NOT_EVALUATED`. | `backend/hns_re2sd/pipeline.py`; tests `test_missing_point_cannot_yield_pass`, `test_missing_point_with_oversize_stays_fail`, `test_extra_unmatched_point_cannot_yield_pass`, `test_ambiguous_assignment_cannot_yield_pass`, `test_rejected_rows_cannot_yield_pass` |
| 3 | PDF report described confirmed rejected rows as "included" | Report, UI and provisional text now say rejected rows are **excluded from evaluation**, explicitly confirmed by the user and listed for traceability. When rejected rows exist, the PDF section heading is "Rejected rows (explicitly confirmed to be excluded, listed for traceability)". | `backend/app/reports.py`, `frontend/src/screens/ImportScreen.tsx`; test `test_pdf_rejected_rows_are_excluded_not_included` (the real file has 0 rejected rows, so this section does not appear in its PDFs) |
| 4 | Noise-free nominal 50.000 mm synthetic part failed h7 because of 50.0000009 mm, and tests had been weakened | Values and limits are now compared after decimal rounding to **1e-6 mm** (half away from zero) via `round_to_comparison_grid`. The h7 tests were restored and strengthened using precise 9-decimal synthetic text. The 6-decimal text-resolution nuance is documented in `ASSUMPTIONS.md` §7.3. | `backend/hns_re2sd/tolerances.py`; tests `test_comparison_grid_is_1e_6_mm_half_away_from_zero`, `test_verdict_compares_on_rounded_grid`, `test_end_to_end_noise_free_recovery_passes_h7` |
| Extra A | API sends `criterion: null`, producing the literal text "Size criterion: None" in verdict, UI and PDF | Missing/blank criterion falls back to the full default size-criterion sentence. | `backend/hns_re2sd/pipeline.py`; test `test_api_shaped_payload_with_null_criterion_uses_default_text`; screenshots 07 and 17 and both PDFs |
| Extra B | Known start angle could be typed, but there was no UI control to declare the first accepted point as the start point, so roll stayed a convention | When a known start angle is entered, a checkbox appears (unchecked by default): "First accepted measured point (in file order) lies at this known start angle — measure roll from it". Clearing the angle hides and clears it. With the declaration, roll is measured (`roll_is_convention=false`); otherwise roll 0 remains an explicit convention and `PROVISIONAL`. | `frontend/src/screens/ImportScreen.tsx`; tests `test_known_start_angle_recovers_roll_and_is_not_convention`, `test_known_start_angle_measures_roll_instead_of_roll_convention`; end-to-end checks for show/hide/check/clear |
| SRS §2.2/2.3 | TXT export/import only; headerless files limited to 8/9 columns; files with no ID or SECTION had no way to declare section geometry | CSV **and** TXT nominal export (`/api/nominal/export?format=csv\|txt`) and point-table export (`/api/inspections/{iid}/export/points?format=csv\|txt`); headerless 3/5/6/7/8/9-column layouts; when SECTION is missing, each row's section is derived from its Z against nominal section z (`derived_section`, tagged `PROVISIONAL`); preview shows `section_z` hints | `cmm_io.py`, `app/main.py`, `app/schemas.py`, `ImportScreen.tsx`, `ResultsScreen.tsx`; `test_srs_v11.py`: `test_nominal_csv_txt_roundtrip`, `test_headerless_no_id_no_section_derives_section_from_z`, `test_points_export_csv_txt` |
| SRS §2.4 | Probe-centre compensation used only the fitted-normal radial direction; IJK direction check was not tied to compensation | Direction-verified **IJK method** (`surface = centre − r·n_IJK`, accepted only when every accepted point passes the IJK vs outward-radial direction check); otherwise fitted-normal method is used and flagged `PROVISIONAL`; both methods **always** compared and the difference reported (mean/max diameter offset). Surface points get no compensation in either method. | `probe.py`, `pipeline.py`, `ResultsScreen.tsx`, `reports.py`; `test_srs_v11.py`: `test_ijk_probe_compensation_matches_fitted_normal_and_reports_comparison`, `test_ijk_wrong_direction_falls_back_to_fitted_normal` |
| SRS §2.5 | Corrected theoretical points (nominal moved into the measured CMM frame by the estimated alignment) were not computed, used or displayed | `p_corrected = R^T (p_nominal − t)` (inverse alignment only; measured data never modified); used for displayed/stored deviations `dX/dY/dZ = p_measured − p_corrected` and radial deviation from the theoretical surface; matched nominal IDs carried alongside; full table on screen, in CSV/TXT export and in the PDF | `pipeline.py`, `deviations.py`, `ResultsScreen.tsx`, `reports.py`; `test_srs_v11.py`: `test_corrected_theoretical_points_and_deviations`, `test_pdf_contains_complete_srs_content` |
| SRS §2.6 | ISO 286 table based on unopened source for 12 extra size steps | Removed all 12 unverified steps; only the supplied reference range `30 < D ≤ 50 mm` (h5/h6/h7/h8/h11) remains, with `range_source` shown in the UI and PDF, user-verification gate before any ISO verdict, and all other sizes blocked | `iso286_shaft_h.json`, `tolerances.py`, `ImportScreen.tsx`; `test_srs_v11.py`: `test_iso_286_only_supplied_range_stored_other_ranges_blocked`, `test_assil_fixes.py`: `test_only_supplied_iso_286_range_is_stored_no_unopened_sources` |
| SRS §3 | No per-diameter PASS/FAIL badges or overall result | Every one of the 10 section diameters and 50 two-point diameters now carries its own PASS/FAIL/INCONCLUSIVE status on the 1e-6 mm grid with U guard band; overall result and PASS/FAIL totals displayed; PDF lists per-diameter statuses | `tolerances.py`, `deviations.py`, `ResultsScreen.tsx`, `reports.py`; `test_srs_v11.py`: `test_per_diameter_pass_fail_and_overall_result` |
| SRS §2.7 | Original and alternative (re-)evaluations were shown only as separate history rows | Side-by-side comparison of original vs alternative evaluations (tolerance, status, counts, reasons, provisional reasons, U, timestamps) on the History screen and in the PDF | `HistoryScreen.tsx`, `reports.py`; E2E checks `Original and alternative evaluations shown side by side` and PDF text check |
| SRS §2.8 / §6 | PDF lacked a flowchart, theoretical geometry and all generated points, the equations actually used, alignment results and calculation time | Rewritten ReportLab PDF (17 pages for the real file): vector two-column executed-process flowchart, theoretical geometry + all 100 generated points (theoretical + corrected XYZ), `EQUATIONS_USED` with code traceability, forward and inverse alignment matrices, probe comparison, calculation time, per-diameter statuses, corrected/measured point table and side-by-side evaluations | `app/reports.py`, `pipeline.py` (`EQUATIONS_USED`, `_flowchart_steps`); `test_srs_v11.py`: `test_pdf_contains_complete_srs_content`, E2E PyMuPDF checks |
| Extra C | Raw double precision of imported coordinates could be lost in exports | Point-table CSV/TXT exports preserve `repr()` full double precision in `raw_*_mm` columns, alongside rounded display values | `cmm_io.py`; `test_srs_v11.py`: `test_raw_precision_preserved_in_points_export` |

### 2.1 Supervisor correction round (2026-12-25)

A failing test was added first for each of the four corrections in `backend/tests/test_assil_fixes.py` (all four failed before the fixes, all four pass after):

| # | Correction | Fix | Test |
|---|---|---|---|
| 1 | Oval `r = 25 − 0.005 + 0.03·cos(2t)` with 9 points/section must not PASS −25/+20 µm; if opposite diameters cannot be checked, return INCONCLUSIVE | When zero opposite two-point diameters exist, a completeness blocker is appended; candidate PASS is overridden to `INCONCLUSIVE` (a size FAIL stays FAIL) | `test_oval_9_points_per_section_never_passes_inconclusive_when_no_opposite_diameters` |
| 2 | Read space-separated TXT files | `detect_delimiter` recognises whitespace-separated rows (with `.` or `,` decimals), `_split_cells` splits on whitespace runs; UI displays `space` | `test_space_separated_txt_header_and_headerless` |
| 3 | Good part rotated 90° about its axis must not be INCONCLUSIVE because of the angle alone | Sampling-grid roll estimated from X,Y modulo point spacing (`estimate_grid_roll_deg`), applied to alignment for matching when > 1°; flagged `roll_source = sampling_grid_estimate` / `PROVISIONAL`, not a physical datum | `test_good_part_rotated_90_degrees_is_not_inconclusive` |
| 4 | State the exact source for the 12 added ISO 286 size ranges; remove them if no source was opened | **No ISO 286 document was opened**, so all 12 ranges were removed from `iso286_shaft_h.json`; only the supplied `30 < D ≤ 50 mm` reference values remain and all other ranges are blocked | `test_only_supplied_iso_286_range_is_stored_no_unopened_sources` |

---

## 3. Features and screen workflow

1. **Inspections** — list of stored inspections with latest verdict, `PROVISIONAL` badge, file name, evaluation count and Open button. Data persists in SQLite.
2. **Part Setup & Nominal (step 1)** — part name, nominal diameter D, length L, sections, points per section, end margin, start angle. Live nominal preview (100 points for D 50 / L 100 / 10 sections / 10 points / margin 5 / start 0, at z = 5, 15, …, 95 mm, outward normals `(cos θ, sin θ, 0)`, showing `section_z` hints). Export nominal **CSV or TXT** (French-header sample format).
3. **Import & Validation (step 2)** — file upload, paste area or two explicitly labelled synthetic demo files. Validation preview shows SHA-256, delimiter (semicolon / comma / tab / space) and decimal comma, parsed header metadata, column mapping, accepted point count and per-section counts (including Z-derived sections), warnings, rejected rows with line numbers/reasons/raw text, and first accepted rows. Explicit settings: measurement point mode and confirmation, probe radius (probe-centre only), IJK interpretation, axial datum mode (with end-face datum inputs), optional roll start angle / first-point declaration, ISO 286 shaft class with citable source, displayed IT values and verification checkbox or custom deviations, measurement uncertainty U and optional fitted-diameter inclusion.
4. **Results & 3D View (step 3)** — verdict banner (status, provisional badge, reason, full criterion; rounding rule when an evaluation is issued), provisional/import warnings, metric row, tolerance band chart, interactive Three.js 3D view showing nominal, measured and fitted geometry with display-only error magnification, visibility toggles, orbit/zoom/reset and clickable point selection linked to the residual chart. Tabs:
   - **Point table**: search, section filter, outlier filter, raw and part coordinates; plus the SRS §2.5 deviation table with matched nominal IDs, theoretical XYZ, corrected theoretical XYZ (inverse alignment into CMM frame), measured XYZ, dX/dY/dZ and radial deviation; CSV/TXT export of all point rows at full raw double precision.
   - **Diameters & residuals**: every section diameter and two-point diameter with its own PASS/FAIL/INCONCLUSIVE badge, overall result and PASS/FAIL totals, residual statistics.
   - **Alignment / probe / assumptions**: 4×4 forward and inverse alignment matrices, fit diagnostics, IJK vs fitted-normal probe compensation comparison (mean/max offset and diameter difference, method used), input SHA-256, executed process flowchart, equations really used with code traceability, assumptions.
   - Actions: Download original file (byte-identical stored bytes), Download PDF report, Re-evaluation history.
5. **History & PDF (step 4)** — table of all retained evaluations for the inspection with tolerance, verdict, provisional flag, UTC timestamp and per-evaluation PDF link; all verdict reasons retained; side-by-side comparison of original and alternative evaluations (tolerance, status, PASS/FAIL/INCONCLUSIVE counts, reasons, provisional reasons, U, timestamps); form to create a new evaluation with a different tolerance or uncertainty. Re-evaluation always creates a new immutable evaluation and updates the "current" pointer; raw file and previous evaluations are untouched. **The app never changes tolerance automatically after a FAIL.**

The supplied real file header contains no tolerance class. In the verified run, ISO 286 h7 was explicitly chosen and its table verified by the user (FAIL), then a separate evaluation with explicit custom limits +20 / −25 µm was created by the user (PASS). Neither was automatic. See §7 and the caveat there.

---

## 4. Architecture and repository layout

```text
HNS-RE2SD/
  backend/
    app/
      main.py            FastAPI routes, static frontend mount
      schemas.py         Pydantic request models (no default point mode/probe radius)
      db.py              SQLite persistence: raw_files, setups, inspections, evaluations
      reports.py         ReportLab PDF report (archived per evaluation)
    hns_re2sd/           Pure calculation package (no web/DB dependencies)
      cmm_io.py          CMM parsing/validation/export
      geometry.py        Nominal cylinder, Rodrigues alignment, transforms
      fitting.py         Geometric LS cylinder fit, degeneracy checks, alignment
      probe.py           Probe compensation and IJK sign verification
      matching.py        Hungarian one-to-one assignment and ambiguity check
      deviations.py      Section and two-point diameters, residuals, point rows
      tolerances.py      ISO 286 lookup, custom limits, 1e-6 mm comparison, verdict
      pipeline.py        End-to-end orchestration and completeness blocking
      synthetic.py       Known-answer synthetic CMM generator (tests/demos)
      data/iso286_shaft_h.json   only the supplied 30 < D <= 50 mm shaft h values
    tests/               74 pytest tests across 9 files (incl. test_srs_v11.py, test_assil_fixes.py)
    requirements.txt / requirements-dev.txt
  frontend/
    src/
      App.tsx, api.ts, types.ts, styles.css, main.tsx
      screens/           InspectionsList, SetupScreen, ImportScreen, ResultsScreen, HistoryScreen
      components/        CylinderView (Three.js), ResidualChart, ToleranceChart
    dist/                Production build served by FastAPI (index-DyWdPw6U.js)
  samples/               nominal_points.csv and two synthetic demo files
  data/
    hns_re2sd.db         SQLite database (current verification records)
    reports/             Server PDF archive for the current database
  docs/
    screenshots/         17 real browser screenshots from the final E2E run
    reports/             Browser-downloaded PDFs + e2e_summary.json
  tests_e2e/
    e2e_real_file.py     Playwright script (86 checks, 17 screenshots, PDF text checks)
```

### API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Status, version, DB path, ISO table |
| GET | `/api/iso-table` | Stored ISO 286 table, citable source and verification status |
| GET | `/api/samples/{name}` | Download a synthetic sample/demo file |
| POST | `/api/nominal/preview` | Generate nominal points and section z hints for a setup |
| POST | `/api/nominal/export?format=csv\|txt` | Export nominal points CSV or TXT |
| POST | `/api/import/preview` | Parse a CMM file (CSV/TXT, headerless layouts), return metadata, counts, derived sections, rejected rows and first rows |
| POST | `/api/inspections` | Run and store a new inspection (first evaluation) |
| GET | `/api/inspections` | List inspections (latest verdict, evaluation count) |
| GET | `/api/inspections/{iid}` | Full inspection record and all evaluations |
| GET | `/api/inspections/{iid}/raw` | Download stored original file bytes |
| GET | `/api/inspections/{iid}/history` | Evaluations history |
| POST | `/api/inspections/{iid}/reevaluate` | Create a new evaluation (new tolerance, optionally new settings) |
| GET | `/api/inspections/{iid}/export/points?format=csv\|txt` | Export theoretical/corrected/measured point table with matched IDs and deviations |
| GET | `/api/inspections/{iid}/pdf?evaluation_id=` | Generate/download PDF for the current or specified evaluation |

`/` serves `frontend/dist` when present.

---

## 5. Setup and run

### Runtime (production build, local only)

```powershell
cd C:\Users\assil\Desktop\Ben-youcef\HNS-RE2SD\backend
python -m pip install -r requirements.txt
$env:PYTHONPATH = (Get-Location).Path
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>. The prebuilt frontend in `frontend\dist` is served by FastAPI. Bind to `127.0.0.1` only.

Environment variables:

- `HNS_DB_PATH` — SQLite file (default `HNS-RE2SD\data\hns_re2sd.db`)
- `HNS_REPORT_DIR` — PDF archive directory (default `HNS-RE2SD\data\reports`)

### Frontend development or rebuild

```powershell
cd C:\Users\assil\Desktop\Ben-youcef\HNS-RE2SD\frontend
npm install
npm run build     # tsc -b && vite build -> dist/
npm run dev       # optional dev server http://127.0.0.1:5173, proxies /api to 127.0.0.1:8000
```

### Tests

```powershell
cd C:\Users\assil\Desktop\Ben-youcef\HNS-RE2SD\backend
python -m pip install -r requirements-dev.txt
$env:PYTHONPATH = (Get-Location).Path
python -m pytest -q
# 74 passed (last verified run; one unrelated third-party anyio deprecation warning)
```

Test modules: `test_api.py`, `test_assil_fixes.py`, `test_cmm_io.py`, `test_fitting.py`, `test_geometry.py`, `test_matching_probe.py`, `test_pipeline.py`, `test_tolerances.py`, `test_srs_v11.py` (SRS v1.1 gap tests and the four supervisor-correction tests).

### Real-browser end-to-end verification

`tests_e2e/e2e_real_file.py` uses Playwright Chromium against the running app, imports the supplied real file, exercises every screen, verifies numeric expectations against the stored API record, downloads PDFs and checks their text with PyMuPDF.

```powershell
python -m pip install playwright==1.65.3 pymupdf==2.2
playwright install chromium
# with the backend running on 127.0.0.1:8000:
python tests_e2e\e2e_real_file.py
```

Optional environment overrides: `HNS_E2E_BASE_URL`, `HNS_E2E_REAL_FILE`. The script writes new inspection records to the configured database, overwrites `docs/screenshots/*.png`, writes two PDFs and `e2e_summary.json` into `docs/reports/`. It never edits the source CMM file.

**Last verified run (2026-12-25, after the 4 supervisor corrections):** `E2E PASSED: 86 checks, 17 screenshots`, 0 browser console/page errors. Artifacts: `docs/reports/e2e_summary.json`, `docs/screenshots/`, `docs/reports/real_file_h7_FAIL_eval1.pdf` (17 pages, 63,339 B), `docs/reports/real_file_custom_plus20_minus25_PASS_eval2.pdf` (17 pages, 62,934 B). The run created inspection `INS_f1cb26d929c1` (evaluations `EVL_4539e24bac45` FAIL h7, `EVL_7bece9fc050b` PASS custom) and synthetic demo inspection `INS_d45e226ff8f3` (NOT_EVALUATED because no point mode was selected; it reuses the same setup name). Earlier verification runs remain in `data/hns_re2sd.db` (`INS_04d1217a0707`, `INS_9c6d80057b47`, etc.); the two kinds of record are distinguished by their source filenames (`points_bruts_cylindricite_100pts.txt` vs `synthetic_shaft_50x100_surface.csv`).

---

## 6. Verified run on the supplied real file

File: `..\points_bruts_cylindricite_100pts.txt` — 100 accepted points, 0 rejected, import warnings none, 10 sections × 10 points (`SEC_01`…`SEC_10`, z = 5…95 mm), header nominal diameter 50.000 mm, height 100.000 mm, units mm, format `ID;SECTION;X;Y;Z;I;J;K`.

Settings used for evaluation #1 (all explicit, no silent defaults):

- Point mode `surface`, confirmed by user → no probe compensation (`probe r = 0 mm`), surface fit diameter 49.999693 mm
- IJK meaning `surface_normal`
- Axial datum `first_section_convention` (PROVISIONAL)
- Roll 0° by convention (PROVISIONAL)
- Tolerance: ISO 286 **h7** shaft, size step 30 < D ≤ 50 mm, IT7 = 25 µm, limits [49.975000, 50.000000] mm, U = 0 µm, ISO IT values verified by user; fitted diameter not included in criterion
- Criterion: PASS only if every per-section diameter and every available two-point diameter is within limits (size criterion; form/coaxiality/runout excluded)

The file header carries **no tolerance class**; h7 was selected and verified by the user for this run, not inferred from the SRS or drawing.

### 6.1 Fit and alignment summary

| Quantity | Value |
|---|---|
| Fitted diameter (LS, surface) | 49.999693 mm |
| Radial residual RMS / max abs | 0.004638 mm / 0.009832 mm |
| Axis tilt total | 0.000088° |
| Axis offset at z = 0 | 0.000220 mm |
| Angular coverage / axial span | 324.0° / 90.000 mm |
| Jacobian condition | 115.8 |
| Flagged outliers (retained in verdict) | 0 |
| Matching | 100 matched, 0 unmatched, 0 ambiguous |
| ID cross-check agreement | 100 / 100 |
| IJK mean dot(outward radial) / sign agreement | 0.99999999998 / 100% |
| Max axial / angular assignment error | 0.00004 mm / 0.001° |
| Calculation time (`calculation_time_s`) | 0.015289 s in the latest E2E run (varies per run; parse, fit, alignment, compensation, matching, verdict) |
| Corrected theoretical points | 100 (`p_corrected = R^T (p_nom − t)`; measured data untouched) |
| Probe compensation comparison | surface mode → no compensation applied; IJK vs fitted-normal offsets reported as `n/a` with comparison note (both methods are computed and compared whenever probe-centre compensation applies) |

### 6.2 Per-section diameters

| Section | Nominal z (mm) | N | Diameter (mm) | Deviation vs 50 mm (µm) | Per-diameter status vs h7 |
|---|---:|---:|---:|---:|---|
| SEC_01 | 5 | 10 | 49.993357 | −6.643 | **PASS** |
| SEC_02 | 15 | 10 | 49.991416 | −8.584 | **PASS** |
| SEC_03 | 25 | 10 | 49.994873 | −5.127 | **PASS** |
| SEC_04 | 35 | 10 | 49.996388 | −3.612 | **PASS** |
| SEC_05 | 45 | 10 | 49.998373 | −1.627 | **PASS** |
| SEC_06 | 55 | 10 | 50.001493 | +1.493 | **FAIL** (+1.493 µm above upper) |
| SEC_07 | 65 | 10 | 50.002640 | +2.640 | **FAIL** |
| SEC_08 | 75 | 10 | 50.004312 | +4.312 | **FAIL** |
| SEC_09 | 85 | 10 | 50.006542 | +6.542 | **FAIL** |
| SEC_10 | 95 | 10 | 50.007539 | +7.539 | **FAIL** |

The UI and PDF show 5 decimals for diameters (e.g. SEC_01 = 49.99336, SEC_06 = 50.00149, SEC_10 = 50.00754); the values above are the stored six-decimal values. Rounded-band diameters are below nominal in the first five sections and rise steadily above it in the last five; every section has its full 10 points. Every section diameter and every two-point diameter carries its own PASS/FAIL/INCONCLUSIVE badge; overall result for this evaluation is **FAIL** (31 PASS, 29 FAIL of the 60 checked diameters). The point table shows matched nominal IDs, theoretical XYZ, corrected theoretical XYZ, measured XYZ, dX/dY/dZ and radial deviation (example: 3D-selected PT_050 → nominal PT_050, theoretical (20.2254, −14.6946, 45.0000) mm, corrected (20.2256, −14.6946, 45.0000) mm, measured (20.2242, −14.6937, 45.0000) mm, dX/dY/dZ (−0.00143, 0.00094, 0.00002) mm, radial deviation −1.706 µm).

### 6.3 Two-point diameters

There are 50 disjoint opposite-slot pairs (5 per section); each diameter is the sum of the two radial distances from the part Z axis. Range: **49.981460 mm** (2PT 09, SEC_02, PT_014 / PT_019) to **50.016300 mm** (2PT 36, SEC_08, PT_071 / PT_076).

| Pair | Section | Nominal angle | Diameter (mm) | Note |
|---|---|---:|---:|---|
| PT_001 / PT_006 | SEC_01 | 0° | 50.002300 | outside h7 |
| PT_004 / PT_009 | SEC_01 | 108° | 49.985445 | reported example; inside h7 |
| PT_011 / PT_016 | SEC_02 | 0° | 50.002200 | outside h7 |
| PT_014 / PT_019 | SEC_02 | 108° | 49.981460 | minimum of all 50 pairs |
| PT_071 / PT_076 | SEC_08 | 0° | 50.016300 | maximum of all 50 pairs; worst h7 margin |

### 6.4 Evaluation #1 verdict — ISO 286 h7

**`FAIL (PROVISIONAL)`**

> 29 checked diameter(s) outside [49.975000, 50.000000] mm by more than U = 0 um (worst margin -16.300 um); first cause: SEC 06 = 50.001493 mm.

- 60 checked values = 10 section diameters + 50 two-point diameters (fitted diameter excluded by default).
- 29 are outside: 5 section diameters (`SEC_06`…`SEC_10`) and 24 two-point diameters, all **above** 50.000000 mm; none are below 49.975000 mm.
- Worst margin: −16.300 µm at 2PT 36 (PT_071 / PT_076 = 50.016300 mm).
- First cause in criterion order: `SEC 06 = 50.001493 mm` (sections are checked before two-point pairs).
- `PROVISIONAL` because: (1) axial translation follows the `first_section_convention`, not a measured end-face datum; (2) roll about Z is fixed at 0° by convention, not measured.
- Verdict banner, stored record and PDF all show the full size-criterion sentence (no literal "None") and the 1e-6 mm comparison/rounding rule.
- Import warnings: none (header confirmed by user in the workflow).

### 6.5 Evaluation #2 — explicit re-evaluation with custom limits

Created from the History screen by the user with **custom deviations upper +20 µm / lower −25 µm**, U = 0, fitted diameter excluded, identical raw file and settings.

**`PASS (PROVISIONAL)`**

> All 60 checked diameters lie within [49.975000, 50.020000] mm with margin > U = 0 um.

- Observed range 49.981460 … 50.016300 mm fits inside [49.975, 50.020].
- Evaluation #1 (ISO h7 FAIL) is retained unchanged; History shows #1 ISO h7 FAIL and #2 Custom −25/20 µm PASS with both reasons.
- Original file SHA-256 is unchanged across evaluations; accepted-record fingerprints are identical.
- **Caveat:** the custom +20 / −25 µm limits were entered explicitly to demonstrate re-evaluation and history immutability. They are not a drawing tolerance, not from the SRS, and not auto-applied after the FAIL. The part's actual required tolerance is unknown because the file header states none. This PASS shows only that the measured diameters lie inside those user-entered limits.

### 6.6 Synthetic demo without point mode

Loading `synthetic_shaft_50x100_surface.csv` does **not** select a point mode or probe radius. Running it without confirmation yields `NOT_EVALUATED (PROVISIONAL)` — "Point mode not selected: no PASS/FAIL issued…" — no tolerance band chart, no limits, no checked values.

---

## 7. Real screenshots (Playwright Chromium, final run)

All 17 files are in `docs/screenshots/`; they are real browser captures from the final end-to-end run against the production build.

| File | What it shows |
|---|---|
| `01_inspections_list_start.png` | Inspections list at start of run |
| `02_setup_nominal.png` | Part Setup with 100-point nominal preview, `section_z` hints, CSV and TXT nominal export |
| `03_import_no_point_mode.png` | Import screen with no point mode selected and NOT_EVALUATED warning |
| `04_import_real_file_preview.png` | Real file validated: 100 accepted / 100 expected, SHA-256, header metadata, no rejected rows |
| `05_import_probe_centre_empty_radius.png` | Probe-centre selected: empty radius input, no default, warning |
| `06_import_ready_to_run.png` | Surface confirmed, roll option hidden while start angle blank, ISO table shown, ready to run |
| `07_results_h7_fail.png` | Results: FAIL (PROVISIONAL), full criterion, reason, metrics, tolerance chart, 3D view |
| `08_results_3d_selected_point.png` | 3D view after orbit/zoom/magnification ×120 and selecting a measured point (theoretical/corrected XYZ, dX/dY/dZ, radial deviation) |
| `09_results_diameters_tab.png` | Diameters tab: per-diameter PASS/FAIL badges for 10 sections and 50 two-point pairs, overall result, residuals |
| `10_results_alignment_tab.png` | Alignment/probe/assumptions tab: flow chart, equations really used, surface mode 0 mm, probe comparison, ID cross-check 100/100 |
| `11_results_point_table.png` | Point table and theoretical/corrected/measured deviation table filtered to PT_051 / SEC_06 |
| `12_history_after_eval1.png` | History after evaluation #1 (ISO h7 FAIL) |
| `13_history_reevaluation_pass.png` | History after explicit custom re-evaluation #2 (PASS); #1 retained, original and alternative evaluations side by side |
| `14_results_after_reeval_pass.png` | Results back on latest evaluation: PASS (PROVISIONAL) inside [49.9750, 50.0200] mm |
| `15_inspections_list_after.png` | Inspections list: real inspection with 2 evaluations, latest PASS |
| `16_import_demo_no_autoselect.png` | Synthetic demo loaded: no point mode or probe radius preselected |
| `17_results_demo_not_evaluated.png` | Synthetic demo run without point mode: NOT_EVALUATED, range "not issued", no tolerance chart |

Key captures:

![Real file h7 FAIL results](docs/screenshots/07_results_h7_fail.png)

![Real file two-point diameters tab](docs/screenshots/09_results_diameters_tab.png)

![History after explicit re-evaluation](docs/screenshots/13_history_reevaluation_pass.png)

![Synthetic demo without point mode yields NOT_EVALUATED](docs/screenshots/17_results_demo_not_evaluated.png)

---

## 8. Real PDF reports

Both PDFs were downloaded through the browser during the E2E run and verified with PyMuPDF text extraction (17 pages each).

| File | Size | Content summary |
|---|---:|---|
| `docs/reports/real_file_h7_FAIL_eval1.pdf` | 63,339 B | Evaluation #1, `VERDICT: FAIL (PROVISIONAL)`, h7 limits [49.9750, 50.0000] mm, 29 values outside, worst −16.300 µm, first cause SEC 06 = 50.001493 mm, calculation time, vector flowchart, all equations really used, theoretical geometry and all 100 generated points, forward/inverse alignment, per-diameter statuses, 100/0 accepted/rejected, raw columns "never modified", provisional reasons, all evaluations retained |
| `docs/reports/real_file_custom_plus20_minus25_PASS_eval2.pdf` | 62,934 B | Evaluation #2, `VERDICT: PASS (PROVISIONAL)`, custom −25 / +20 µm limits, 60 values within [49.975000, 50.020000] mm, original ISO h7 FAIL retained and shown side by side |

Server archive copies in `data/reports/` for the last run: `report_INS_f1cb26d929c1_eval1.pdf` (63,577 B) and `report_INS_f1cb26d929c1_eval2.pdf` (62,934 B); earlier run archives are also retained. PDFs are regenerated on each request (generation timestamp/doc identity can differ; a history re-download of evaluation #1 additionally includes the side-by-side table once evaluation #2 exists); a re-download was verified as a valid regenerated PDF, and the browser-downloaded copies were verified by full text extraction. Do not treat PDFs as digitally signed.

PDF structure: title/verdict/reason/criterion/rounding rule/calculation time; 1. part, input file, SHA-256, tolerance; 2. executed process flowchart (vector two-column grid); 3. assumptions, provisional statements and SRS §2.5 corrected-theoretical-point statement; 4. equations really used with code/result-field traceability; 5. fitting, alignment (forward and inverse matrices), probe IJK vs fitted-normal comparison, matching and residual stats; 6. theoretical geometry and all 100 generated points (theoretical + corrected XYZ); 7. diameters, limits and verdict details (section diameters, 50 two-point diameters, all 60 checked values with per-value PASS/FAIL status, raw double and rounded comparison value, causing values); 8. point table (theoretical, corrected and measured XYZ, matched IDs, dX/dY/dZ, radial deviation, raw columns "never modified"; rejected rows if any with "explicitly confirmed to be excluded, listed for traceability"); 9. evaluation history and side-by-side original/alternative evaluations (all evaluations retained); scope footer (excludes coaxiality, runout, certified cylindricity, internal holes, direct CMM control).

---

## 9. Final SRS v1.1 requirement table

Clause titles below are paraphrases of the SRS v1.1 text supplied inline (the SRS text itself is not stored in this repository). Statuses are `MET`, `PARTIALLY MET` or `NOT VERIFIED` (blocked on information only the supervisor can supply). Code and evidence columns point to this repository.

| SRS clause | Requirement | Status | Implementation | Verification evidence |
|---|---|---|---|---|
| §1 | Local web app for cylindrical shaft inspection from CMM coordinates; never issue a wrong PASS; no invented tolerance/data/formats | **MET** | FastAPI + React/Three.js + SQLite + ReportLab; explicit user settings; completeness blocker; raw bytes immutable | 74 pytest + 86-check Playwright E2E on `127.0.0.1:8000`; SHA-256 `f927b747…` unchanged |
| §2.1 | Nominal cylinder geometry and setup (D, L, S, P, margin, start angle, outward normals, section z) with live preview | **MET** | `geometry.py`, `app/schemas.py` (`section_z`), `SetupScreen.tsx` | Preview 100 points, z = 5…95 mm; screenshots 02; `test_nominal_cylinder_and_section_positions` |
| §2.2 | Nominal points CSV **and** TXT export/import | **MET** | `cmm_io.export_nominal_csv(delimiter=...)`, `/api/nominal/export?format=csv\|txt`, CSV+TXT buttons in Setup and Import | E2E downloads `nominal_points.csv` and `nominal_points.txt` (100 rows each); `test_nominal_csv_txt_roundtrip` |
| §2.3 | Measured CMM CSV/TXT import including headerless layouts, files with no ID or SECTION (derive section from Z), raw values untouched | **MET** | `cmm_io.py` headerless 3/5/6/7/8/9-column layouts, `derived_section`, `/api/import/preview`, `/api/inspections/{iid}/export/points?format=csv\|txt` | `test_headerless_no_id_no_section_derives_section_from_z`, `test_points_export_csv_txt`, `test_raw_precision_preserved_in_points_export`; E2E 100/100 raw SHA-256 |
| §2.4 | IJK-based probe compensation `surface = centre − r·n` after direction check, compared with fitted-normal method with difference reported; no compensation for surface points | **MET** (functionality); point mode/radius for the real file **NOT VERIFIED** | `probe.py` direction-verified IJK method + fitted-normal fallback (`PROVISIONAL`), always compared and reported; surface mode applies 0 mm | `test_ijk_probe_compensation_matches_fitted_normal_and_reports_comparison`, `test_ijk_wrong_direction_falls_back_to_fitted_normal`; E2E probe comparison fields |
| §2.5 | Corrected theoretical points (nominal moved into measured CMM frame by estimated alignment) computed, used and shown; measured data never modified; theoretical/corrected/measured XYZ with matched IDs, dX/dY/dZ and radial deviation | **MET** | `p_corrected = R^T (p_nom − t)` inverse alignment only in `pipeline.py`/`deviations.py`; UI deviation table, 3D selection, CSV/TXT export, PDF tables | `test_corrected_theoretical_points_and_deviations`, E2E PT_050 deviation values, PT_051/SEC_06 table, `docs/reports/*.pdf` |
| §2.6 | ISO 286 shaft h5/h6/h7/h8/h11, only from an actually read citable source, blocked until user verifies | **PARTIALLY MET** (only the supplied 30 < D ≤ 50 mm range; no other size step was read from a standard) | Only `30 < D ≤ 50 mm` in `iso286_shaft_h.json` from the supplied reference values (cross-checked with the ISO 286-1 formula; no ISO publication was opened); `range_source` shown, `iso_table_verified` gate, other ranges blocked | `test_iso_286_only_supplied_range_stored_other_ranges_blocked`, `test_only_supplied_iso_286_range_is_stored_no_unopened_sources`; user must supply verified IT values for other size ranges |
| §2.7 | Original and alternative evaluations shown side by side | **MET** | `HistoryScreen.tsx`, `reports.py` | E2E check `Original and alternative evaluations shown side by side`; PDF text check; screenshot 13 |
| §2.8 | PDF report with flowchart, theoretical geometry and all generated points, equations really used, alignment results, calculation time | **MET** | `app/reports.py` + `pipeline.EQUATIONS_USED`, `_flowchart_steps`; 17-page vector PDF | `test_pdf_contains_complete_srs_content`; E2E PyMuPDF verification of all 100 `PT_###` IDs, flowchart, equations, inverse alignment, calculation time |
| §3 | On-screen PASS/FAIL for every inspected diameter plus overall result | **MET** | `tolerances.py` per-value `status`; badges on all 10 section + 50 two-point diameters, overall result and totals | `test_per_diameter_pass_fail_and_overall_result`; E2E 5 PASS/5 FAIL sections, 26 PASS/24 FAIL pairs; screenshot 09 |
| §4 | Size acceptance criterion, completeness blockers, uncertainty guard band, 1e-6 mm comparison grid, immutable re-evaluation | **MET** | `tolerances.py`, `pipeline.py`, `db.py` | `test_missing_point_cannot_yield_pass`, `test_uncertainty_guard_band`, `test_verdict_compares_on_rounded_grid`; E2E two retained evaluations |
| §6–7 | Real-file end-to-end proof, screenshots/PDFs, honest reporting, known limitations and traceable assumptions | **PARTIALLY MET** | `tests_e2e/e2e_real_file.py`, `docs/screenshots/`, `docs/reports/`, `ASSUMPTIONS.md` | 86 checks, 17 screenshots, 2 PDFs, 0 console errors; open items below require supervisor confirmation |
| §6–7 (open) | Required diameter tolerance class, CMM point mode and probe radius, axial/roll datum, and whether coaxiality/runout are required | **NOT VERIFIED** | No tolerance, point mode, probe radius or datum is guessed; coaxiality and runout are **not** implemented because inclusion is unconfirmed; conventions marked `PROVISIONAL` | Real file header declares no tolerance; E2E h7 FAIL and custom PASS are user-selected demonstrations only; see supervisor questions below |

---

## 10. Known limitations and out of scope

- **Size criterion only.** The verdict checks per-section diameters, opposite two-point diameters and optionally the fitted diameter. It does not certify coaxiality, runout (inclusion **not confirmed**), cylindricity/roundness/straightness/form, total profile, internal holes, material, thermal effects, calibration or CMM operation. The PDF footer states these exclusions.
- **Unverified real-file inputs.** Required tolerance class, CMM point mode/probe radius/IJK meaning, end-face axial datum and roll start angle are not observable from the supplied file; they remain `NOT VERIFIED` / `PROVISIONAL` until the supervisor answers.
- **No measurement uncertainty evaluation.** U is a user-entered guard band in µm; it is not derived from CMM specs or repeated measurements.
- **Side-surface sampling cannot determine axial translation or a physical roll datum.** These rely on explicit user conventions/datums and are marked PROVISIONAL unless a real end-face datum and declared start point are provided. In addition, when no start angle is declared, the angular phase of the regular sampling grid is estimated from X,Y (modulo point spacing) and applied for matching if it exceeds 1°; this is flagged `roll_source = sampling_grid_estimate` and `PROVISIONAL` and is **not** a physical angular datum. Wrong user-supplied datum/start-angle declarations produce correspondingly shifted/rolled results, flagged only as non-convention; they are not independently measured.
- **CMM import is text-only and auto-mapped.** Semicolon, comma, tab or space-separated CSV/TXT with `X,Y,Z` plus optional ID/SECTION/IJK (including headerless 3/5/6/7/8/9-column layouts and Z-derived sections); canonical header names/aliases only; UI has no interactive column remapper. DMIS, STEP/QIF, Excel and binary formats are unsupported. Header metadata parsing recognises French/English patterns only. Derived sections are flagged `PROVISIONAL`.
- **ISO 286 coverage:** only `30 < D ≤ 50 mm` (shaft h5/h6/h7/h8/h11) from the reference values supplied with the requirements, cross-checked with the ISO 286-1 formula; **no ISO 286 publication was opened**, so all other size ranges were removed and are blocked until a source is supplied and verified by the user. Custom limits are available.
- **Fixed geometric defaults** (minimum coverage 270°, angular matching tolerance 18°, section tolerance = spacing/2, ambiguity ratio 1.05) are documented in `ASSUMPTIONS.md`; only some are exposed in the UI.
- **3D magnification is visual only** and never affects calculations. The 3D view requires WebGL in the browser.
- **English-only UI/report.** French headers are parsed, but the interface and PDF are in English.
- **Local single-user tool.** No authentication, multi-user access control, electronic signature or tamper-evident audit trail. PDFs are regenerated on request and archived copies can be overwritten on regeneration.
- **Custom limits in §6.5 are a demonstration**, not a drawing requirement or acceptance of the part.

Detailed conventions, equations, defaults and rounding semantics are in [`ASSUMPTIONS.md`](ASSUMPTIONS.md).

---

## 11. Artifact index

- `ASSUMPTIONS.md` — all computational, datum, probe, tolerance, completeness and rounding assumptions; real-file caveats; limitations
- `docs/screenshots/` — 17 PNG screenshots from the final real-browser run
- `docs/reports/e2e_summary.json` — 86 checks, screenshot list, UI values, API record and evaluation metadata
- `docs/reports/real_file_h7_FAIL_eval1.pdf` — browser-downloaded ISO h7 FAIL report (17 pages)
- `docs/reports/real_file_custom_plus20_minus25_PASS_eval2.pdf` — browser-downloaded explicit custom re-evaluation PASS report (17 pages)
- `data/hns_re2sd.db` — SQLite database with latest real-file inspection `INS_f1cb26d929c1` (2 evaluations), demo `INS_d45e226ff8f3` (NOT_EVALUATED), and earlier verification runs
- `data/reports/` — server-side PDF archive for the current database
- `tests_e2e/e2e_real_file.py` — reproducible real-browser end-to-end script
- `backend/tests/` — 74 pytest tests (incl. `test_srs_v11.py`, `test_assil_fixes.py`)
