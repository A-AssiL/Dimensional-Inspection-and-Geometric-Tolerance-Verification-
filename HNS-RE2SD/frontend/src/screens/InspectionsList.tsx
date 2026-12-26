import type { InspectionListItem } from '../types'

interface Props {
  items: InspectionListItem[]
  loading: boolean
  error: string | null
  onRefresh: () => void
  onOpen: (id: string) => void
  onNew: () => void
}

export default function InspectionsList({ items, loading, error, onRefresh, onOpen, onNew }: Props) {
  return (
    <section>
      <div className="page-header">
        <div>
          <h2>Inspections</h2>
          <p className="subtitle">Stored inspections and immutable re-evaluation history</p>
        </div>
        <div className="header-actions">
          <button className="btn" onClick={onRefresh}>Refresh</button>
          <button className="btn btn-primary" onClick={onNew}>New inspection</button>
        </div>
      </div>
      {error && <div className="error-box">{error}</div>}
      {loading ? <div className="empty-note">Loading...</div> : items.length === 0 ? (
        <div className="empty-note">
          No inspections yet. Configure a part in <b>Part Setup</b>, then import a CMM file.
          <div style={{ marginTop: 12 }}>
            <button className="btn btn-primary" onClick={onNew}>Go to Part Setup</button>
          </div>
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Inspection ID</th><th>Part</th><th>Verdict</th><th>File</th>
                <th>Nominal D / L</th><th>Evaluations</th><th>Created (UTC)</th><th></th>
              </tr>
            </thead>
            <tbody>
              {items.map((it) => (
                <tr key={it.id}>
                  <td className="mono">{it.id}</td>
                  <td>{it.name}</td>
                  <td><span className={`badge badge-${it.verdict.toLowerCase()}`}>{it.verdict}</span>
                    {!!it.provisional && <span className="badge badge-provisional">PROVISIONAL</span>}</td>
                  <td className="mono">{it.filename}</td>
                  <td>{it.nominal_diameter_mm} / {it.length_mm} mm</td>
                  <td>{it.evaluation_count}</td>
                  <td className="mono small">{it.created_at}</td>
                  <td><button className="btn btn-sm" onClick={() => onOpen(it.id)}>Open</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
