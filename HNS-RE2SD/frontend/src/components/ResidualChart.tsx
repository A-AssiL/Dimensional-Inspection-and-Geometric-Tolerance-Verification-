import type { PointRow } from '../types'

interface Props {
  rows: PointRow[]
  selectedIndex: number | null
  onSelect: (index: number) => void
}

export default function ResidualChart({ rows, selectedIndex, onSelect }: Props) {
  if (!rows.length) return <div className="empty-note">No point residuals available.</div>
  const vals = rows.map((r) => r.radial_residual_mm)
  const maxAbs = Math.max(vals.reduce((m, v) => Math.max(m, Math.abs(v)), 0), 0.001) * 1.15
  const W = 900
  const H = 180
  const left = 55
  const right = 20
  const top = 20
  const bottom = 32
  const y0 = top + (H - top - bottom) / 2
  const half = (H - top - bottom) / 2
  const step = (W - left - right) / rows.length

  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Radial residuals chart">
      <rect x="0" y="0" width={W} height={H} fill="#ffffff" />
      <line x1={left} x2={W - right} y1={y0} y2={y0} stroke="#5c7284" />
      <text x={left - 6} y={top + 8} className="chart-tick" textAnchor="end">+{(maxAbs * 1000).toFixed(1)} µm</text>
      <text x={left - 6} y={y0 + 3} className="chart-tick" textAnchor="end">0</text>
      <text x={left - 6} y={H - bottom} className="chart-tick" textAnchor="end">-{(maxAbs * 1000).toFixed(1)} µm</text>
      {rows.map((r, i) => {
        const x = left + i * step
        const h = (r.radial_residual_mm / maxAbs) * half
        const sel = selectedIndex === i
        return (
          <g key={i} onClick={() => onSelect(i)} style={{ cursor: 'pointer' }}>
            <title>{`${r.raw_id ?? '#' + (i + 1)} (${r.assigned_section ?? '-'}): ${(r.radial_residual_mm * 1000).toFixed(3)} µm`}</title>
            <rect x={x} y={h >= 0 ? y0 - h : y0} width={Math.max(step - 1.5, 2)} height={Math.max(Math.abs(h), 1)}
                  fill={r.flagged_outlier ? '#b3261e' : h >= 0 ? '#c25e3b' : '#2f74b5'}
                  stroke={sel ? '#111' : 'none'} strokeWidth={sel ? 1.5 : 0} />
          </g>
        )
      })}
      <text x={left} y={H - 8} className="chart-label">Radial residual e_r = r_measured - R_fit (µm), by point index in imported order</text>
    </svg>
  )
}
