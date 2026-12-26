# HNS-RE2SD — Cylindrical Shaft Inspection

A local web app that checks a cylindrical part using CMM measurement points.
It generates nominal points, imports measured points, aligns the part, matches
points, calculates diameters and deviations, checks them against tolerances,
and produces a PDF inspection report.

**Main rule:** the software never changes the imported measured data and never
issues a PASS when data is missing, ambiguous or unverified.

---

## 1. Requirements

- Windows (verified on Windows with **Python 3.12.10** and **Node 22.14.0**)
- Python packages from `backend/requirements.txt`
- Node.js only if you want to rebuild the frontend (a prebuilt `frontend/dist` is included)
- Google Chrome only for the optional browser E2E test

---

## 2. Quick start

### Step 1 — Start the backend (serves both API and web UI)

```powershell
cd C:\Users\assil\Desktop\Ben-youcef\HNS-RE2SD\backend
python -m pip install -r requirements.txt
$env:PYTHONPATH = (Get-Location).Path
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** in a browser.

### Step 2 — Rebuild the frontend (only if you changed frontend code)

```powershell
cd C:\Users\assil\Desktop\Ben-youcef\HNS-RE2SD\frontend
npm install
npm run build
```

The build goes to `frontend\dist`, which FastAPI serves automatically.

### Step 3 — Run tests

```powershell
cd C:\Users\assil\Desktop\Ben-youcef\HNS-RE2SD\backend
python -m pip install -r requirements-dev.txt
$env:PYTHONPATH = (Get-Location).Path
python -m pytest -q
```

Expected latest result: **74 passed**.

---

## 3. How to use the app (inspection steps)

1. **Part Setup** — enter nominal diameter, length, number of sections,
   points per section, end margin and start angle. Check the live preview of
   generated nominal points and normals. Export the nominal file as **CSV or TXT**.
2. **Import & Validation** — upload a CMM file (or use a synthetic demo file).
   The app shows the parsed rows, accepted/rejected counts, detected delimiter,
   SHA-256 and header metadata.
3. **Choose inspection settings**
   - Select and confirm **point mode** (`surface` or `probe_centre`) and enter
     the probe radius when required.
   - Choose how I,J,K are interpreted.
   - Choose axial datum and optional start angle / roll declaration.
   - Choose tolerance: **ISO 286 shaft h5/h6/h7/h8/h11** or **custom** upper/lower
     deviations in µm, plus optional uncertainty guard band `U`.
   - Tick the box confirming you verified the displayed ISO table values.
4. **Run inspection** — the app fits a cylinder, estimates alignment, corrects
   theoretical points, matches points 1-to-1, computes diameters and deviations,
   checks each value and shows the overall verdict.
5. **Review results**
   - **3D view** — nominal, measured and fitted geometry.
   - **Point table** — theoretical, corrected and measured XYZ, matched IDs,
     dX/dY/dZ and radial deviation; export as CSV/TXT.
   - **Diameters & residuals** — PASS/FAIL/INCONCLUSIVE for every section
     diameter and every opposite two-point diameter.
   - **Alignment / probe / assumptions** — alignment matrices, probe
     compensation comparison, flowchart and equations actually used.
6. **History & PDF** — re-evaluate with another tolerance class or custom limits
   (old results stay unchanged), compare original vs alternative evaluations
   side by side, and download the PDF report.

---

## 4. Supported files and units

- **Text CSV/TXT only**, delimiter: `;`, `,`, tab or spaces.
- Fields: `ID, SECTION, X, Y, Z, I, J, K`; **ID and SECTION are optional** and
  **I,J,K are optional**. Files with only `X,Y,Z` or `X,Y,Z,I,J,K` are supported.
- Headerless files (3/5/6/7/8/9 columns) are supported. If SECTION is absent,
  the section is derived from the measured Z coordinate (flagged `PROVISIONAL`).
- Coordinates in **mm**, tolerances in **µm**.
- Synthetic demo files are in `samples/`.

---

## 5. Verification results

Latest verified run: **74 pytest tests passed**, **86/86 browser E2E checks
passed**, 17 screenshots, 0 browser console errors.

Real file: `..\points_bruts_cylindricite_100pts.txt` (100 points, 10 sections × 10).

- Imported: **100 accepted / 0 rejected**; SHA-256 unchanged.
- Fitted diameter: **49.999693 mm**, radial RMS **4.638 µm**.
- **Evaluation #1 — ISO 286 h7** (30 < D ≤ 50 mm, U = 0):
  limits `[49.9750, 50.0000] mm` → **FAIL (PROVISIONAL)**,
  29 of 60 checked diameters outside, worst margin **−16.300 µm**
  (first cause: SEC 06 = 50.001493 mm).
- **Evaluation #2 — custom −25 / +20 µm** (same raw data, demonstration only):
  limits `[49.9750, 50.0200] mm` → **PASS (PROVISIONAL)**, all 60 inside.
  The real file contains no tolerance class; this custom evaluation only
  demonstrates re-evaluation and is not a drawing requirement.

Evidence files:

- `docs/reports/e2e_summary.json` — all E2E check results
- `docs/reports/real_file_h7_FAIL_eval1.pdf` — 17-page PDF report
- `docs/reports/real_file_custom_plus20_minus25_PASS_eval2.pdf` — re-evaluation PDF
- `docs/screenshots/` — 17 screenshots of the real browser run

Optional browser E2E (requires the backend running and Chrome installed):

```powershell
python -m pip install playwright==1.65.3 pymupdf==2.2
playwright install chromium
cd C:\Users\assil\Desktop\Ben-youcef\HNS-RE2SD
python tests_e2e\e2e_real_file.py
```

---

## 6. Project files (short explanation)

### Backend — `backend/app/` (web layer)

| File | Purpose |
|---|---|
| `main.py` | FastAPI server, API routes, serves the frontend from `frontend/dist` |
| `schemas.py` | Request models and input validation |
| `db.py` | SQLite storage for raw files, setups, inspections and evaluations |
| `reports.py` | Generates the PDF report (flowchart, equations, tables, verdicts) |

### Backend — `backend/hns_re2sd/` (calculation engine)

| File | Purpose |
|---|---|
| `geometry.py` | Nominal cylinder generation, normals, rotation/transform helpers |
| `cmm_io.py` | Parses and validates CMM CSV/TXT files; exports nominal/point tables |
| `fitting.py` | Least-squares cylinder fit and misalignment estimation (tilt, offset, roll) |
| `probe.py` | Probe compensation from IJK normals with direction check; fitted-normal comparison |
| `matching.py` | One-to-one matching of measured points to nominal points |
| `deviations.py` | Section diameters, opposite two-point diameters, residuals, point deviations |
| `tolerances.py` | ISO 286 / custom limits, 1e-6 mm comparison grid, PASS/FAIL rules |
| `pipeline.py` | Runs the full inspection and applies completeness/provisional rules |
| `synthetic.py` | Generates synthetic CMM files for tests and demos |
| `data/iso286_shaft_h.json` | Only stored ISO 286 values: `30 < D ≤ 50 mm`, shaft h5/h6/h7/h8/h11 |

### Backend tests — `backend/tests/`

74 tests in 9 files: `test_api.py`, `test_assil_fixes.py`, `test_cmm_io.py`,
`test_fitting.py`, `test_geometry.py`, `test_matching_probe.py`,
`test_pipeline.py`, `test_tolerances.py`, `test_srs_v11.py`.

### Frontend — `frontend/src/`

| File | Purpose |
|---|---|
| `App.tsx` | Main app layout and step navigation |
| `api.ts` | Calls the backend API |
| `types.ts` | Shared TypeScript types |
| `main.tsx` | React entry point |
| `styles.css` | Styling |
| `screens/InspectionsList.tsx` | Saved inspections list |
| `screens/SetupScreen.tsx` | Part geometry and nominal point preview/export |
| `screens/ImportScreen.tsx` | File import, validation preview, settings, run |
| `screens/ResultsScreen.tsx` | 3D view, point table, diameters, alignment/probe info |
| `screens/HistoryScreen.tsx` | Re-evaluation and side-by-side comparison |
| `components/CylinderView.tsx` | Interactive Three.js 3D view |
| `components/ResidualChart.tsx` | Radial residual chart |
| `components/ToleranceChart.tsx` | Diameter vs tolerance band chart |
| `frontend/dist/` | Built frontend served by the backend |

### Other files

| File / folder | Purpose |
|---|---|
| `samples/` | Nominal exports and two synthetic demo files |
| `data/` | Runtime SQLite DB and server PDF archive (generated, ignored by Git) |
| `docs/screenshots/` | Real browser screenshots from the E2E run |
| `docs/reports/` | Downloaded PDFs and `e2e_summary.json` evidence |
| `tests_e2e/e2e_real_file.py` | Playwright real-browser end-to-end test |
| `backend/requirements.txt` | Runtime Python dependencies |
| `backend/requirements-dev.txt` | Test/E2E Python dependencies |
| `ASSUMPTIONS.md` | Detailed conventions, equations, rounding rules and limitations |
| `DETAILED_README.md` | Full technical report: requirement table, audit, evidence, all clauses |
| `.gitignore` | Excludes caches, build outputs, `node_modules`, runtime data |
| `../points_bruts_cylindricite_100pts.txt` | Real CMM measurement file used for verification (workspace root) |

---

## 7. Important behaviour and limits

- **Never a wrong PASS:** missing, unmatched, ambiguous, rejected or unpaired
  data blocks PASS → the result becomes **INCONCLUSIVE** (a real size FAIL stays FAIL).
- **NOT_EVALUATED:** if no point mode is selected/confirmed, or probe-centre mode
  has no valid radius, the geometry is calculated but no PASS/FAIL is issued.
- **Measured data is never modified.** Alignment correction only changes the
  theoretical points (`corrected = Rᵀ(nominal − t)`).
- **PROVISIONAL:** axial datum and roll cannot be measured from side points alone.
  They use user declarations or documented conventions and are flagged `PROVISIONAL`.
  A grid-phase roll estimate (for a rotated part) is only a matching aid, not a datum.
- **ISO 286 coverage:** only `30 < D ≤ 50 mm` is stored (from supplied reference
  values; no ISO standard document was opened). All other diameter ranges are
  blocked and never guessed.
- **Scope:** diameter size criterion only. Coaxiality and runout are **not**
  implemented because their inclusion is not confirmed. Form/cylindricity and
  other characteristics are not certified.
