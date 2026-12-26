"""ReportLab engineering PDF inspection report."""

from __future__ import annotations

import os
import textwrap
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from reportlab.graphics import renderPDF
from reportlab.graphics.shapes import Drawing, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Flowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = ROOT / "data" / "reports"


def report_dir() -> Path:
    """Directory where generated PDFs are archived (env override for tests)."""
    return Path(os.environ.get("HNS_REPORT_DIR", str(REPORT_DIR)))


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("TitleBig", parent=ss["Title"], fontSize=18, spaceAfter=8, textColor=colors.HexColor("#123047")))
    ss.add(ParagraphStyle("H2", parent=ss["Heading2"], fontSize=12, spaceBefore=10, spaceAfter=5, textColor=colors.HexColor("#123047")))
    ss.add(ParagraphStyle("BodySmall", parent=ss["BodyText"], fontSize=8.5, leading=11))
    ss.add(ParagraphStyle("Mono", parent=ss["BodyText"], fontName="Courier", fontSize=7.5, leading=9.5))
    ss.add(ParagraphStyle("MonoSmall", parent=ss["BodyText"], fontName="Courier", fontSize=6.2, leading=8))
    ss.add(ParagraphStyle("Verdict", parent=ss["Heading1"], fontSize=16, alignment=TA_CENTER, spaceBefore=6, spaceAfter=6))
    return ss


def _table(data, widths, font_size=7.5, header=True):
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    style = [
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), font_size),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#B8C4CE")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F6F9")]),
    ]
    if header:
        style += [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B3A52")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ]
    t.setStyle(TableStyle(style))
    return t


def _kv_table(rows, ss, widths=(55 * mm, 120 * mm)):
    data = [[Paragraph(f"<b>{k}</b>", ss["BodySmall"]), Paragraph(str(v), ss["BodySmall"])] for k, v in rows]
    return _table(data, widths, font_size=8, header=False)


class Flowchart(Flowable):
    """Real vector flowchart of the executed pipeline steps (two-column grid)."""

    def __init__(self, steps: list[dict[str, str]], width_mm: float = 176):
        super().__init__()
        self.steps = steps
        self.width = width_mm * mm
        self.cols = 2
        self.box_w = (self.width - 10 * mm) / 2
        self.box_h = 32 * mm
        self.row_gap = 7 * mm
        self.rows = max(1, (len(steps) + 1) // 2)
        self.height = self.rows * (self.box_h + self.row_gap) + 2 * mm

    def draw(self):
        canv = self.canv
        d = Drawing(self.width, self.height)
        for i, step in enumerate(self.steps):
            row, col = divmod(i, self.cols)
            x0 = 3 * mm + col * (self.box_w + 4 * mm)
            y = self.height - self.box_h - 2 * mm - row * (self.box_h + self.row_gap)
            decision = step.get("kind") == "decision"
            fill = colors.HexColor("#FFF4DB") if decision else colors.HexColor("#EAF2F8")
            border = colors.HexColor("#B67900") if decision else colors.HexColor("#1B3A52")
            d.add(Rect(x0, y, self.box_w, self.box_h, rx=3, ry=3, fillColor=fill,
                       strokeColor=border, strokeWidth=0.8))
            lines: list[str] = []
            for raw in str(step["text"]).split("\n"):
                lines.extend(textwrap.wrap(raw, width=54) or [""])
            line_h = 3.7 * mm
            start_y = y + self.box_h - 4 * mm - max(0, min(len(lines), 8) - 1) * line_h / 2
            for li, line in enumerate(lines[:8]):
                d.add(String(x0 + 3 * mm, start_y - li * line_h, line,
                             fontName="Helvetica-Bold" if li == 0 else "Helvetica",
                             fontSize=6.2, fillColor=colors.HexColor("#123047")))
            # Connector arrow to the next step (right within a row, down at row end).
            if i < len(self.steps) - 1:
                nrow, ncol = divmod(i + 1, self.cols)
                if nrow == row:
                    ax = x0 + self.box_w + 0.5 * mm
                    ay = y + self.box_h / 2
                    d.add(Polygon([ax, ay + 1.6 * mm, ax, ay - 1.6 * mm, ax + 2.5 * mm, ay],
                                  fillColor=border, strokeColor=border))
                else:
                    ax = x0 + self.box_w / 2
                    ay = y - self.row_gap + 2 * mm
                    d.add(Polygon([ax - 1.6 * mm, ay, ax + 1.6 * mm, ay, ax, ay - 2.5 * mm],
                                  fillColor=border, strokeColor=border))
        renderPDF.draw(d, canv, 0, 0)


def _status_of(verdict: dict, category: str, name: str, index: int) -> str:
    target = name.replace("_", " ") if category == "section_diameter" else f"2PT {index:02d}"
    for c in verdict.get("checked_values", []):
        if c["category"] == category and c["name"] == target:
            return c.get("status", "PASS")
    if verdict["status"] == "NOT_EVALUATED":
        return "NOT EVAL."
    return "N/A"


def _side_by_side(evaluations: list[dict]) -> list[list[str]]:
    """Rows = metrics, columns = evaluations (original vs alternatives)."""
    def counts(ev):
        cv = ev["result"]["verdict"].get("checked_values", [])
        return (
            sum(1 for c in cv if c.get("status") == "PASS"),
            sum(1 for c in cv if c.get("status") == "FAIL"),
            sum(1 for c in cv if c.get("status") == "INCONCLUSIVE"),
        )

    rows = [["Comparison item"] + [f"Evaluation #{e['sequence']}" for e in evaluations]]
    metrics = [
        ("Evaluation ID", lambda e: e["id"]),
        ("Tolerance", lambda e: (e["result"]["verdict"].get("limits") or {}).get("label", "none")),
        ("Limits (mm)", lambda e: (f"{e['result']['verdict']['limits']['lower_mm']:.4f} .. "
                                   f"{e['result']['verdict']['limits']['upper_mm']:.4f}")
                          if e["result"]["verdict"].get("limits") else "not issued"),
        ("Uncertainty U (um)", lambda e: f"{e['result']['verdict']['uncertainty_um']:g}"),
        ("Overall verdict", lambda e: e["result"]["verdict"]["status"]
                             + (" (PROVISIONAL)" if e["result"]["provisional"] else "")),
        ("Checked diameters", lambda e: str(len(e["result"]["verdict"].get("checked_values", [])))),
        ("PASS / FAIL / INCONCLUSIVE", lambda e: " / ".join(str(x) for x in counts(e))),
        ("Worst margin (um)", lambda e: (f"{min(c['margin_to_nearest_limit_mm'] for c in e['result']['verdict']['checked_values']) * 1000:+.3f}"
                                          if e["result"]["verdict"].get("checked_values") else "n/a")),
        ("First causing value", lambda e: (e["result"]["verdict"]["causing_values"][0]["name"]
                                           if e["result"]["verdict"].get("causing_values") else "none")),
        ("Verdict reason", lambda e: e["result"]["verdict"]["reason"]),
        ("Created (UTC)", lambda e: e["created_at"]),
    ]
    for label, fn in metrics:
        rows.append([label] + [fn(e) for e in evaluations])
    return rows


def build_pdf_report(inspection: dict, evaluation: dict | None = None) -> bytes:
    """Generate a real engineering PDF for a stored inspection/evaluation."""
    ev = evaluation or inspection["evaluations"][-1]
    result = ev["result"]
    verdict = result["verdict"]
    inp = result["input"]
    fit = result["fit"]
    al = result["alignment"]
    pr = result["probe"]
    mt = result["matching"]
    dev = result["deviations"]
    ss = _styles()
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
        topMargin=16 * mm, bottomMargin=15 * mm,
        title=f"HNS-RE2SD Inspection Report {inspection['id']}",
        author="HNS-RE2SD Metrology Engine",
    )
    story = []
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    status_color = {"PASS": colors.HexColor("#16794B"), "FAIL": colors.HexColor("#B3261E"),
                    "INCONCLUSIVE": colors.HexColor("#B67900"), "NOT_EVALUATED": colors.HexColor("#555555")}.get(
        verdict["status"], colors.black)

    story.append(Paragraph("HNS-RE2SD &mdash; Cylindrical Shaft Inspection Report", ss["TitleBig"]))
    story.append(Paragraph(
        f"<b>Part:</b> {result['part']['name']} &nbsp;|&nbsp; <b>Inspection ID:</b> {inspection['id']} "
        f"&nbsp;|&nbsp; <b>Evaluation #{ev['sequence']}:</b> {ev['id']} &nbsp;|&nbsp; <b>Generated:</b> {generated}",
        ss["BodySmall"]))
    story.append(Spacer(1, 4))

    verdict_para = Paragraph(
        f"VERDICT: {verdict['status']}" + (" (PROVISIONAL)" if result["provisional"] else ""),
        ParagraphStyle("V", parent=ss["Verdict"], textColor=status_color),
    )
    story.append(verdict_para)
    story.append(Paragraph(f"<b>Reason:</b> {verdict['reason']}", ss["BodySmall"]))
    story.append(Spacer(1, 4))
    story.append(Paragraph(f"<b>Size criterion:</b> {verdict['criterion']}", ss["BodySmall"]))
    story.append(Paragraph(f"<b>Comparison / rounding rule:</b> {verdict['rounding_rule']}", ss["BodySmall"]))
    if verdict.get("completeness_issues"):
        story.append(Paragraph(
            "<b>Data completeness issues:</b> " + "; ".join(verdict["completeness_issues"]) +
            " (a PASS is never issued with missing, unmatched, ambiguous or rejected data).",
            ss["BodySmall"]))
    story.append(Spacer(1, 6))

    limits = verdict.get("limits")
    if limits:
        lim_rows = [
            ("Tolerance", limits["label"]),
            ("Source", limits["source"]),
            ("Size-step citation", limits.get("range_source") or limits["source"]),
            ("Upper / lower deviation", f"{limits['upper_deviation_um']:g} / {limits['lower_deviation_um']:g} um"),
            ("Accepted diameter range", f"{limits['lower_mm']:.4f} to {limits['upper_mm']:.4f} mm"),
            ("Measurement uncertainty U", f"{verdict['uncertainty_um']:g} um"),
        ]
    else:
        lim_rows = [("Tolerance", "NONE - no verdict issued (point mode not selected/confirmed, or 'unknown')")]
    story.append(Paragraph("1. Part, Input File and Tolerance", ss["H2"]))
    story.append(_kv_table([
        ("Part name", result["part"]["name"]),
        ("Nominal diameter / length", f"{result['part']['nominal_diameter_mm']:g} mm / {result['part']['length_mm']:g} mm"),
        ("Sections x points", f"{result['setup']['sections']} x {result['setup']['points_per_section']} "
                              f"(margin {result['setup'].get('margin_mm')} mm, start angle {result['setup'].get('start_angle_deg')} deg)"),
        ("Input file name", inp["filename"]),
        ("Input file SHA-256", inp["sha256"]),
        ("Accepted / rejected rows", f"{inp['accepted_count']} / {len(inp['rejected_rows'])}"),
        ("Sections derived from Z", str(inp.get("derived_section_count", 0))),
        ("Software version", result["version"]),
        ("Calculation time", f"{result['calculation_time_s']:.6f} s (parsing, fit, alignment, compensation, matching, verdict)"),
    ] + lim_rows, ss))
    story.append(Spacer(1, 4))
    story.append(Paragraph(
        "<b>Header metadata read from # lines:</b> " +
        "; ".join(f"{k}={v}" for k, v in inp["header_metadata"].items() if v is not None),
        ss["BodySmall"]))
    story.append(Paragraph(
        "<b>Deterministic settings:</b> selected_point_mode=" + str(pr.get("selected_point_mode")) +
        f", confirmed={pr.get("surface_confirmed")}, compensation_mode={pr['mode']}" +
        f", compensation_basis={pr.get('compensation_basis')}, probe_radius={pr['probe_radius_mm']:g} mm, "
        f"ijk_meaning={pr['ijk_meaning']}, axial_datum={al['axial_datum_mode']}, uncertainty={verdict['uncertainty_um']:g} um",
        ss["BodySmall"]))
    story.append(Paragraph(
        f"<b>Raw coordinate integrity:</b> fingerprint {inp['records_fingerprint'][:24]}... "
        f"(unchanged after processing: {inp['records_fingerprint_unchanged']})", ss["BodySmall"]))

    story.append(Paragraph("2. Process Flowchart (Executed Steps)", ss["H2"]))
    story.append(Flowchart(result.get("flowchart_steps") or []))
    story.append(PageBreak())

    story.append(Paragraph("3. Assumptions and Provisional Statements", ss["H2"]))
    for a in result["assumptions"]:
        story.append(Paragraph("&bull; " + str(a), ss["BodySmall"]))
    if result["provisional_reasons"]:
        story.append(Paragraph("<b>This report is PROVISIONAL because:</b>", ss["BodySmall"]))
        for r in result["provisional_reasons"]:
            story.append(Paragraph("&bull; " + str(r), ss["BodySmall"]))
    else:
        story.append(Paragraph("No provisional conditions flagged.", ss["BodySmall"]))
    if inp["warnings"]:
        story.append(Paragraph("<b>Import warnings:</b>", ss["BodySmall"]))
        for w in inp["warnings"]:
            story.append(Paragraph("&bull; " + str(w), ss["BodySmall"]))

    story.append(Paragraph("4. Equations Really Used (Code Traceability)", ss["H2"]))
    for eq in result.get("equations_used", []):
        story.append(Paragraph(f"<b>{eq['name']}</b> ({eq['used_in']})", ss["BodySmall"]))
        story.append(Paragraph(eq["equation"], ss["MonoSmall"]))
        story.append(Paragraph(f"Result fields: {eq['result_fields']}", ss["MonoSmall"]))

    story.append(Paragraph("5. Fitting, Alignment, Probe Comparison and Matching", ss["H2"]))
    story.append(_kv_table([
        ("Fitted diameter (before compensation)", f"{fit['fitted_diameter_mm']:.6f} mm"),
        ("Fitted diameter (surface, after compensation)", f"{dev['fitted_diameter_mm']:.6f} mm"),
        ("Fitted radius / init source", f"{fit['radius_mm']:.6f} mm / {fit['init_source']}"),
        ("Axis direction (CMM frame)", ", ".join(f"{v:.9f}" for v in fit["axis_direction"])),
        ("Axis intersection at z=0 (CMM frame)", ", ".join(f"{v:.6f}" for v in fit["axis_point_at_z0_mm"]) + " mm"),
        ("Tilt total / tilt X / tilt Y", f"{al['tilt_total_deg']:.6f} / {al['tilt_x_deg']:.6f} / {al['tilt_y_deg']:.6f} deg"),
        ("Axis offset at z=0", f"{al['axis_offset_mm']:.6f} mm"),
        ("Residual RMS / max |e|", f"{fit['rms_residual_mm']:.6f} / {fit['max_abs_residual_mm']:.6f} mm"),
        ("Jacobian condition / singular values", f"{fit['jacobian_condition']:.3g} / " + ", ".join(f"{v:.4g}" for v in fit["singular_values"])),
        ("Angular coverage / axial span", f"{fit['angular_coverage_deg']:.1f} deg / {fit['axial_span_mm']:.3f} mm"),
        ("Flagged outliers (retained)", str(fit["diagnostics"]["n_flagged_outliers"])),
        ("Probe mode / compensation basis", f"{pr['mode']} / {pr.get('compensation_basis')}"),
        ("Probe radius applied", f"{pr['compensation_applied_mm']:g} mm"),
        ("IJK meaning / mean dot / sign agreement",
         f"{pr['ijk_meaning']} / {pr['ijk_mean_dot_radial']} / {pr['ijk_sign_consistent_fraction']}"),
        ("IJK direction check / failures",
         f"{pr.get('ijk_direction_check_fraction')} / {pr.get('ijk_points_failed_direction_check')}"),
        ("IJK-compensated diameter / fitted-normal diameter",
         f"{pr.get('ijk_method_diameter_mm')} / {pr.get('fitted_normal_diameter_mm')} mm"),
        ("Method difference (IJK - fitted) / mean, max point offset",
         f"{pr.get('method_diameter_difference_um')} um / "
         f"{pr.get('method_mean_point_offset_um')}, {pr.get('method_max_point_offset_um')} um"),
        ("Matched / unmatched / ambiguous",
         f"{len(mt['measured_to_nominal'])} / {len(mt['unmatched_measured'])} / {len(mt['ambiguous_measured'])}"),
        ("ID cross-check agreement", f"{mt['id_agreement_count']} / {mt['id_checked_count']}"),
        ("Max axial / angular assignment error",
         f"{mt['max_axial_assignment_error_mm']:.5f} mm / {mt['max_angular_assignment_error_deg']:.3f} deg"),
        ("Roll convention", f"{al['roll_deg']:.4f} deg (convention={al['roll_is_convention']})"),
        ("Axial datum convention", f"{al['axial_datum_mode']} (convention={al['axial_is_convention']})"),
    ], ss))
    story.append(Spacer(1, 4))
    story.append(Paragraph("<b>Probe method comparison note:</b> " + str(pr.get("method_comparison_note")), ss["BodySmall"]))
    story.append(Spacer(1, 4))
    T4 = al["transform_4x4"]
    story.append(Paragraph("<b>4x4 transform (measured CMM frame &rarr; part frame):</b>", ss["BodySmall"]))
    story.append(_table([[f"{v:+.9f}" for v in row] for row in T4],
                        [42 * mm] * 4, font_size=7.5, header=False))
    story.append(Spacer(1, 4))
    R = al["R"]
    t = al["t"]
    inv = [[R[j][i] for j in range(3)] for i in range(3)]
    inv_t = [-sum(inv[i][j] * t[j] for j in range(3)) for i in range(3)]
    story.append(Paragraph("<b>Inverse alignment (part frame &rarr; measured CMM frame, used for corrected theoretical points):</b>", ss["BodySmall"]))
    story.append(_table([[f"{v:+.9f}" for v in row + [inv_t[k]]] for k, row in enumerate(inv)],
                        [42 * mm] * 4, font_size=7.5, header=False))
    story.append(Spacer(1, 4))
    rs = dev["radial_residual_stats"]
    ast = dev["axial_residual_stats"]
    story.append(Paragraph(
        f"<b>Radial residuals (mm):</b> min {rs['min_mm']:+.6f}, max {rs['max_mm']:+.6f}, "
        f"mean {rs['mean_mm']:+.6f}, std {rs['std_mm']:.6f}, RMS {rs['rms_mm']:.6f}, range {rs['range_mm']:.6f}. "
        f"<b>Axial residuals (mm):</b> min {ast['min_mm']:+.6f}, max {ast['max_mm']:+.6f}, RMS {ast['rms_mm']:.6f}.",
        ss["BodySmall"]))

    story.append(PageBreak())
    story.append(Paragraph("6. Theoretical Geometry and All Generated Points", ss["H2"]))
    setup = result["setup"]
    zs = sorted({p["z"] for p in result["nominal_points"]})
    story.append(Paragraph(
        f"Theoretical nominal cylinder: D = {setup['nominal_diameter_mm']:g} mm, R = {setup['nominal_diameter_mm'] / 2:g} mm, "
        f"L = {setup['length_mm']:g} mm, S = {setup['sections']} sections, P = {setup['points_per_section']} points/section, "
        f"end margin = {setup.get('margin_mm')} mm, start angle = {setup.get('start_angle_deg')} deg. "
        f"Generated points = {len(result['nominal_points'])}. Section z positions: "
        + ", ".join(f"{z:g}" for z in zs) + " mm.",
        ss["BodySmall"]))
    story.append(Paragraph(
        "Corrected theoretical points are the generated nominal points transformed by the inverse estimated alignment "
        "into the measured CMM frame (R^T (p_nom - t)); they are derived geometry, never measured or modified coordinates.",
        ss["BodySmall"]))
    cp = {p["id"]: p for p in result.get("corrected_theoretical_points", [])}
    th_data = [["ID", "Section", "Theta", "Theor X", "Theor Y", "Theor Z",
                "Out I", "Out J", "Out K", "Corr X", "Corr Y", "Corr Z"]]
    for p in result["nominal_points"]:
        c = cp.get(p["id"], {}).get("corrected_xyz_mm", [float("nan")] * 3)
        th_data.append([
            p["id"], p["section"], f"{p['theta_deg']:.1f}",
            f"{p['x']:.4f}", f"{p['y']:.4f}", f"{p['z']:.4f}",
            f"{p['i']:.4f}", f"{p['j']:.4f}", f"{p['k']:.4f}",
            f"{c[0]:.4f}", f"{c[1]:.4f}", f"{c[2]:.4f}",
        ])
    story.append(_table(th_data, [15 * mm, 15 * mm, 11 * mm, 16 * mm, 16 * mm, 13 * mm,
                                  12 * mm, 12 * mm, 10 * mm, 16 * mm, 16 * mm, 13 * mm], font_size=6))
    story.append(PageBreak())

    story.append(Paragraph("7. Diameters, Limits and Verdict Details", ss["H2"]))
    sec_data = [["Section", "Nominal Z (mm)", "Mean Z (mm)", "N", "Diameter (mm)",
                 "Radial min (mm)", "Radial max (mm)", "PASS/FAIL"]]
    for s in dev["section_diameters"]:
        sec_data.append([s["section"], f"{s['nominal_z_mm']:.4f}", f"{s['mean_z_mm']:.4f}", str(s["n_points"]),
                         f"{s['diameter_mm']:.4f}", f"{s['radial_min_mm']:.4f}", f"{s['radial_max_mm']:.4f}",
                         _status_of(verdict, "section_diameter", s["section"], 0)])
    story.append(Paragraph("<b>Per-section diameters (each checked against the limits)</b>", ss["BodySmall"]))
    story.append(_table(sec_data, [21 * mm, 26 * mm, 26 * mm, 12 * mm, 27 * mm, 27 * mm, 27 * mm, 17 * mm]))
    story.append(Spacer(1, 6))
    tp_data = [["#", "Section", "Opposite IDs", "Angle (deg)", "Radial A (mm)", "Radial B (mm)",
                "2-point D (mm)", "PASS/FAIL"]]
    for i, t in enumerate(dev["two_point_diameters"], 1):
        tp_data.append([str(i), t["section"], f"{t['id_a']} / {t['id_b']}", f"{t['nominal_angle_deg']:.1f}",
                        f"{t['radial_a_mm']:.4f}", f"{t['radial_b_mm']:.4f}", f"{t['diameter_mm']:.4f}",
                        _status_of(verdict, "two_point_diameter", f"2PT {i:02d}", i)])
    story.append(Paragraph(f"<b>Two-point diameters ({len(dev['two_point_diameters'])} opposite pairs, each checked against the limits)</b>", ss["BodySmall"]))
    story.append(_table(tp_data, [10 * mm, 20 * mm, 40 * mm, 20 * mm, 25 * mm, 25 * mm, 27 * mm, 17 * mm]))
    story.append(Spacer(1, 6))
    if verdict["checked_values"]:
        story.append(Paragraph(
            "<b>Values entering the size criterion (compared on the 1e-6 mm grid; Value is the raw double, Compared is the rounded value used)</b>",
            ss["BodySmall"]))
        chk = [["Category", "Name", "Value (mm)", "Compared @1e-6", "Margin (um)",
                "In limits", "In U", "PASS/FAIL"]]
        for c in verdict["checked_values"]:
            chk.append([c["category"], c["name"], f"{c['value_mm']:.6f}",
                        f"{c.get('compared_value_mm', c['value_mm']):.6f}",
                        f"{c['margin_to_nearest_limit_mm'] * 1000:+.3f}",
                        "YES" if c["within_limits"] else "NO",
                        "YES" if c["within_uncertainty_of_limit"] else "NO",
                        c.get("status", "PASS")])
        story.append(_table(chk, [27 * mm, 18 * mm, 26 * mm, 28 * mm, 24 * mm, 18 * mm, 16 * mm, 21 * mm]))
        if verdict["causing_values"]:
            story.append(Paragraph("<b>Values causing the verdict:</b> " +
                                   ", ".join(f"{c['name']}={c.get('compared_value_mm', c['value_mm']):.6f} mm"
                                             for c in verdict["causing_values"][:10]),
                                   ss["BodySmall"]))

    story.append(PageBreak())
    story.append(Paragraph("8. Point Table (Theoretical, Corrected and Measured Coordinates)", ss["H2"]))
    story.append(Paragraph(
        "Raw columns are the exact imported values (never modified). Corrected theoretical XYZ are nominal points "
        "moved into the measured CMM frame by the inverse estimated alignment. dX, dY, dZ = measured CMM minus "
        "corrected theoretical; radial deviation is the signed distance from the theoretical surface along its "
        "outward normal; e_rad is the radial residual against the fitted surface.",
        ss["BodySmall"]))
    ct = [["Line", "Raw ID", "Raw Sec", "Nominal ID", "Th X", "Th Y", "Th Z",
           "Corr X", "Corr Y", "Corr Z", "Meas X", "Meas Y", "Meas Z"]]
    dv = [["Line", "Raw ID", "Raw Sec", "Nominal ID", "dX", "dY", "dZ",
           "Radial dev.", "e_rad (mm)", "e_axial", "Outlier"]]
    for row in dev["point_rows"]:
        ct.append([
            str(row["line_no"]), str(row["raw_id"] or ""), str(row["raw_section"] or ""),
            str(row["assigned_nominal_id"] or ""),
            *[f"{row[k]:.4f}" if row.get(k) is not None else "" for k in (
                "theoretical_x_mm", "theoretical_y_mm", "theoretical_z_mm",
                "corrected_x_mm", "corrected_y_mm", "corrected_z_mm",
                "raw_x_mm", "raw_y_mm", "raw_z_mm")],
        ])
        dv.append([
            str(row["line_no"]), str(row["raw_id"] or ""), str(row["raw_section"] or ""),
            str(row["assigned_nominal_id"] or ""),
            *[f"{row[k]:+.5f}" if row.get(k) is not None else "" for k in (
                "dx_mm", "dy_mm", "dz_mm", "radial_deviation_mm", "radial_residual_mm", "axial_residual_mm")],
            "YES" if row["flagged_outlier"] else "",
        ])
    story.append(Paragraph("<b>Theoretical, corrected and measured XYZ (mm)</b>", ss["BodySmall"]))
    story.append(_table(ct, [12 * mm, 16 * mm, 15 * mm, 17 * mm,
                             16 * mm, 16 * mm, 14 * mm, 16 * mm, 16 * mm, 14 * mm,
                             16 * mm, 16 * mm, 14 * mm], font_size=6))
    story.append(Spacer(1, 6))
    story.append(Paragraph("<b>Matched IDs and point deviations dX, dY, dZ, radial deviation (mm)</b>", ss["BodySmall"]))
    story.append(_table(dv, [12 * mm, 16 * mm, 15 * mm, 17 * mm, 18 * mm, 18 * mm, 18 * mm,
                             21 * mm, 21 * mm, 18 * mm, 14 * mm], font_size=6.2))

    if inp["rejected_rows"]:
        story.append(Spacer(1, 6))
        story.append(Paragraph("<b>Rejected rows (explicitly confirmed to be excluded, listed for traceability)</b>", ss["BodySmall"]))
        rej = [["Line", "Reason", "Raw line"]]
        for r in inp["rejected_rows"]:
            rej.append([str(r["line_no"]), str(r["reason"]), str(r["raw"])[:110]])
        story.append(_table(rej, [15 * mm, 65 * mm, 110 * mm], font_size=7))

    story.append(PageBreak())
    story.append(Paragraph("9. Evaluation History (All Evaluations Retained)", ss["H2"]))
    story.append(Paragraph("<b>Original and alternative evaluations side by side</b>", ss["BodySmall"]))
    sb = _side_by_side(inspection["evaluations"])
    n_cols = len(inspection["evaluations"])
    first_w = 42 * mm
    other_w = (178 * mm - first_w) / max(n_cols, 1)
    story.append(_table(sb, [first_w] + [other_w] * n_cols, font_size=6.8))
    story.append(Spacer(1, 8))
    hist = [["#", "Evaluation ID", "Tolerance", "Verdict", "Provisional", "Created (UTC)"]]
    for e in inspection["evaluations"]:
        tspec = e["tolerance"]
        tlabel = f"ISO {tspec.get('grade')}" if tspec.get("kind") == "iso_h" else \
            f"Custom {tspec.get('lower_deviation_um')}/{tspec.get('upper_deviation_um')} um"
        hist.append([str(e["sequence"]), e["id"], tlabel, e["verdict"],
                     "YES" if e["provisional"] else "NO", e["created_at"]])
    story.append(_table(hist, [12 * mm, 36 * mm, 45 * mm, 32 * mm, 24 * mm, 44 * mm], font_size=7.5))
    story.append(Spacer(1, 8))
    story.append(Paragraph(
        f"Document generated {generated} by HNS-RE2SD v{result['version']}. "
        "Scope excludes coaxiality, runout, certified cylindricity, internal holes and direct CMM control.",
        ss["BodySmall"]))

    doc.build(story)
    out_dir = report_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"report_{inspection['id']}_eval{ev['sequence']}.pdf"
    out.write_bytes(buf.getvalue())
    return buf.getvalue()
