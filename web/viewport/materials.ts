import * as T from 'three'
import type { Style } from '../shared/types'

export type MaterialCategory = 'metal' | 'polymer' | 'glass' | 'elastomer' | 'composite' | 'ceramic'

export type MaterialPreset = {
  id: string
  name: string
  category: MaterialCategory
  color: string
  metalness: number
  roughness: number
  clearcoat: number
  opacity: number
  ior: number
  density: number
}

export const DEFAULT_MATERIAL_ID = 'aluminum'

export const MATERIAL_PRESET_LIST: readonly MaterialPreset[] = [
  {
    id: 'steel',
    name: '碳钢',
    category: 'metal',
    color: '#8c96a3',
    metalness: 0.88,
    roughness: 0.34,
    clearcoat: 0.0,
    opacity: 1.0,
    ior: 1.5,
    density: 7.85,
  },
  {
    id: 'stainless_steel',
    name: '不锈钢',
    category: 'metal',
    color: '#b8c2cc',
    metalness: 0.94,
    roughness: 0.22,
    clearcoat: 0.0,
    opacity: 1.0,
    ior: 1.5,
    density: 7.93,
  },
  {
    id: 'aluminum',
    name: '铝合金',
    category: 'metal',
    color: '#cbd5e1',
    metalness: 0.9,
    roughness: 0.28,
    clearcoat: 0.0,
    opacity: 1.0,
    ior: 1.5,
    density: 2.7,
  },
  {
    id: 'brass',
    name: '黄铜',
    category: 'metal',
    color: '#d4a84f',
    metalness: 0.92,
    roughness: 0.24,
    clearcoat: 0.0,
    opacity: 1.0,
    ior: 1.5,
    density: 8.5,
  },
  {
    id: 'copper',
    name: '紫铜',
    category: 'metal',
    color: '#c87551',
    metalness: 0.92,
    roughness: 0.25,
    clearcoat: 0.0,
    opacity: 1.0,
    ior: 1.5,
    density: 8.96,
  },
  {
    id: 'titanium',
    name: '钛合金',
    category: 'metal',
    color: '#9ca3af',
    metalness: 0.86,
    roughness: 0.36,
    clearcoat: 0.0,
    opacity: 1.0,
    ior: 1.5,
    density: 4.51,
  },
  {
    id: 'cast_iron',
    name: '铸铁',
    category: 'metal',
    color: '#525866',
    metalness: 0.72,
    roughness: 0.56,
    clearcoat: 0.0,
    opacity: 1.0,
    ior: 1.5,
    density: 7.2,
  },
  {
    id: 'abs',
    name: 'ABS 工程塑料',
    category: 'polymer',
    color: '#e2e8f0',
    metalness: 0.0,
    roughness: 0.52,
    clearcoat: 0.15,
    opacity: 1.0,
    ior: 1.54,
    density: 1.05,
  },
  {
    id: 'nylon',
    name: '尼龙 PA6',
    category: 'polymer',
    color: '#d6d3c9',
    metalness: 0.0,
    roughness: 0.58,
    clearcoat: 0.05,
    opacity: 1.0,
    ior: 1.53,
    density: 1.14,
  },
  {
    id: 'pom',
    name: '赛钢 POM',
    category: 'polymer',
    color: '#f1f5f9',
    metalness: 0.0,
    roughness: 0.44,
    clearcoat: 0.2,
    opacity: 1.0,
    ior: 1.48,
    density: 1.41,
  },
  {
    id: 'acrylic',
    name: '亚克力 PMMA',
    category: 'glass',
    color: '#bae6fd',
    metalness: 0.0,
    roughness: 0.08,
    clearcoat: 0.85,
    opacity: 0.45,
    ior: 1.49,
    density: 1.18,
  },
  {
    id: 'rubber',
    name: '橡胶',
    category: 'elastomer',
    color: '#2b303a',
    metalness: 0.0,
    roughness: 0.86,
    clearcoat: 0.0,
    opacity: 1.0,
    ior: 1.52,
    density: 1.2,
  },
  {
    id: 'carbon_fiber',
    name: '碳纤维复合材料',
    category: 'composite',
    color: '#333942',
    metalness: 0.18,
    roughness: 0.4,
    clearcoat: 0.35,
    opacity: 1.0,
    ior: 1.55,
    density: 1.55,
  },
  {
    id: 'ceramic',
    name: '工业陶瓷',
    category: 'ceramic',
    color: '#f8fafc',
    metalness: 0.0,
    roughness: 0.18,
    clearcoat: 0.75,
    opacity: 1.0,
    ior: 1.65,
    density: 3.9,
  },
]

export const MATERIAL_PRESETS: Record<string, MaterialPreset> = Object.fromEntries(
  MATERIAL_PRESET_LIST.map((preset) => [preset.id, preset]),
)

export function resolveMaterialPreset(id?: string | null): MaterialPreset {
  if (id && id in MATERIAL_PRESETS) return MATERIAL_PRESETS[id]
  return MATERIAL_PRESETS[DEFAULT_MATERIAL_ID]
}

export type ApplyMaterialOptions = {
  color?: string
  envIntensity?: number
  style?: Style
  isRef?: boolean
  ghost?: boolean
  active?: boolean
  highlightColor?: number
}

export function applyPresetToThreeMaterial(
  mat: T.MeshPhysicalMaterial,
  preset: MaterialPreset,
  options: ApplyMaterialOptions = {},
): T.MeshPhysicalMaterial {
  const {
    color,
    envIntensity = 1,
    style = 'edges',
    isRef = false,
    ghost = false,
    active = false,
    highlightColor = 0xf59e0b,
  } = options

  mat.color.set(isRef ? '#3b82f6' : color || preset.color)
  if (active) mat.color.lerp(new T.Color(highlightColor), 0.78)

  mat.metalness = preset.metalness
  mat.roughness = preset.roughness
  mat.clearcoat = preset.clearcoat
  mat.clearcoatRoughness = preset.clearcoat > 0 ? Math.max(0.05, preset.roughness * 0.45) : 0.1
  mat.ior = preset.ior
  mat.envMapIntensity = envIntensity * (preset.metalness > 0.5 ? 1.12 : 0.88)

  const wasTransparent = mat.transparent
  if (style === 'wire') {
    mat.transparent = true
    mat.opacity = 0
  } else if (isRef) {
    mat.transparent = true
    mat.opacity = active ? 0.42 : 0.2
  } else if (ghost) {
    mat.transparent = true
    mat.opacity = active ? 0.5 : 0.22
  } else {
    mat.transparent = preset.opacity < 1
    mat.opacity = preset.opacity
  }
  mat.depthWrite = !mat.transparent
  if (wasTransparent !== mat.transparent) mat.needsUpdate = true
  return mat
}
