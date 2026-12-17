// Keep design references and the measurement object list independent.
import { useState } from 'react'
import { identity, type Hit, type Mode, type Part } from '../shared/types'
import { filters } from '../shared/inspect'
import { combinations, filterFor, type Command } from '../measurement/measure'
import type { TreeItem } from '../assembly/tree'
const modeName = (mode: Mode) => filters.find((f) => f.value === mode)?.label

export function useSelection({
  byKey,
  parts,
  hidden,
  setHidden,
  clearLink,
  setNote,
  setMenu,
  setTree,
  setChecksOpen,
}: {
  byKey: Map<string, TreeItem>
  parts: Part[]
  hidden: string[]
  setHidden: (next: string[]) => void
  clearLink: () => void
  setNote: (next: string) => void
  setMenu: (next: string) => void
  setTree: (next: boolean) => void
  setChecksOpen: (next: boolean) => void
}) {
  const [selected, setSelected] = useState<Hit[]>([])
  const [mode, setMode] = useState<Mode>('auto')
  const [multi, setMulti] = useState(false)
  const [measuring, setMeasuring] = useState(false)
  const [command, setCommand] = useState<Command>('free')
  const [preset, setPreset] = useState('任意两对象')
  const [measureMode, setMeasureMode] = useState<Mode>('auto')
  const [refs, setRefs] = useState<Hit[]>([])
  const picks = measuring ? refs : selected,
    filter = measuring ? measureMode : mode
  const setFilter = (f: Mode) => {
    setNote('')
    if (!measuring) {
      setMode(f)
      return
    }
    if (command === 'distance' && preset !== '任意两对象') setPreset('任意两对象')
    if (filterFor[command] !== 'auto' && filterFor[command] !== f) {
      setRefs([])
      setCommand('free')
    }
    setMeasureMode(f)
  }
  function begin(c: Command, next = '任意两对象') {
    setCommand(c)
    setPreset(next)
    setRefs([])
    setMeasureMode(c === 'distance' ? combinations[next][0] : filterFor[c])
    setNote('')
  }
  function changeTool(next: boolean) {
    setChecksOpen(false)
    clearLink()
    setMenu('')
    if (next === measuring) return
    setMeasuring(next)
    begin('free')
    if (innerWidth < 920) setTree(false)
  }
  function drop(i: number) {
    clearLink()
    if (!measuring) setSelected(selected.filter((_, j) => i !== j))
    else {
      if (command === 'distance' && preset !== '任意两对象') {
        if (i === 0) {
          begin(command, preset)
          return
        }
        setMeasureMode(combinations[preset][1])
      }
      setRefs(refs.filter((_, j) => j !== i))
    }
  }
  function clear() {
    clearLink()
    if (measuring) begin(command, preset)
    else setSelected([])
  }
  function select(hit: Hit | null, extend = false) {
    clearLink()
    setMenu('')
    setNote('')
    if (!hit) {
      if (!measuring && !multi && !extend) setSelected([])
      return
    }
    if (measuring && byKey.get(hit.key)?.children.length) {
      setNote('测量时请选择具体零件或几何对象')
      return
    }
    const old = picks.findIndex((p) => identity(hit) === identity(p))
    if (!measuring) {
      setSelected(extend || multi ? (old >= 0 ? picks.filter((_, i) => i !== old) : [...picks, hit]) : [hit])
    } else if (command === 'distance' || command === 'free' || command === 'axis_distance' || command === 'angle') {
      if (
        command === 'distance' &&
        preset !== '任意两对象' &&
        hit.vertex == null &&
        hit.edge == null &&
        hit.face == null &&
        hit.solid == null
      ) {
        setNote('请在模型上选取指定类型的对象')
        return
      }
      if (old >= 0) {
        drop(old)
        return
      }
      const next = refs.length === 2 ? [hit] : [...refs, hit]
      setRefs(next)
      if (command === 'distance' && preset !== '任意两对象')
        setMeasureMode(combinations[preset][next.length % 2])
    } else if (command === 'volume') {
      if (hit.body || parts.find((p) => p.key === hit.key)?.solids === 1) setRefs([hit])
      else {
        setNote('请在模型上选择一个实体')
        return
      }
    } else {
      if ((command === 'area' && !hit.surface) || (command !== 'area' && !hit.curve)) {
        setNote('请在模型上选择' + modeName(filterFor[command]))
        return
      }
      setRefs(old < 0 ? [...refs, hit] : refs.filter((_, j) => j !== old))
    }
    const leaves = byKey.get(hit.key)?.leaves ?? []
    if (leaves.length && leaves.every((key) => hidden.includes(key))) {
      setHidden(hidden.filter((k) => !leaves.includes(k)))
    }
  }

  function reset(sameProject: boolean) {
    setSelected([])
    setMeasuring(false)
    setRefs([])
    if (!sameProject) setMode('auto')
  }
  return {
    selected,
    setSelected,
    refs,
    picks,
    filter,
    setFilter,
    multi,
    setMulti,
    measuring,
    command,
    preset,
    select,
    changeTool,
    clear,
    drop,
    begin,
    reset,
  }
}
