import { useCallback, useEffect, useState } from 'react'
import { api } from './api'
import type { InspectionListItem, InspectionRecord, IsoTable, Setup } from './types'
import InspectionsList from './screens/InspectionsList'
import SetupScreen from './screens/SetupScreen'
import ImportScreen from './screens/ImportScreen'
import ResultsScreen from './screens/ResultsScreen'
import HistoryScreen from './screens/HistoryScreen'

type Page = 'inspections' | 'setup' | 'import' | 'results' | 'history'

const DEFAULT_SETUP: Setup = {
  name: 'HNS-RE2SD Shaft D50x100',
  nominal_diameter_mm: 50,
  length_mm: 100,
  sections: 10,
  points_per_section: 10,
  margin_mm: 5,
  start_angle_deg: 0,
}

export default function App() {
  const [page, setPage] = useState<Page>('inspections')
  const [setup, setSetup] = useState<Setup>(DEFAULT_SETUP)
  const [text, setText] = useState('')
  const [filename, setFilename] = useState('')
  const [isoTable, setIsoTable] = useState<IsoTable | null>(null)
  const [version, setVersion] = useState('')
  const [items, setItems] = useState<InspectionListItem[]>([])
  const [loadingList, setLoadingList] = useState(false)
  const [listError, setListError] = useState<string | null>(null)
  const [active, setActive] = useState<InspectionRecord | null>(null)
  const [activeError, setActiveError] = useState<string | null>(null)

  const refreshList = useCallback(async () => {
    setLoadingList(true); setListError(null)
    try { setItems((await api.listInspections()).inspections) }
    catch (e) { setListError(String(e)) }
    finally { setLoadingList(false) }
  }, [])

  const openInspection = useCallback(async (id: string, target: Page = 'results') => {
    setActiveError(null)
    try {
      const rec = await api.getInspection(id)
      setActive(rec)
      setSetup({
        name: rec.part_name,
        nominal_diameter_mm: rec.nominal_diameter_mm,
        length_mm: rec.length_mm,
        sections: rec.sections,
        points_per_section: rec.points_per_section,
        margin_mm: rec.margin_mm,
        start_angle_deg: rec.start_angle_deg,
      })
      setPage(target)
    } catch (e) { setActiveError(String(e)) }
  }, [])

  useEffect(() => {
    api.health().then((h) => { setIsoTable(h.iso_table); setVersion(h.version) }).catch((e) => setListError(String(e)))
    void refreshList()
  }, [refreshList])

  const nav: { id: Page; label: string; step?: string }[] = [
    { id: 'inspections', label: 'Inspections' },
    { id: 'setup', label: 'Part Setup & Nominal', step: '1' },
    { id: 'import', label: 'Import & Validation', step: '2' },
    { id: 'results', label: 'Results & 3D View', step: '3' },
    { id: 'history', label: 'History & PDF', step: '4' },
  ]

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">HNS</div>
          <div>
            <div className="brand-title">HNS-RE2SD</div>
            <div className="brand-sub">Cylindrical Shaft Inspection</div>
          </div>
        </div>
        <nav>
          {nav.map((n) => (
            <button key={n.id} className={`nav-item ${page === n.id ? 'active' : ''}`}
              disabled={(n.id === 'results' || n.id === 'history') && !active}
              onClick={() => setPage(n.id)}>
              {n.step && <span className="nav-step">{n.step}</span>}
              <span>{n.label}</span>
            </button>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div>v{version || '1.0.0'} &middot; local only</div>
          <div>ISO 286-1 / 286-2 (user-verified)</div>
          <div>mm internal / µm display</div>
        </div>
      </aside>
      <main className="main">
        {listError && <div className="error-box">{listError}</div>}
        {activeError && <div className="error-box">{activeError}</div>}
        {page === 'inspections' && (
          <InspectionsList items={items} loading={loadingList} error={listError}
            onRefresh={() => void refreshList()} onOpen={(id) => void openInspection(id)}
            onNew={() => setPage('setup')} />
        )}
        {page === 'setup' && <SetupScreen setup={setup} onChange={setSetup} onContinue={() => setPage('import')} />}
        {page === 'import' && (
          <ImportScreen setup={setup} isoTable={isoTable} text={text} filename={filename}
            onTextChange={(t, f) => { setText(t); setFilename(f) }}
            onCreated={(id) => void openInspection(id, 'results').then(() => void refreshList())} />
        )}
        {page === 'results' && active && (
          <ResultsScreen record={active} onGoHistory={() => setPage('history')} />
        )}
        {page === 'history' && active && (
          <HistoryScreen record={active} onUpdated={() => void openInspection(active.id, 'history').then(() => void refreshList())}
            onBackResults={() => setPage('results')} />
        )}
      </main>
    </div>
  )
}
