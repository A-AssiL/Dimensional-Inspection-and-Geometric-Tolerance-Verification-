import type { Verdict } from '../types'

interface Props {
  verdict: Verdict
  nominalDiameter: number
}

export default function ToleranceChart({ verdict, nominalDiameter }: Props) {
  const limits = verdict.limits
  if (!limits || verdict.checked_values.length === 0) {
    return <div className="empty-note">No tolerance band chart: tolerance evaluation not issued.</div>
  }
  const values = verdict.checked_values.map((c) => c.value_mm)
  const U = verdict.uncertainty_um / 1000
  const lo = limits.lower_mm
  const hi = limits.upper_mm
  const minV = Math.min(lo - U, ...values)
  const maxV = Math.max(hi + U, ...values)
  const pad = Math.max((maxV - minV) * 0.15, 0.0005)
  const x0 = minV - pad
  const x1 = maxV + pad
  const W = 900
  const H = 210
  const left = 70
  const right = 40
  const top = 30
  const bottom = 55
  const plotW = W - left - right
  const scale = (v: number) => left + ((v - x0) / (x1 - x0)) * plotW
  const ticks = Array.from({ length: 7 }, (_, i) => x0 + (i / 6) * (x1 - x0))

  const rows = verdict.checked_values
  const rowHeight = Math.min(18, 120 / Math.max(rows.length, 1))

  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Tolerance band chart">
      <rect x="0" y="0" width={W} height={H} fill="#ffffff" />
      <text x={left} y={18} className="chart-title">Tolerance band &amp; checked diameters (mm)</text>
      {/* accepted band */}
      <rect x={scale(lo)} y={top} width={Math.max(scale(hi) - scale(lo), 1)} height={H - top - bottom}
            fill="#dff3e8" stroke="#4b9b72" strokeWidth="1" />
      {/* guard bands */}
      {U > 0 && (
        <>
          <rect x={scale(lo - U)} y={top} width={scale(lo) - scale(lo - U)} height={H - top - bottom}
                fill="#ffe9b3" opacity="0.8" />
          <rect x={scale(hi)} y={top} width={scale(hi + U) - scale(hi)} height={H - top - bottom}
                fill="#ffe9b3" opacity="0.8" />
        </>
      )}
      {/* limits and nominal */}
      <line x1={scale(lo)} x2={scale(lo)} y1={top - 5} y2={H - bottom} stroke="#1f6b45" strokeDasharray="4 3" />
      <line x1={scale(hi)} x2={scale(hi)} y1={top - 5} y2={H - bottom} stroke="#1f6b45" strokeDasharray="4 3" />
      <line x1={scale(nominalDiameter)} x2={scale(nominalDiameter)} y1={top} y2={H - bottom}
            stroke="#4a657a" strokeWidth="1" strokeDasharray="2 4" />
      <text x={scale(lo)} y={top - 8} className="chart-label" textAnchor="middle">Lower {lo.toFixed(4)}</text>
      <text x={scale(hi)} y={top - 8} className="chart-label" textAnchor="middle">Upper {hi.toFixed(4)}</text>
      {ticks.map((t, i) => (
        <g key={i}>
          <line x1={scale(t)} x2={scale(t)} y1={H - bottom} y2={H - bottom + 5} stroke="#5c7284" />
          <text x={scale(t)} y={H - bottom + 18} className="chart-tick" textAnchor="middle">{t.toFixed(4)}</text>
          <text x={scale(t)} y={H - bottom + 32} className="chart-tick" textAnchor="middle">
            {((t - nominalDiameter) * 1000).toFixed(1)} µm
          </text>
        </g>
      ))}
      {/* measured values */}
      {rows.map((c, i) => {
        const y = top + 8 + i * rowHeight
        const color = c.outside_beyond_uncertainty ? '#c62828'
          : c.within_uncertainty_of_limit ? '#d48b00' : '#2a7d50'
        return (
          <g key={`${c.category}-${i}`}>
            <title>{`${c.name}: ${c.value_mm.toFixed(6)} mm (margin ${(c.margin_to_nearest_limit_mm * 1000).toFixed(3)} µm)`}</title>
            <line x1={scale(c.value_mm)} x2={scale(c.value_mm)} y1={y - 3} y2={y + 3} stroke={color} strokeWidth="1.5" />
            {c.category === 'section_diameter'
              ? <rect x={scale(c.value_mm) - 3} y={y - 3} width="6" height="6" fill={color} stroke="#fff" strokeWidth="0.8" />
              : <circle cx={scale(c.value_mm)} cy={y} r="3.4" fill={color} stroke="#fff" strokeWidth="0.8" />}
          </g>
        )
      })}
      <text x={left} y={H - 5} className="chart-label">■ per-section diameter   ● two-point diameter   ▨ accepted band   ▨ U guard band</text>
    </svg>
  )
}
