import { useState } from 'react'
import { api } from '../api'
import type { InspectionRecord, ToleranceSpec } from '../types'

interface Props {
  record: InspectionRecord
  onUpdated: () => void
  onBackResults: () => void
}

export default function HistoryScreen({ record, onUpdated, onBackResults }: Props) {
  const [kind, setKind] = useState<'iso_h' | 'custom'>('iso_h')
  const [grade, setGrade] = useState('h7')
  const [isoVerified, setIsoVerified] = useState(false)
  const [upperUm, setUpperUm] = useState(0)
  const [lowerUm, setLowerUm] = useState(-25)
  const [uncertaintyUm, setUncertaintyUm] = useState(0)
  const [includeFitted, setIncludeFitted] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)

  const reevaluate = async () => {
    setBusy(true); setError(null); setMessage(null)
    const tolerance: ToleranceSpec = kind === 'iso_h'
      ? { kind: 'iso_h', grade, iso_table_verified: isoVerified, uncertainty_um: uncertaintyUm, include_fitted_diameter: includeFitted }
      : { kind: 'custom', upper_deviation_um: upperUm, lower_deviation_um: lowerUm, uncertainty_um: uncertaintyUm, include_fitted_diameter: includeFitted }
    try {
      const r = await api.reevaluate(record.id, tolerance)
      setMessage(`New evaluation #${r.sequence} created: ${r.verdict}. Previous evaluations and original file are unchanged.`)
      onUpdated()
    } catch (e) { setError(String(e)) }
    finally { setBusy(false) }
  }

  return (
    <section>
      <div className="page-header">
        <div>
          <h2>Re-evaluation History &amp; PDF</h2>
          <p className="subtitle">Every evaluation is stored as a new immutable record; original tolerance and imported data never change</p>
        </div>
        <div className="header-actions">
          <button className="btn" onClick={onBackResults}>&larr; Back to Results</button>
          <a className="btn btn-primary" href={api.pdfUrl(record.id)}>Download current PDF</a>
        </div>
      </div>
      {error && <div className="error-box">{error}</div>}
      {message && <div className="ok-box">{message}</div>}
      {record.evaluations.length > 1 && (
        <div className="card">
          <h3>Original and alternative evaluations — side by side</h3>
          <p className="hint">Evaluation #1 is the original; later evaluations are immutable re-evaluations of the exact same imported raw coordinates (SHA-256 unchanged).</p>
          <div className="table-wrap">
            <table className="compact">
              <thead><tr>
                <th>Comparison item</th>
                {record.evaluations.map((e) => <th key={e.id}>Evaluation #{e.sequence} ({e.id})</th>)}
              </tr></thead>
              <tbody>
                {(() => {
                  const counts = (eid: string) => {
                    const cv = record.evaluations.find((e) => e.id === eid)?.result.verdict.checked_values ?? []
                    return `${cv.filter((c) => c.status === 'PASS').length} / ${cv.filter((c) => c.status === 'FAIL').length} / ${cv.filter((c) => c.status === 'INCONCLUSIVE').length}`
                  }
                  const rows: [string, (e: typeof record.evaluations[number]) => string][] = [
                    ['Tolerance', (e) => e.tolerance.kind === 'iso_h'
                      ? `ISO ${e.tolerance.grade} (verified=${e.tolerance.iso_table_verified ? 'yes' : 'no'})`
                      : `Custom ${e.tolerance.lower_deviation_um}/${e.tolerance.upper_deviation_um} µm`],
                    ['Limits (mm)', (e) => e.result.verdict.limits
                      ? `${e.result.verdict.limits.lower_mm.toFixed(4)} – ${e.result.verdict.limits.upper_mm.toFixed(4)}`
                      : 'not issued'],
                    ['Uncertainty U (µm)', (e) => String(e.tolerance.uncertainty_um ?? 0)],
                    ['Overall verdict', (e) => e.verdict + (e.provisional ? ' (PROVISIONAL)' : '')],
                    ['PASS / FAIL / INCONCLUSIVE diameters', (e) => counts(e.id)],
                    ['Worst margin (µm)', (e) => e.result.verdict.checked_values.length
                      ? Math.min(...e.result.verdict.checked_values.map((c) => c.margin_to_nearest_limit_mm * 1000)).toFixed(3)
                      : 'n/a'],
                    ['First causing diameter', (e) => e.result.verdict.causing_values[0]?.name ?? 'none'],
                    ['Verdict reason', (e) => e.verdict_reason],
                    ['Raw SHA-256', (e) => e.result.input.sha256],
                    ['Created (UTC)', (e) => e.created_at],
                  ]
                  return rows.map(([label, fn], i) => (
                    <tr key={i}><td><b>{label}</b></td>
                      {record.evaluations.map((e) => <td key={e.id} className="small">{fn(e)}</td>)}
                    </tr>
                  ))
                })()}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <div className="grid-2">
        <div className="card">
          <h3>Evaluation history ({record.evaluations.length})</h3>
          <div className="table-wrap">
            <table className="compact">
              <thead><tr><th>#</th><th>Tolerance</th><th>Verdict</th><th>Provisional</th><th>Created</th><th>PDF</th></tr></thead>
              <tbody>{record.evaluations.map((e) => {
                const label = e.tolerance.kind === 'iso_h'
                  ? `ISO ${e.tolerance.grade} (U=${e.tolerance.uncertainty_um} µm)`
                  : `Custom ${e.tolerance.lower_deviation_um}/${e.tolerance.upper_deviation_um} µm (U=${e.tolerance.uncertainty_um} µm)`
                return (
                  <tr key={e.id}>
                    <td>{e.sequence}</td>
                    <td>{label}</td>
                    <td><span className={`badge badge-${e.verdict.toLowerCase()}`}>{e.verdict}</span></td>
                    <td>{e.provisional ? 'YES' : 'NO'}</td>
                    <td className="mono small">{e.created_at}</td>
                    <td><a className="btn btn-sm" href={api.pdfUrl(record.id, e.id)}>PDF #{e.sequence}</a></td>
                  </tr>
                )
              })}</tbody>
            </table>
          </div>
          <h4>Verdict reasons</h4>
          <ul className="small">{record.evaluations.map((e) => (
            <li key={e.id}><b>#{e.sequence} ({e.verdict}):</b> {e.verdict_reason}</li>
          ))}</ul>
        </div>

        <div className="card">
          <h3>Create a new re-evaluation</h3>
          <div className="field-group">
            <label className="radio-line"><input type="radio" checked={kind === 'iso_h'} onChange={() => setKind('iso_h')} />
              <b>ISO 286 h class</b></label>
            <label className="radio-line"><input type="radio" checked={kind === 'custom'} onChange={() => setKind('custom')} />
              <b>Custom deviations</b></label>
          </div>
          {kind === 'iso_h' ? (
            <>
              <label>Class
                <select value={grade} onChange={(e) => setGrade(e.target.value)}>
                  {['h5', 'h6', 'h7', 'h8', 'h11'].map((g) => <option key={g} value={g}>{g}</option>)}
                </select>
              </label>
              <label className="check-line">
                <input type="checkbox" checked={isoVerified} onChange={(e) => setIsoVerified(e.target.checked)} />
                I have verified the ISO 286 IT values in the data file
              </label>
            </>
          ) : (
            <div className="form-grid">
              <label>Upper deviation (µm)<input type="number" value={upperUm} onChange={(e) => setUpperUm(Number(e.target.value))} /></label>
              <label>Lower deviation (µm)<input type="number" value={lowerUm} onChange={(e) => setLowerUm(Number(e.target.value))} /></label>
            </div>
          )}
          <label>Measurement uncertainty U (µm)<input type="number" step="0.1" min="0" value={uncertaintyUm}
            onChange={(e) => setUncertaintyUm(Number(e.target.value))} /></label>
          <label className="check-line">
            <input type="checkbox" checked={includeFitted} onChange={(e) => setIncludeFitted(e.target.checked)} />
            Include fitted diameter in size criterion
          </label>
          <button className="btn btn-primary btn-large" disabled={busy} onClick={() => void reevaluate()}>
            {busy ? 'Re-evaluating...' : 'Create New Evaluation'}
          </button>
          <p className="hint">Input file SHA-256: <span className="mono">{record.sha256}</span></p>
        </div>
      </div>
    </section>
  )
}
