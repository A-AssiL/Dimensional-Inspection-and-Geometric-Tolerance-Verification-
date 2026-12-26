import { useState } from 'react'
import { api } from '../api'
import type { ImportPreviewData, InspectionSettings, IsoTable, Setup, ToleranceSpec } from '../types'

interface Props {
  setup: Setup
  isoTable: IsoTable | null
  text: string
  filename: string
  onTextChange: (text: string, filename: string) => void
  onCreated: (inspectionId: string) => void
}

// No silent defaults: the user must actively select a point mode (and a probe
// radius for probe-centre mode). Leaving them empty yields NOT_EVALUATED.
const DEFAULT_SETTINGS: InspectionSettings = {
  point_mode: null,
  probe_radius_mm: null,
  ijk_meaning: 'surface_normal',
  axial_datum_mode: 'first_section_convention',
  first_measured_point_is_start: false,
  allow_rejected_rows: false,
  header_confirmed: false,
  surface_confirmed: false,
  min_angular_coverage_deg: 270,
  section_tolerance_mm: null,
}

export default function ImportScreen({ setup, isoTable, text, filename, onTextChange, onCreated }: Props) {
  const [preview, setPreview] = useState<ImportPreviewData | null>(null)
  const [settings, setSettings] = useState<InspectionSettings>(DEFAULT_SETTINGS)
  const [tolKind, setTolKind] = useState<'iso_h' | 'custom'>('iso_h')
  const [grade, setGrade] = useState('h7')
  const [isoVerified, setIsoVerified] = useState(false)
  const [upperUm, setUpperUm] = useState(0)
  const [lowerUm, setLowerUm] = useState(-25)
  const [uncertaintyUm, setUncertaintyUm] = useState(0)
  const [includeFitted, setIncludeFitted] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const s = (key: keyof InspectionSettings, value: unknown) =>
    setSettings((prev) => ({ ...prev, [key]: value }))

  // Changing the point mode invalidates any earlier confirmation.
  const selectPointMode = (mode: 'surface' | 'probe_centre' | 'unknown') =>
    setSettings((prev) => ({
      ...prev,
      point_mode: mode,
      surface_confirmed: false,
    }))

  const loadFile = async (file: File) => {
    const content = await file.text()
    onTextChange(content, file.name)
    setPreview(null)
    setError(null)
    await doPreview(content, file.name)
  }

  const sectionZ = Array.from({ length: setup.sections }, (_, s) =>
    setup.margin_mm + s * (setup.length_mm - 2 * setup.margin_mm) / (setup.sections - 1))

  const doPreview = async (content: string, fname: string) => {
    setBusy(true); setError(null)
    try {
      const p = await api.importPreview(fname, content, setup.nominal_diameter_mm / 2, sectionZ)
      setPreview(p)
    } catch (e) { setError(String(e)) }
    finally { setBusy(false) }
  }

  const loadDemo = async (name: string) => {
    setBusy(true); setError(null)
    try {
      const res = await fetch(`/api/samples/${name}`)
      if (!res.ok) throw new Error(`Cannot load ${name}`)
      const content = await res.text()
      onTextChange(content, name)
      // Demo data never pre-selects the point mode or probe radius: the user must choose.
      await doPreview(content, name)
    } catch (e) { setError(String(e)) }
    finally { setBusy(false) }
  }

  const runInspection = async () => {
    setBusy(true); setError(null)
    const tolerance: ToleranceSpec = tolKind === 'iso_h'
      ? { kind: 'iso_h', grade, iso_table_verified: isoVerified, uncertainty_um: uncertaintyUm, include_fitted_diameter: includeFitted }
      : { kind: 'custom', upper_deviation_um: upperUm, lower_deviation_um: lowerUm, uncertainty_um: uncertaintyUm, include_fitted_diameter: includeFitted }
    try {
      const res = await api.createInspection({ setup, settings, tolerance, filename: filename || 'uploaded.txt', text })
      onCreated(res.inspection_id)
    } catch (e) { setError(String(e)) }
    finally { setBusy(false) }
  }

  const isoRange = isoTable?.ranges.find(
    (r) => r.over_mm < setup.nominal_diameter_mm && setup.nominal_diameter_mm <= r.up_to_and_including_mm,
  )
  const expectedTotal = setup.sections * setup.points_per_section

  return (
    <section>
      <div className="page-header">
        <div>
          <h2>Import &amp; Validation</h2>
          <p className="subtitle">Original coordinates are never modified; SHA-256 and rejected rows are recorded</p>
        </div>
        <div className="header-actions">
          <button className="btn" onClick={() => void api.nominalExport(setup, 'csv')}>
            Export nominal CSV
          </button>
          <button className="btn" onClick={() => void api.nominalExport(setup, 'txt')}>
            Export nominal TXT
          </button>
          <button className="btn" onClick={() => void loadDemo('synthetic_shaft_50x100_surface.csv')}>
            Load synthetic demo (surface)
          </button>
          <button className="btn" onClick={() => void loadDemo('synthetic_probe_centre_r2.csv')}>
            Load synthetic demo (probe-centre)
          </button>
        </div>
      </div>
      {error && <div className="error-box"><b>Cannot proceed:</b> {error}</div>}
      <div className="grid-2">
        <div className="card">
          <h3>1. CMM file</h3>
          <div className="form-row">
            <input type="file" accept=".csv,.txt" onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) void loadFile(f)
            }} />
          </div>
          <label className="stacked">Or paste file content (filename: <span className="mono">{filename || 'uploaded.txt'}</span>)
            <textarea rows={8} className="mono" value={text} placeholder="ID;SECTION;X;Y;Z;I;J;K" onChange={(e) => onTextChange(e.target.value, filename || 'uploaded.txt')} />
          </label>
          <button className="btn btn-primary" disabled={!text || busy} onClick={() => void doPreview(text, filename || 'uploaded.txt')}>
            Validate &amp; preview
          </button>
          <p className="hint">Semicolon, comma, tab or space-separated TXT; decimal commas accepted with semicolon/space delimiters. # lines are parsed for nominal diameter, height, strategy and units.</p>
        </div>

        <div className="card">
          <h3>2. Header confirmation &amp; validation</h3>
          {!preview ? <div className="empty-note">Validate a file to inspect header metadata, column mapping and errors.</div> : (
            <>
              <div className="kv">
                <div><span>File SHA-256</span><b className="mono small">{preview.sha256}</b></div>
                <div><span>Delimiter / decimal comma</span><b>{preview.delimiter === ';' ? 'semicolon' : preview.delimiter === ',' ? 'comma' : preview.delimiter === ' ' ? 'space' : 'tab'} / {String(preview.decimal_comma)}</b></div>
                <div><span>Accepted points</span><b>{preview.accepted_count} (expected {expectedTotal})</b></div>
                <div><span>Sections</span><b>{Object.entries(preview.section_counts).map(([k, v]) => `${k}:${v}`).join(', ')}</b></div>
              </div>
              <h4>Header metadata read from # lines</h4>
              <table className="compact">
                <tbody>
                  {Object.entries(preview.header_metadata).map(([k, v]) => (
                    <tr key={k}><td className="mono">{k}</td><td>{v === null ? '(not declared)' : String(v)}</td></tr>
                  ))}
                </tbody>
              </table>
              <label className="check-line">
                <input type="checkbox" checked={settings.header_confirmed}
                  onChange={(e) => s('header_confirmed', e.target.checked)} />
                I confirm the header diameter, height, units and strategy above
              </label>
              <h4>Column mapping</h4>
              <p className="mono small">{preview.detected_columns.join(' | ')} &rarr; {
                Object.entries(preview.column_mapping).filter(([, v]) => v).map(([k, v]) => `${k.toUpperCase()}=${v}`).join(', ')
              }</p>
              {preview.warnings.map((w, i) => <div key={i} className="warn-box">{w}</div>)}
              {preview.rejected_rows.length > 0 && (
                <>
                  <h4>Rejected rows ({preview.rejected_rows.length})</h4>
                  <div className="table-wrap small-table">
                    <table className="compact">
                      <thead><tr><th>Line</th><th>Reason</th><th>Raw line</th></tr></thead>
                      <tbody>{preview.rejected_rows.map((r, i) => (
                        <tr key={i}><td>{r.line_no}</td><td>{r.reason}</td><td className="mono">{r.raw}</td></tr>
                      ))}</tbody>
                    </table>
                  </div>
                  <label className="check-line">
                    <input type="checkbox" checked={settings.allow_rejected_rows}
                      onChange={(e) => s('allow_rejected_rows', e.target.checked)} />
                    I explicitly confirm processing with these rejected rows (they will be listed in the PDF report)
                  </label>
                </>
              )}
              <h4>First accepted rows</h4>
              <div className="table-wrap small-table">
                <table className="compact">
                  <thead><tr><th>Line</th>{preview.detected_columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                  <tbody>{preview.preview_rows.map((r, i) => (
                    <tr key={i}><td>{String(r.line_no)}</td>
                      {preview.detected_columns.map((c) => <td key={c} className="mono">{r[c] === null ? '' : String(r[c])}</td>)}</tr>
                  ))}</tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <h3>3. Probe &amp; datum settings</h3>
          <div className="field-group">
            <span className="field-label">Measurement point mode (required, no silent default)</span>
            {(['surface', 'probe_centre', 'unknown'] as const).map((mode) => (
              <label key={mode} className="radio-line">
                <input type="radio" name="point_mode" checked={settings.point_mode === mode}
                  onChange={() => selectPointMode(mode)} />
                <b>{mode}</b>
                <span>{mode === 'surface' ? 'coordinates already on surface: no compensation'
                  : mode === 'probe_centre' ? 'stylus centre: subtract r along fitted outward normal'
                    : 'geometry only, no PASS/FAIL'}</span>
              </label>
            ))}
          </div>
          {!settings.point_mode && (
            <div className="warn-box">No point mode selected: the inspection computes geometry only and the verdict will be NOT_EVALUATED (no PASS/FAIL).</div>
          )}
          {settings.point_mode === 'unknown' && (
            <div className="warn-box">Point mode &lsquo;unknown&rsquo;: geometry only, the verdict will be NOT_EVALUATED.</div>
          )}
          {settings.point_mode === 'probe_centre' && (
            <label>Probe radius r (mm) — required
              <input type="number" step="0.01" min="0.01" placeholder="enter measured stylus radius"
                value={settings.probe_radius_mm ?? ''}
                onChange={(e) => s('probe_radius_mm', e.target.value === '' ? null : Number(e.target.value))} />
            </label>
          )}
          {settings.point_mode === 'probe_centre' && !(settings.probe_radius_mm != null && settings.probe_radius_mm > 0) && (
            <div className="warn-box">Probe radius must be entered and &gt; 0, otherwise the verdict will be NOT_EVALUATED.</div>
          )}
          <label className="check-line">
            <input type="checkbox" checked={settings.surface_confirmed}
              disabled={!settings.point_mode || settings.point_mode === 'unknown'}
              onChange={(e) => s('surface_confirmed', e.target.checked)} />
            I confirm the point mode{settings.point_mode === 'probe_centre' ? ' and probe radius' : ''} for this file
          </label>
          {settings.point_mode && settings.point_mode !== 'unknown' && !settings.surface_confirmed && (
            <div className="warn-box">Point mode not confirmed yet: the verdict will be NOT_EVALUATED (no PASS/FAIL) until this box is checked.</div>
          )}
          <div className="form-grid">
            <label>IJK interpretation
              <select value={settings.ijk_meaning} onChange={(e) => s('ijk_meaning', e.target.value)}>
                <option value="surface_normal">surface normal (outward)</option>
                <option value="approach_direction">approach direction (inward)</option>
                <option value="unused">unused</option>
              </select>
            </label>
            <label>Axial translation datum
              <select value={settings.axial_datum_mode} onChange={(e) => s('axial_datum_mode', e.target.value)}>
                <option value="first_section_convention">first section convention (PROVISIONAL)</option>
                <option value="zero">zero axial shift (PROVISIONAL)</option>
                <option value="end_face_datum">explicit end-face datum</option>
              </select>
            </label>
          </div>
          {settings.axial_datum_mode === 'end_face_datum' && (
            <div className="form-grid">
              <label>End-face datum X,Y,Z (mm, comma-separated)
                <input placeholder="0,0,0" onChange={(e) => {
                  const nums = e.target.value.split(',').map((x) => Number(x.trim()))
                  if (nums.length === 3 && nums.every(Number.isFinite)) s('end_face_datum_xyz', nums)
                }} />
              </label>
              <label>End-face nominal z (mm)
                <input type="number" step="0.1" onChange={(e) => s('end_face_nominal_z_mm', Number(e.target.value))} />
              </label>
            </div>
          )}
          <label>Known start angle for roll (optional, deg)
            <input type="number" step="0.1" placeholder="leave blank = roll 0 by convention"
              value={settings.known_start_angle_deg ?? ''}
              onChange={(e) => {
                const v = e.target.value === '' ? null : Number(e.target.value)
                setSettings((prev) => ({
                  ...prev,
                  known_start_angle_deg: v,
                  first_measured_point_is_start: v === null ? false : prev.first_measured_point_is_start,
                }))
              }} />
          </label>
          {settings.known_start_angle_deg != null && (
            <label className="check-line">
              <input type="checkbox" checked={settings.first_measured_point_is_start}
                onChange={(e) => s('first_measured_point_is_start', e.target.checked)} />
              First accepted measured point (in file order) lies at this known start angle — measure roll from it
            </label>
          )}
          <p className="hint">Side-surface points cannot determine translation along Z or rotation about Z. Axial translation follows the selected datum option; roll is measured only when the first measured point is declared at a known start angle, otherwise both are conventions and the result is marked PROVISIONAL.</p>
        </div>

        <div className="card">
          <h3>4. Tolerance &amp; uncertainty</h3>
          <div className="field-group">
            <label className="radio-line"><input type="radio" checked={tolKind === 'iso_h'} onChange={() => setTolKind('iso_h')} />
              <b>ISO 286 shaft class h</b><span>es = 0, ei = -IT</span></label>
            <label className="radio-line"><input type="radio" checked={tolKind === 'custom'} onChange={() => setTolKind('custom')} />
              <b>Custom deviations</b><span>explicit upper / lower in µm</span></label>
          </div>
          {tolKind === 'iso_h' ? (
            <>
              <label>Class
                <select value={grade} onChange={(e) => setGrade(e.target.value)}>
                  {['h5', 'h6', 'h7', 'h8', 'h11'].map((g) => <option key={g} value={g}>{g}</option>)}
                </select>
              </label>
              {isoRange ? (
                <div className="iso-table-box">
                  <div className="small">{isoTable?.standard}</div>
                  <div className="small">Size step: over {isoRange.over_mm} up to {isoRange.up_to_and_including_mm} mm</div>
                  <table className="compact">
                    <thead><tr>{Object.keys(isoRange.IT_um).map((g) => <th key={g}>{g} IT (µm)</th>)}</tr></thead>
                    <tbody><tr>{Object.entries(isoRange.IT_um).map(([g, v]) => <td key={g}>{v}</td>)}</tr></tbody>
                  </table>
                  <div className="small muted">Basis: {isoTable?.basis.formula}</div>
                  <div className="small muted">Citation: {isoTable?.citable_source}</div>
                  <div className="small muted">Range source: {isoRange.source}</div>
                  {isoRange.verified_against_supplied_reference && (
                    <div className="small">Cross-checked against supplied IT5/6/7/8/11 reference values.</div>
                  )}
                </div>
              ) : (
                <div className="error-box">No verified ISO 286 range for D = {setup.nominal_diameter_mm} mm. Range is blocked; use custom limits.</div>
              )}
              <label className="check-line">
                <input type="checkbox" checked={isoVerified} onChange={(e) => setIsoVerified(e.target.checked)} />
                I have verified the ISO 286 IT values shown above
              </label>
            </>
          ) : (
            <div className="form-grid">
              <label>Upper deviation (µm)<input type="number" step="0.1" value={upperUm} onChange={(e) => setUpperUm(Number(e.target.value))} /></label>
              <label>Lower deviation (µm)<input type="number" step="0.1" value={lowerUm} onChange={(e) => setLowerUm(Number(e.target.value))} /></label>
            </div>
          )}
          <div className="form-grid">
            <label>Measurement uncertainty U (µm)<input type="number" step="0.1" min="0" value={uncertaintyUm}
              onChange={(e) => setUncertaintyUm(Number(e.target.value))} /></label>
            <label className="check-line" style={{ alignSelf: 'end' }}>
              <input type="checkbox" checked={includeFitted} onChange={(e) => setIncludeFitted(e.target.checked)} />
              Also include fitted diameter in criterion
            </label>
          </div>
          <p className="hint">Default size criterion: PASS only if every per-section diameter and every available two-point diameter is within limits. Values within U of a limit are INCONCLUSIVE.</p>
          <button className="btn btn-primary btn-large" disabled={busy || !text}
            onClick={() => void runInspection()}>
            {busy ? 'Running inspection...' : 'Run Inspection'}
          </button>
        </div>
      </div>
    </section>
  )
}
