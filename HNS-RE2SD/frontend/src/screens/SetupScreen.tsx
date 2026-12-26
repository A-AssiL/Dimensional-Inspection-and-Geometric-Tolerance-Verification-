import { useEffect, useState } from 'react'
import { api } from '../api'
import type { Setup } from '../types'

interface Props {
  setup: Setup
  onChange: (s: Setup) => void
  onContinue: () => void
}

export default function SetupScreen({ setup, onChange, onContinue }: Props) {
  const [preview, setPreview] = useState<{ count: number; points: Record<string, unknown>[]; section_z: number[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const set = (key: keyof Setup, value: string) => {
    onChange({ ...setup, [key]: key === 'name' ? value : Number(value) })
  }

  const loadPreview = async () => {
    setBusy(true); setError(null)
    try { setPreview(await api.nominalPreview(setup)) }
    catch (e) { setError(String(e)); setPreview(null) }
    finally { setBusy(false) }
  }

  useEffect(() => { void loadPreview() }, [setup.nominal_diameter_mm, setup.length_mm, setup.sections,
    setup.points_per_section, setup.margin_mm, setup.start_angle_deg])

  const exportNominal = async (format: 'csv' | 'txt') => {
    setError(null)
    try { await api.nominalExport(setup, format) }
    catch (e) { setError(String(e)) }
  }

  return (
    <section>
      <div className="page-header">
        <div>
          <h2>Part Setup &amp; Nominal Points</h2>
          <p className="subtitle">Nominal cylinder along +Z, bottom face at z = 0, all lengths in mm</p>
        </div>
        <div className="header-actions">
          <button className="btn" onClick={() => void exportNominal('csv')}>Export nominal CSV</button>
          <button className="btn" onClick={() => void exportNominal('txt')}>Export nominal TXT</button>
          <button className="btn btn-primary" onClick={onContinue}>Continue to Import &rarr;</button>
        </div>
      </div>
      {error && <div className="error-box">{error}</div>}
      <div className="grid-2">
        <div className="card">
          <h3>Geometry &amp; sampling</h3>
          <div className="form-grid">
            <label>Part name<input value={setup.name} onChange={(e) => set('name', e.target.value)} /></label>
            <label>Nominal diameter D (mm)<input type="number" step="0.001" min="0.1" value={setup.nominal_diameter_mm}
              onChange={(e) => set('nominal_diameter_mm', e.target.value)} /></label>
            <label>Length L (mm)<input type="number" step="0.1" min="1" value={setup.length_mm}
              onChange={(e) => set('length_mm', e.target.value)} /></label>
            <label>Sections<input type="number" min="2" max="50" value={setup.sections}
              onChange={(e) => set('sections', e.target.value)} /></label>
            <label>Points per section<input type="number" min="8" max="720" value={setup.points_per_section}
              onChange={(e) => set('points_per_section', e.target.value)} /></label>
            <label>End margin (mm)<input type="number" step="0.1" min="0" value={setup.margin_mm}
              onChange={(e) => set('margin_mm', e.target.value)} /></label>
            <label>Start angle (deg)<input type="number" step="1" value={setup.start_angle_deg}
              onChange={(e) => set('start_angle_deg', e.target.value)} /></label>
          </div>
          <p className="hint">
            Section z positions are equally spaced between margin and L &minus; margin.
            For D = 50, L = 100, 10 sections, margin 5 mm: z = 5, 15, ..., 95 mm;
            angles start at 0&deg; with 36&deg; spacing.
          </p>
          {preview && (
            <div className="kv">
              <div><span>Nominal points</span><b>{preview.count}</b></div>
              <div><span>Section z (mm)</span><b>{preview.section_z.map((z) => z.toFixed(1)).join(', ')}</b></div>
              <div><span>Nominal radius (mm)</span><b>{(setup.nominal_diameter_mm / 2).toFixed(4)}</b></div>
              <div><span>Outward normal</span><b>(cos &theta;, sin &theta;, 0)</b></div>
            </div>
          )}
        </div>
        <div className="card">
          <h3>Nominal point preview {busy ? <span className="muted">(updating...)</span> : ''}</h3>
          <div className="table-wrap small-table">
            <table>
              <thead><tr><th>ID</th><th>Section</th><th>X</th><th>Y</th><th>Z</th><th>I</th><th>J</th><th>K</th></tr></thead>
              <tbody>
                {(preview?.points ?? []).slice(0, 14).map((p, i) => (
                  <tr key={i}>
                    <td className="mono">{String(p.id)}</td><td className="mono">{String(p.section)}</td>
                    {['x', 'y', 'z'].map((k) => <td key={k} className="mono">{Number(p[k]).toFixed(4)}</td>)}
                    {['i', 'j', 'k'].map((k) => <td key={k} className="mono">{Number(p[k]).toFixed(3)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {preview && preview.count > 14 && <p className="hint">Showing 14 of {preview.count} points. Export CSV for the complete file.</p>}
        </div>
      </div>
    </section>
  )
}
