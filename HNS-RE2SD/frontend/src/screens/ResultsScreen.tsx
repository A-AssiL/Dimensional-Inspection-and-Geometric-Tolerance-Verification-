import { useMemo, useState } from 'react'
import CylinderView from '../components/CylinderView'
import ResidualChart from '../components/ResidualChart'
import ToleranceChart from '../components/ToleranceChart'
import { api } from '../api'
import type { InspectionRecord, PointRow, Verdict } from '../types'

interface Props {
  record: InspectionRecord
  onGoHistory: () => void
}

function diameterStatus(name: string, category: string, verdict: Verdict): string {
  const found = verdict.checked_values.find(
    (c) => c.category === category && c.name === name,
  )
  return found?.status ?? (verdict.status === 'NOT_EVALUATED' ? 'NOT_EVALUATED' : 'N/A')
}

function StatusBadge({ status }: { status: string }) {
  const cls = status === 'PASS' ? 'badge-pass' : status === 'FAIL' ? 'badge-fail'
    : status === 'INCONCLUSIVE' ? 'badge-inconclusive' : 'badge-neutral'
  return <span className={`badge ${cls}`}>{status}</span>
}

export default function ResultsScreen({ record, onGoHistory }: Props) {
  const result = record.result
  const verdict = result.verdict
  const rows = result.deviations.point_rows
  const [selected, setSelected] = useState<number | null>(null)
  const [filterSection, setFilterSection] = useState('ALL')
  const [onlyOutliers, setOnlyOutliers] = useState(false)
  const [search, setSearch] = useState('')
  const [tab, setTab] = useState<'points' | 'diameters' | 'alignment'>('points')

  const sections = useMemo(() => [...new Set(rows.map((r) => r.assigned_section ?? '').filter(Boolean))], [rows])
  const filtered = useMemo(() => rows.filter((r) => {
    if (filterSection !== 'ALL' && r.assigned_section !== filterSection) return false
    if (onlyOutliers && !r.flagged_outlier) return false
    if (search && !`${r.raw_id ?? ''} ${r.assigned_nominal_id ?? ''} ${r.line_no}`.toLowerCase().includes(search.toLowerCase())) return false
    return true
  }), [rows, filterSection, onlyOutliers, search])
  const selectedRow: PointRow | null = selected !== null && selected < rows.length ? rows[selected] : null

  return (
    <section>
      <div className="page-header">
        <div>
          <h2>Inspection Results <span className="mono small muted">{record.id}</span></h2>
          <p className="subtitle">{record.part_name} &middot; {record.filename} &middot; D = {record.nominal_diameter_mm} mm, L = {record.length_mm} mm</p>
        </div>
        <div className="header-actions">
          <a className="btn" href={api.rawUrl(record.id)}>Download original file</a>
          <a className="btn" href={api.pointsExportUrl(record.id, 'csv')}>Points CSV</a>
          <a className="btn" href={api.pointsExportUrl(record.id, 'txt')}>Points TXT</a>
          <a className="btn btn-primary" href={api.pdfUrl(record.id)}>Download PDF report</a>
          <button className="btn" onClick={onGoHistory}>Re-evaluation history &rarr;</button>
        </div>
      </div>

      <div className={`verdict-banner verdict-${verdict.status.toLowerCase()}`}>
        <div className="verdict-main">
          <span className="verdict-status">{verdict.status}</span>
          {result.provisional && <span className="badge badge-provisional">PROVISIONAL</span>}
        </div>
        <div>{verdict.reason}</div>
        <div className="small">{verdict.criterion} &nbsp;|&nbsp; {verdict.rounding_rule}</div>
      </div>

      {result.provisional_reasons.length > 0 && (
        <div className="warn-box">
          <b>Provisional conditions:</b>
          <ul>{result.provisional_reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
        </div>
      )}
      {result.input.warnings.length > 0 && (
        <div className="warn-box">
          <b>Import warnings:</b>
          <ul>{result.input.warnings.map((r, i) => <li key={i}>{r}</li>)}</ul>
        </div>
      )}

      <div className="metric-row">
        <div className="metric"><span>Fitted diameter</span><b>{result.deviations.fitted_diameter_mm.toFixed(5)} mm</b></div>
        <div className="metric"><span>Accepted range</span><b>{verdict.limits
          ? `${verdict.limits.lower_mm.toFixed(4)} – ${verdict.limits.upper_mm.toFixed(4)} mm` : 'not issued'}</b></div>
        <div className="metric"><span>Tilt total</span><b>{result.alignment.tilt_total_deg.toFixed(5)}&deg;</b></div>
        <div className="metric"><span>Axis offset</span><b>{result.alignment.axis_offset_mm.toFixed(5)} mm</b></div>
        <div className="metric"><span>Radial RMS</span><b>{(result.deviations.radial_residual_stats.rms_mm * 1000).toFixed(3)} µm</b></div>
        <div className="metric"><span>Matched points</span><b>{Object.keys(result.matching.measured_to_nominal ?? {}).length} / {result.input.accepted_count}</b></div>
      </div>

      <div className="card">
        <h3>Tolerance Band Chart</h3>
        <ToleranceChart verdict={verdict} nominalDiameter={Number(result.setup.nominal_diameter_mm)} />
      </div>

      <div className="card">
        <h3>Interactive 3D View — Nominal, Measured &amp; Fitted Geometry</h3>
        <CylinderView result={result} selectedIndex={selected} onSelectPoint={setSelected} />
        <div className="selected-detail">
          {selectedRow ? (
            <>
              <b>Selected point: {selectedRow.raw_id ?? `line ${selectedRow.line_no}`}</b>
              <span>Section {selectedRow.assigned_section ?? '-'} &rarr; nominal {selectedRow.assigned_nominal_id ?? '-'}</span>
              <span>Raw measured XYZ (CMM): ({selectedRow.raw_x_mm.toFixed(4)}, {selectedRow.raw_y_mm.toFixed(4)}, {selectedRow.raw_z_mm.toFixed(4)}) mm</span>
              {selectedRow.theoretical_x_mm != null && (
                <span>Theoretical XYZ (part): ({selectedRow.theoretical_x_mm.toFixed(4)}, {selectedRow.theoretical_y_mm!.toFixed(4)}, {selectedRow.theoretical_z_mm!.toFixed(4)}) mm</span>
              )}
              {selectedRow.corrected_x_mm != null && (
                <span>Corrected theoretical XYZ (CMM): ({selectedRow.corrected_x_mm.toFixed(4)}, {selectedRow.corrected_y_mm!.toFixed(4)}, {selectedRow.corrected_z_mm!.toFixed(4)}) mm</span>
              )}
              {selectedRow.dx_mm != null && (
                <span>dX / dY / dZ (measured &minus; corrected): ({selectedRow.dx_mm.toFixed(5)}, {selectedRow.dy_mm!.toFixed(5)}, {selectedRow.dz_mm!.toFixed(5)}) mm</span>
              )}
              {selectedRow.radial_deviation_mm != null && (
                <span>Radial deviation from theoretical surface: {(selectedRow.radial_deviation_mm * 1000).toFixed(3)} µm</span>
              )}
              <span>Aligned/compensated part XYZ: ({selectedRow.part_x_mm.toFixed(4)}, {selectedRow.part_y_mm.toFixed(4)}, {selectedRow.part_z_mm.toFixed(4)}) mm</span>
              <span>Radial: {selectedRow.radial_mm.toFixed(5)} mm</span>
              <span>e_rad: {(selectedRow.radial_residual_mm * 1000).toFixed(3)} µm</span>
              {selectedRow.flagged_outlier && <span className="badge badge-fail">Flagged outlier (retained)</span>}
            </>
          ) : <span className="muted">Click a measured point in the 3D view or the residual chart to inspect it.</span>}
        </div>
        <h4>Radial residual profile (µm)</h4>
        <ResidualChart rows={rows} selectedIndex={selected} onSelect={setSelected} />
      </div>

      <div className="card">
        <div className="tab-bar">
          <button className={tab === 'points' ? 'tab active' : 'tab'} onClick={() => setTab('points')}>Point table</button>
          <button className={tab === 'diameters' ? 'tab active' : 'tab'} onClick={() => setTab('diameters')}>Diameters &amp; residuals</button>
          <button className={tab === 'alignment' ? 'tab active' : 'tab'} onClick={() => setTab('alignment')}>Alignment, probe &amp; assumptions</button>
        </div>

        {tab === 'points' && (
          <>
            <div className="filter-row">
              <input placeholder="Search ID / line" value={search} onChange={(e) => setSearch(e.target.value)} />
              <select value={filterSection} onChange={(e) => setFilterSection(e.target.value)}>
                <option value="ALL">All sections</option>
                {sections.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
              <label className="check-line"><input type="checkbox" checked={onlyOutliers}
                onChange={(e) => setOnlyOutliers(e.target.checked)} /> Flagged outliers only</label>
              <span className="muted small">{filtered.length} of {rows.length} points</span>
            </div>
            <div className="table-wrap tall-table">
              <table className="compact">
                <thead><tr>
                  <th>Line</th><th>Raw ID</th><th>Raw section</th><th>Nominal ID</th>
                  <th>Raw X</th><th>Raw Y</th><th>Raw Z</th>
                  <th>Part X</th><th>Part Y</th><th>Part Z</th>
                  <th>Radial</th><th>e_rad (µm)</th><th>Outlier</th>
                </tr></thead>
                <tbody>
                  {filtered.map((r) => (
                    <tr key={r.measured_index} className={selected === r.measured_index ? 'row-selected' : ''}
                        onClick={() => setSelected(r.measured_index)} style={{ cursor: 'pointer' }}>
                      <td>{r.line_no}</td><td className="mono">{r.raw_id ?? '-'}</td>
                      <td className="mono">{r.raw_section ?? '-'}</td>
                      <td className="mono">{r.assigned_nominal_id ?? '-'}</td>
                      {[r.raw_x_mm, r.raw_y_mm, r.raw_z_mm, r.part_x_mm, r.part_y_mm, r.part_z_mm, r.radial_mm]
                        .map((v, i) => <td key={i} className="mono">{v.toFixed(4)}</td>)}
                      <td className="mono">{(r.radial_residual_mm * 1000).toFixed(2)}</td>
                      <td>{r.flagged_outlier ? 'YES' : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <h4 style={{ marginTop: 14 }}>Theoretical, corrected and measured XYZ with matched IDs and deviations (mm)</h4>
            <p className="hint">Theoretical = nominal geometry; corrected theoretical = nominal moved into the measured CMM frame by the inverse estimated alignment; measured XYZ are never modified. dX, dY, dZ = measured CMM &minus; corrected theoretical; radial deviation is signed along the theoretical outward normal.</p>
            <div className="table-wrap tall-table">
              <table className="compact">
                <thead><tr>
                  <th>Line</th><th>Raw ID</th><th>Matched nominal ID</th>
                  <th>Th X</th><th>Th Y</th><th>Th Z</th>
                  <th>Corr X</th><th>Corr Y</th><th>Corr Z</th>
                  <th>Meas X</th><th>Meas Y</th><th>Meas Z</th>
                  <th>dX</th><th>dY</th><th>dZ</th>
                  <th>Radial dev. (µm)</th>
                </tr></thead>
                <tbody>
                  {filtered.map((r) => {
                    const fmt = (v: number | null | undefined, scale = 1, digits = 5) =>
                      v == null ? '-' : (v * scale).toFixed(digits)
                    return (
                      <tr key={`dev-${r.measured_index}`} className={selected === r.measured_index ? 'row-selected' : ''}
                          onClick={() => setSelected(r.measured_index)} style={{ cursor: 'pointer' }}>
                        <td>{r.line_no}</td>
                        <td className="mono">{r.raw_id ?? '-'}</td>
                        <td className="mono">{r.assigned_nominal_id ?? '-'}</td>
                        {[r.theoretical_x_mm, r.theoretical_y_mm, r.theoretical_z_mm,
                          r.corrected_x_mm, r.corrected_y_mm, r.corrected_z_mm,
                          r.raw_x_mm, r.raw_y_mm, r.raw_z_mm].map((v, i) =>
                          <td key={`c${i}`} className="mono">{fmt(v, 1, 4)}</td>)}
                        {[r.dx_mm, r.dy_mm, r.dz_mm].map((v, i) =>
                          <td key={`d${i}`} className="mono">{fmt(v)}</td>)}
                        <td className="mono">{fmt(r.radial_deviation_mm, 1000, 2)}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}

        {tab === 'diameters' && (
          <>
          <div className="kv" style={{ marginBottom: 10 }}>
            <div><span>Overall result</span><b><StatusBadge status={verdict.status} /> {verdict.provisional ? 'PROVISIONAL' : ''}</b></div>
            <div><span>Section diameters PASS / FAIL / INCONCLUSIVE</span><b>{result.deviations.section_diameters.filter((s) => diameterStatus(s.section.replace('_', ' '), 'section_diameter', verdict) === 'PASS').length} / {result.deviations.section_diameters.filter((s) => diameterStatus(s.section.replace('_', ' '), 'section_diameter', verdict) === 'FAIL').length} / {result.deviations.section_diameters.filter((s) => diameterStatus(s.section.replace('_', ' '), 'section_diameter', verdict) === 'INCONCLUSIVE').length}</b></div>
            <div><span>Two-point diameters PASS / FAIL / INCONCLUSIVE</span><b>{result.deviations.two_point_diameters.filter((_, i) => diameterStatus(`2PT ${String(i + 1).padStart(2, '0')}`, 'two_point_diameter', verdict) === 'PASS').length} / {result.deviations.two_point_diameters.filter((_, i) => diameterStatus(`2PT ${String(i + 1).padStart(2, '0')}`, 'two_point_diameter', verdict) === 'FAIL').length} / {result.deviations.two_point_diameters.filter((_, i) => diameterStatus(`2PT ${String(i + 1).padStart(2, '0')}`, 'two_point_diameter', verdict) === 'INCONCLUSIVE').length}</b></div>
          </div>
          <div className="grid-2">
            <div>
              <h4>Per-section diameters ({result.deviations.section_diameters.length})</h4>
              <div className="table-wrap small-table">
                <table className="compact">
                  <thead><tr><th>Section</th><th>Nominal z</th><th>N</th><th>Diameter (mm)</th><th>PASS / FAIL</th></tr></thead>
                  <tbody>{result.deviations.section_diameters.map((s) => (
                    <tr key={s.section}><td className="mono">{s.section}</td><td className="mono">{s.nominal_z_mm.toFixed(3)}</td>
                      <td>{s.n_points}</td><td className="mono">{s.diameter_mm.toFixed(5)}</td>
                      <td><StatusBadge status={diameterStatus(s.section.replace('_', ' '), 'section_diameter', verdict)} /></td></tr>
                  ))}</tbody>
                </table>
              </div>
            </div>
            <div>
              <h4>Radial / axial residual statistics (mm)</h4>
              <table className="compact">
                <thead><tr><th>Statistic</th><th>Radial</th><th>Axial</th></tr></thead>
                <tbody>{['min_mm', 'max_mm', 'mean_mm', 'std_mm', 'rms_mm', 'range_mm'].map((k) => (
                  <tr key={k}><td className="mono">{k}</td>
                    <td className="mono">{Number(result.deviations.radial_residual_stats[k]).toFixed(6)}</td>
                    <td className="mono">{Number(result.deviations.axial_residual_stats[k]).toFixed(6)}</td></tr>
                ))}</tbody>
              </table>
              <h4>Two-point diameters ({result.deviations.two_point_diameters.length})</h4>
              <div className="table-wrap small-table">
                <table className="compact">
                  <thead><tr><th>Section</th><th>Pair</th><th>Angle</th><th>Diameter (mm)</th><th>PASS / FAIL</th></tr></thead>
                  <tbody>{result.deviations.two_point_diameters.map((t, i) => (
                    <tr key={i}><td className="mono">{t.section}</td><td className="mono">{t.id_a} / {t.id_b}</td>
                      <td>{t.nominal_angle_deg.toFixed(0)}&deg;</td><td className="mono">{t.diameter_mm.toFixed(5)}</td>
                      <td><StatusBadge status={diameterStatus(`2PT ${String(i + 1).padStart(2, '0')}`, 'two_point_diameter', verdict)} /></td></tr>
                  ))}</tbody>
                </table>
              </div>
            </div>
          </div>
          </>
        )}

        {tab === 'alignment' && (
          <div className="grid-2">
            <div>
              <h4>4&times;4 transform (measured CMM &rarr; part frame)</h4>
              <table className="compact matrix">
                <tbody>{result.alignment.transform_4x4.map((row, i) => (
                  <tr key={i}>{row.map((v, j) => <td key={j} className="mono">{v.toFixed(9)}</td>)}</tr>
                ))}</tbody>
              </table>
              <div className="kv">
                <div><span>Tilt X / Y / total</span><b>{result.alignment.tilt_x_deg.toFixed(5)} / {result.alignment.tilt_y_deg.toFixed(5)} / {result.alignment.tilt_total_deg.toFixed(5)} deg</b></div>
                <div><span>Axis offset at z=0</span><b>{result.alignment.axis_offset_mm.toFixed(6)} mm</b></div>
                <div><span>Fit init source</span><b>{result.fit.init_source}</b></div>
                <div><span>Jacobian condition</span><b>{result.fit.jacobian_condition.toExponential(3)}</b></div>
                <div><span>Angular coverage / axial span</span><b>{result.fit.angular_coverage_deg.toFixed(1)} deg / {result.fit.axial_span_mm.toFixed(2)} mm</b></div>
                <div><span>Flagged outliers (retained)</span><b>{result.fit.diagnostics.n_flagged_outliers}</b></div>
              </div>
            </div>
            <div>
              <h4>Probe &amp; matching</h4>
              <div className="kv">
                <div><span>Selected point mode / confirmed</span><b>{result.probe.selected_point_mode ?? 'not selected'} / {result.probe.surface_confirmed ? 'yes' : 'no'}</b></div>
                <div><span>Compensation mode / basis</span><b>{result.probe.mode} / {result.probe.compensation_basis ?? 'n/a'}</b></div>
                <div><span>Probe r applied</span><b>{result.probe.probe_radius_mm} mm</b></div>
                <div><span>Diameter before / after compensation</span><b>{result.probe.fitted_diameter_before_compensation_mm.toFixed(5)} / {result.probe.fitted_diameter_mm.toFixed(5)} mm</b></div>
                <div><span>IJK meaning / mean dot</span><b>{result.probe.ijk_meaning} / {result.probe.ijk_mean_dot_radial ?? 'n/a'}</b></div>
                <div><span>IJK direction check / failures</span><b>{result.probe.ijk_direction_check_fraction ?? 'n/a'} / {result.probe.ijk_points_failed_direction_check ?? 'n/a'}</b></div>
                <div><span>IJK method used?</span><b>{result.probe.ijk_compensation_used ? 'YES' : 'NO'}</b></div>
                <div><span>IJK vs fitted-normal diameter</span><b>{result.probe.ijk_method_diameter_mm?.toFixed(5) ?? 'n/a'} / {result.probe.fitted_normal_diameter_mm?.toFixed(5) ?? 'n/a'} mm</b></div>
                <div><span>Method difference / mean, max offset</span><b>{result.probe.method_diameter_difference_um?.toFixed(4) ?? 'n/a'} µm / {result.probe.method_mean_point_offset_um?.toFixed(4) ?? 'n/a'}, {result.probe.method_max_point_offset_um?.toFixed(4) ?? 'n/a'} µm</b></div>
                <div><span>ID cross-check</span><b>{result.matching.id_agreement_count} / {result.matching.id_checked_count}</b></div>
                <div><span>Unmatched / ambiguous</span><b>{result.matching.unmatched_measured.length} / {result.matching.ambiguous_measured.length}</b></div>
                <div><span>Input SHA-256</span><b className="mono small">{result.input.sha256}</b></div>
                <div><span>Calculation time</span><b>{result.calculation_time_s.toFixed(4)} s</b></div>
              </div>
              {result.probe.ijk_sign_warning && <div className="warn-box">{result.probe.ijk_sign_warning}</div>}
              {result.probe.method_comparison_note && <p className="hint">{result.probe.method_comparison_note}</p>}
              <h4>Assumptions</h4>
              <ul className="small">{result.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul>
            </div>
          </div>
        )}
      </div>

      {result.equations_used && (
        <div className="card">
          <h3>Equations Really Used (Code Traceability)</h3>
          <table className="compact">
            <thead><tr><th>Step</th><th>Equation</th><th>Code</th><th>Result fields</th></tr></thead>
            <tbody>{result.equations_used.map((e, i) => (
              <tr key={i}><td><b>{e.name}</b></td><td className="mono small">{e.equation}</td>
                <td className="mono small">{e.used_in}</td><td className="mono small">{e.result_fields}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {result.flowchart_steps && (
        <div className="card">
          <h3>Executed Process Flowchart</h3>
          <ol className="small">{result.flowchart_steps.map((s, i) => (
            <li key={i} className={s.kind === 'decision' ? '' : ''}><b>[{s.kind.toUpperCase()}]</b> {s.text.replace(/\n/g, ' — ')}</li>
          ))}</ol>
        </div>
      )}
    </section>
  )
}
