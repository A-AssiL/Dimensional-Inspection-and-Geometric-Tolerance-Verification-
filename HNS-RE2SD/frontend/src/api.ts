import type {
  ImportPreviewData, InspectionListItem, InspectionRecord, IsoTable, Setup, ToleranceSpec, InspectionSettings,
} from './types'

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options?.headers ?? {}) },
  })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const j = await res.json()
      if (j.detail) detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch { /* ignore */ }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

export const api = {
  health: () => request<{ status: string; version: string; iso_table: IsoTable }>('/api/health'),
  isoTable: () => request<IsoTable>('/api/iso-table'),
  nominalPreview: (setup: Setup) =>
    request<{ count: number; points: Record<string, unknown>[]; section_z: number[] }>(
      '/api/nominal/preview', { method: 'POST', body: JSON.stringify({ setup }) }),
  nominalExport: async (setup: Setup, format: 'csv' | 'txt' = 'csv'): Promise<void> => {
    const res = await fetch(`/api/nominal/export?format=${format}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ setup }),
    })
    if (!res.ok) throw new Error(await res.text())
    downloadBlob(await res.blob(), `nominal_points.${format}`)
  },
  importPreview: (filename: string, text: string, expected_radius_mm?: number, section_z?: number[]) =>
    request<ImportPreviewData>('/api/import/preview', {
      method: 'POST', body: JSON.stringify({ filename, text, expected_radius_mm, section_z }),
    }),
  listInspections: () => request<{ inspections: InspectionListItem[] }>('/api/inspections'),
  getInspection: (id: string) => request<InspectionRecord>(`/api/inspections/${id}`),
  createInspection: (payload: {
    setup: Setup; settings: InspectionSettings; tolerance: ToleranceSpec; filename: string; text: string
  }) => request<{ inspection_id: string; evaluation_id: string; verdict: string; provisional: boolean }>(
    '/api/inspections', { method: 'POST', body: JSON.stringify(payload) }),
  reevaluate: (id: string, tolerance: ToleranceSpec) =>
    request<{ inspection_id: string; evaluation_id: string; sequence: number; verdict: string }>(
      `/api/inspections/${id}/reevaluate`, { method: 'POST', body: JSON.stringify({ tolerance }) }),
  pdfUrl: (id: string, evaluationId?: string) =>
    `/api/inspections/${id}/pdf${evaluationId ? `?evaluation_id=${evaluationId}` : ''}`,
  rawUrl: (id: string) => `/api/inspections/${id}/raw`,
  pointsExportUrl: (id: string, format: 'csv' | 'txt' = 'csv') =>
    `/api/inspections/${id}/export/points?format=${format}`,
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
