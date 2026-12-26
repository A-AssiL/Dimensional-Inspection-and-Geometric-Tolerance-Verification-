import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import type { InspectionResult, PointRow } from '../types'

interface Props {
  result: InspectionResult
  selectedIndex: number | null
  onSelectPoint: (index: number) => void
}

function residualColor(res: number, maxAbs: number): THREE.Color {
  const t = Math.max(-1, Math.min(1, res / Math.max(maxAbs, 0.0005)))
  if (t < 0) return new THREE.Color('#2a7dff').lerp(new THREE.Color('#26a36b'), 1 + t)
  return new THREE.Color('#26a36b').lerp(new THREE.Color('#d93829'), t)
}

export default function CylinderView({ result, selectedIndex, onSelectPoint }: Props) {
  const hostRef = useRef<HTMLDivElement | null>(null)
  const stateRef = useRef<{
    scene: THREE.Scene
    camera: THREE.PerspectiveCamera
    renderer: THREE.WebGLRenderer
    controls: OrbitControls
    measured: THREE.Points
    basePositions: Float32Array
    colors: Float32Array
    nominalGroup: THREE.Group
    fittedGroup: THREE.Group
    marker: THREE.Mesh
    raycaster: THREE.Raycaster
  } | null>(null)
  const [magnification, setMagnification] = useState(50)
  const [showNominal, setShowNominal] = useState(true)
  const [showFitted, setShowFitted] = useState(true)
  const [showMeasured, setShowMeasured] = useState(true)
  const [showSurface, setShowSurface] = useState(true)
  const [webglError, setWebglError] = useState<string | null>(null)

  const rows: PointRow[] = result.deviations.point_rows
  const D = Number(result.setup.nominal_diameter_mm)
  const L = Number(result.setup.length_mm)
  const R = D / 2
  const fittedR = result.deviations.fitted_diameter_mm / 2

  useEffect(() => {
    const host = hostRef.current
    if (!host) return
    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false })
    } catch (e) {
      setWebglError(`WebGL unavailable: ${String(e)}`)
      return
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.setSize(host.clientWidth || 640, host.clientHeight || 520)
    renderer.setClearColor('#0e1c28')
    host.innerHTML = ''
    host.appendChild(renderer.domElement)

    const scene = new THREE.Scene()
    scene.add(new THREE.AmbientLight(0xffffff, 0.75))
    const dir = new THREE.DirectionalLight(0xffffff, 0.7)
    dir.position.set(80, 120, 140)
    scene.add(dir)

    const camera = new THREE.PerspectiveCamera(42, (host.clientWidth || 640) / (host.clientHeight || 520), 0.1, 2000)
    camera.position.set(115, -125, 75)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.target.set(0, 0, L / 2)
    controls.enableDamping = true
    controls.update()

    // Reference axes (part frame)
    const axisLen = Math.max(D, L) * 0.85
    const axes: [THREE.Vector3, THREE.Vector3, number][] = [
      [new THREE.Vector3(0, 0, 0), new THREE.Vector3(axisLen, 0, 0), 0xd95f5f],
      [new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, axisLen, 0), 0x57b877],
      [new THREE.Vector3(0, 0, -15), new THREE.Vector3(0, 0, L + 15), 0x5aa2e6],
    ]
    axes.forEach(([a, b, col]) => {
      scene.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]),
        new THREE.LineBasicMaterial({ color: col })))
    })

    // Nominal geometry
    const nominalGroup = new THREE.Group()
    const nominalMat = new THREE.MeshBasicMaterial({ color: 0x5aa2e6, transparent: true, opacity: 0.08, side: THREE.DoubleSide })
    const nominalMesh = new THREE.Mesh(new THREE.CylinderGeometry(R, R, L, 72, 1, true), nominalMat)
    nominalMesh.position.z = L / 2
    nominalMesh.rotation.x = Math.PI / 2 // CylinderGeometry axis is Y; rotate to Z
    nominalGroup.add(nominalMesh)
    const nominalWire = new THREE.LineBasicMaterial({ color: 0x6bb4f2, transparent: true, opacity: 0.75 })
    const nominalPts = result.nominal_points
    const secNames = [...new Set(nominalPts.map((p) => p.section))]
    secNames.forEach((sec) => {
      const secPts = nominalPts.filter((p) => p.section === sec)
        .sort((a, b) => a.theta_deg - b.theta_deg)
      const verts = secPts.map((p) => new THREE.Vector3(p.x, p.y, p.z))
      if (verts.length) {
        nominalGroup.add(new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(verts), nominalWire))
      }
    })
    for (let k = 0; k < 8; k++) {
      const th = (2 * Math.PI * k) / 8
      nominalGroup.add(new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([
          new THREE.Vector3(R * Math.cos(th), R * Math.sin(th), 0),
          new THREE.Vector3(R * Math.cos(th), R * Math.sin(th), L),
        ]), new THREE.LineBasicMaterial({ color: 0x416b8c, transparent: true, opacity: 0.45 })))
    }
    scene.add(nominalGroup)

    // Fitted geometry (part frame: fitted axis is +Z through origin)
    const fittedGroup = new THREE.Group()
    const fitMesh = new THREE.Mesh(
      new THREE.CylinderGeometry(fittedR, fittedR, L, 72, 1, true),
      new THREE.MeshBasicMaterial({ color: 0x3ec98a, transparent: true, opacity: 0.11, side: THREE.DoubleSide, depthWrite: false }),
    )
    fitMesh.position.z = L / 2
    fitMesh.rotation.x = Math.PI / 2
    fittedGroup.add(fitMesh)
    const fitRingMat = new THREE.LineBasicMaterial({ color: 0x3ec98a, transparent: true, opacity: 0.8 })
    for (const z of [0, L / 2, L]) {
      const verts = Array.from({ length: 73 }, (_, i) => {
        const th = (2 * Math.PI * i) / 72
        return new THREE.Vector3(fittedR * Math.cos(th), fittedR * Math.sin(th), z)
      })
      fittedGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(verts), fitRingMat))
    }
    scene.add(fittedGroup)

    // Measured points
    const basePositions = new Float32Array(rows.length * 3)
    const positions = new Float32Array(rows.length * 3)
    const colors = new Float32Array(rows.length * 3)
    const maxAbs = Math.max(...rows.map((r) => Math.abs(r.radial_residual_mm)), 0.0005)
    rows.forEach((r, i) => {
      basePositions[3 * i] = r.part_x_mm
      basePositions[3 * i + 1] = r.part_y_mm
      basePositions[3 * i + 2] = r.part_z_mm
      positions[3 * i] = r.part_x_mm
      positions[3 * i + 1] = r.part_y_mm
      positions[3 * i + 2] = r.part_z_mm
      const c = residualColor(r.radial_residual_mm, maxAbs)
      colors[3 * i] = c.r
      colors[3 * i + 1] = c.g
      colors[3 * i + 2] = c.b
    })
    const geom = new THREE.BufferGeometry()
    geom.setAttribute('position', new THREE.BufferAttribute(positions, 3))
    geom.setAttribute('color', new THREE.BufferAttribute(colors, 3))
    const measured = new THREE.Points(geom, new THREE.PointsMaterial({
      size: 1.35, vertexColors: true, sizeAttenuation: true,
    }))
    scene.add(measured)

    const marker = new THREE.Mesh(
      new THREE.SphereGeometry(1.0, 16, 12),
      new THREE.MeshBasicMaterial({ color: 0xffd400 }),
    )
    marker.visible = false
    scene.add(marker)

    const raycaster = new THREE.Raycaster()
    raycaster.params.Points.threshold = 1.4

    renderer.domElement.addEventListener('pointerdown', (event) => {
      const rect = renderer.domElement.getBoundingClientRect()
      const mouse = new THREE.Vector2(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        -((event.clientY - rect.top) / rect.height) * 2 + 1,
      )
      raycaster.setFromCamera(mouse, camera)
      const hits = raycaster.intersectObject(measured)
      if (hits.length && hits[0].index !== undefined) onSelectPoint(hits[0].index)
    })

    const ro = new ResizeObserver(() => {
      const w = host.clientWidth || 640
      const h = host.clientHeight || 520
      camera.aspect = w / h
      camera.updateProjectionMatrix()
      renderer.setSize(w, h)
    })
    ro.observe(host)

    let anim = 0
    const animate = () => {
      anim = requestAnimationFrame(animate)
      controls.update()
      renderer.render(scene, camera)
    }
    animate()

    stateRef.current = {
      scene, camera, renderer, controls, measured, basePositions, colors,
      nominalGroup, fittedGroup, marker, raycaster,
    }
    return () => {
      cancelAnimationFrame(anim)
      ro.disconnect()
      controls.dispose()
      renderer.dispose()
      stateRef.current = null
    }
  }, [result])

  // Apply magnification, visibility and selection changes without rebuilding scene.
  useEffect(() => {
    const st = stateRef.current
    if (!st) return
    const attr = st.measured.geometry.getAttribute('position') as THREE.BufferAttribute
    const arr = attr.array as Float32Array
    for (let i = 0; i < rows.length; i++) {
      const bx = st.basePositions[3 * i]
      const by = st.basePositions[3 * i + 1]
      const norm = Math.hypot(bx, by) || 1
      const disp = magnification * rows[i].radial_residual_mm
      arr[3 * i] = bx + (bx / norm) * disp
      arr[3 * i + 1] = by + (by / norm) * disp
      arr[3 * i + 2] = st.basePositions[3 * i + 2]
    }
    attr.needsUpdate = true
    st.measured.visible = showMeasured
    st.nominalGroup.visible = showNominal
    st.fittedGroup.visible = showFitted
    const surface = st.nominalGroup.children[0] as THREE.Mesh
    if (surface) surface.visible = showSurface
    if (selectedIndex !== null && selectedIndex < rows.length) {
      st.marker.visible = true
      st.marker.position.set(arr[3 * selectedIndex], arr[3 * selectedIndex + 1], arr[3 * selectedIndex + 2])
    } else {
      st.marker.visible = false
    }
  }, [magnification, showNominal, showFitted, showMeasured, showSurface, selectedIndex, rows])

  const resetView = () => {
    const st = stateRef.current
    if (!st) return
    st.camera.position.set(115, -125, 75)
    st.controls.target.set(0, 0, L / 2)
    st.controls.update()
  }

  return (
    <div className="viewer-card">
      <div className="viewer-toolbar">
        <label className="slider-label">
          Error magnification (display only): <b>×{magnification}</b>
          <input type="range" min={1} max={200} step={1} value={magnification}
                 onChange={(e) => setMagnification(Number(e.target.value))} />
        </label>
        <div className="viewer-toggles">
          <label><input type="checkbox" checked={showNominal} onChange={(e) => setShowNominal(e.target.checked)} /> Nominal</label>
          <label><input type="checkbox" checked={showFitted} onChange={(e) => setShowFitted(e.target.checked)} /> Fitted</label>
          <label><input type="checkbox" checked={showMeasured} onChange={(e) => setShowMeasured(e.target.checked)} /> Measured</label>
          <label><input type="checkbox" checked={showSurface} onChange={(e) => setShowSurface(e.target.checked)} /> Nominal surface</label>
          <button className="btn btn-sm" onClick={resetView}>Reset view</button>
        </div>
      </div>
      {webglError ? <div className="error-box">{webglError}</div> :
        <div ref={hostRef} className="viewer-canvas" aria-label="Interactive 3D cylinder view" />}
      <div className="viewer-legend">
        <span><i className="dot" style={{ background: '#6bb4f2' }} /> Nominal cylinder (wireframe)</span>
        <span><i className="dot" style={{ background: '#3ec98a' }} /> Least-squares fitted cylinder</span>
        <span><i className="dot" style={{ background: '#2a7dff' }} /> Negative radial residual</span>
        <span><i className="dot" style={{ background: '#26a36b' }} /> Zero residual</span>
        <span><i className="dot" style={{ background: '#d93829' }} /> Positive radial residual</span>
        <span><i className="dot" style={{ background: '#ffd400' }} /> Selected point</span>
        <span className="legend-note">Drag to orbit &middot; scroll to zoom &middot; click a point to inspect</span>
      </div>
    </div>
  )
}
