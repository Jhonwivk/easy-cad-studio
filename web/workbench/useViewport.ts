// Attach one renderer to the host. Hot-swap revisions within a project without losing user view state.
import { useRef, useEffect, useState, useCallback } from 'react'
import { Viewport } from '../viewport/viewport'
import type { Hit, Part } from '../shared/types'
import type { SessionControl, Model } from '../design/session'

function appearanceSignature(parts: Part[] | undefined): string {
  if (!parts?.length) return ''
  return parts.map((p) => `${p.key}:${p.color}:${p.material ?? ''}`).join('|')
}

export function useViewport({
  model,
  target,
  state,
  select,
  explode,
  setError,
  setPerspective,
  setLoading,
  setModel,
  reset,
  preserveUpdate,
}: {
  model: Model
  target: Model | null | undefined
  state: SessionControl['state']
  select: (hit: Hit | null, extend?: boolean) => void
  explode: number
  setError: (v: string) => void
  setPerspective: (v: boolean) => void
  setLoading: (v: boolean) => void
  setModel: (v: Model) => void
  reset: (model: Model, sameProject: boolean) => void
  preserveUpdate: (model: Model) => void
}) {
  const host = useRef<HTMLDivElement>(null)
  const view = useRef<Viewport | null>(null)
  const loadedProject = useRef('')
  const [meshVersion, setMeshVersion] = useState(0)
  const getMesh = useCallback((key: string) => view.current?.bodies.get(key)?.data, [])
  const handler = useRef(select)
  handler.current = select

  useEffect(() => {
    if (!host.current) return
    try {
      const scene = (view.current = new Viewport(
        host.current,
        (...args) => handler.current(...args),
        setError,
        () => setPerspective(!!view.current?.nav.perspective),
      ))
      return () => {
        scene.dispose()
        view.current = null
      }
    } catch {
      setLoading(false)
      setError('三维视图启动失败，请检查 WebGL 2 支持')
    }
  }, [])

  const targetAppearance = appearanceSignature(target?.parts)

  useEffect(() => {
    const scene = view.current
    if (!scene || !target || !state) return
    let cancelled = false
    const sameProject = loadedProject.current === state.active
    const append = sameProject && target.id === model.id && !!target.id
    const keysMatch =
      append &&
      target.parts.length === model.parts.length &&
      target.parts.every((p, i) => model.parts[i]?.key === p.key)
    if (keysMatch) {
      if (targetAppearance !== appearanceSignature(model.parts)) {
        scene.syncPartAppearances(target.parts)
      }
      setModel(target)
      setLoading(false)
      return
    }
    if (!state.job && !sameProject) setLoading(true)
    const knownComparisonIds = [state.before?.id, state.stable?.id, state.model.id].filter(Boolean) as string[]
    const hasBaseline = Boolean(state.project.current)
    const sameCamera =
      sameProject &&
      !!model.id &&
      model.parts.length > 0 &&
      !explode &&
      (hasBaseline || (model.complete && target.complete && knownComparisonIds.includes(model.id)))
    const preserveDisplay = sameProject && !!model.id && model.parts.length > 0

    void scene.load(target.id, target, sameProject && !!model.id, sameCamera, preserveDisplay).then((ok) => {
      if (cancelled) return
      setLoading(false)
      if (!ok) return
      loadedProject.current = state.active
      setMeshVersion((v) => v + 1)
      setModel(target)
      if (!sameProject || !model.id) reset(target, sameProject)
      else preserveUpdate(target)
    })
    return () => {
      cancelled = true
    }
  }, [state?.active, target?.id, target?.name, target?.parts.length, target?.complete, targetAppearance])

  return { host, view, loadedProject, meshVersion, getMesh }
}
