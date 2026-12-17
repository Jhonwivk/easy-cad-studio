/** Adapted from EasyCAD's SegmentedPill, ViewCubeOverlay and EasyCadCubeMark (Apache-2.0).
 * Studio uses local CSS, Chinese controls and an OCCT Z-up camera. */
import type { Orientation } from './types'
import { orientationNames } from './types'
import { Compass, Focus, Undo2 } from 'lucide-react'
import { type ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

export interface SegmentedPillOption<T extends string> {
  value: T
  label: ReactNode
  icon?: ReactNode
  title?: string
  disabled?: boolean
  badge?: ReactNode
}

export interface SegmentedPillProps<T extends string> {
  options: ReadonlyArray<SegmentedPillOption<T>>
  value: T
  onChange: (next: T) => void

  fullWidth?: boolean
  roleMode?: 'group' | 'tablist'
  ariaLabel?: string
  className?: string
}

interface PillIndicatorRect {
  x: number
  width: number
  ready: boolean
}

export function SegmentedPill<T extends string>({
  options,
  value,
  onChange,

  fullWidth = false,
  roleMode = 'group',
  ariaLabel,
  className = '',
}: SegmentedPillProps<T>) {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const buttonRefs = useRef<Map<T, HTMLButtonElement | null>>(new Map())
  const [indicator, setIndicator] = useState<PillIndicatorRect>({
    x: 0,
    width: 0,
    ready: false,
  })

  const measureActive = useCallback(() => {
    const container = containerRef.current
    const activeBtn = buttonRefs.current.get(value)
    if (!container || !activeBtn) return

    const x = activeBtn.offsetLeft
    const width = activeBtn.offsetWidth
    setIndicator((prev) => {
      if (prev.ready && Math.abs(prev.x - x) < 0.5 && Math.abs(prev.width - width) < 0.5) {
        return prev
      }
      return { x, width, ready: true }
    })
  }, [value])

  useLayoutEffect(() => {
    measureActive()
  }, [measureActive, options.length, fullWidth])

  useEffect(() => {
    const container = containerRef.current
    if (!container || typeof ResizeObserver === 'undefined') return

    const observer = new ResizeObserver(() => {
      measureActive()
    })
    observer.observe(container)
    for (const opt of options) {
      const btn = buttonRefs.current.get(opt.value)
      if (btn) observer.observe(btn)
    }

    let cancelled = false
    if (typeof document !== 'undefined' && document.fonts?.ready) {
      void document.fonts.ready.then(() => {
        if (!cancelled) measureActive()
      })
    }

    return () => {
      cancelled = true
      observer.disconnect()
    }
  }, [measureActive, options])

  return (
    <div ref={containerRef} role={roleMode} aria-label={ariaLabel} className={'seg ' + className}>
      <div
        className="indicator"
        aria-hidden="true"
        style={{
          transform: 'translateX(' + indicator.x + 'px)',
          width: indicator.width,
          opacity: indicator.ready ? 1 : 0,
        }}
      />
      {options.map((opt) => (
        <button
          key={opt.value}
          ref={(el) => {
            buttonRefs.current.set(opt.value, el)
          }}
          type="button"
          disabled={opt.disabled}
          title={opt.title ?? (typeof opt.label === 'string' ? opt.label : undefined)}
          aria-label={typeof opt.label === 'string' ? opt.label : opt.title}
          aria-pressed={opt.value === value}
          onClick={() => onChange(opt.value)}
        >
          {opt.icon}
          <span>{opt.label}</span>
          {opt.badge}
        </button>
      ))}
    </div>
  )
}
const HALF = 26
const CUBE_FACES: Array<{
  preset: Orientation
  label: string
  transform: string
}> = [
  { preset: 'front', label: 'FRONT', transform: `translateZ(${HALF}px)` },
  { preset: 'back', label: 'BACK', transform: `rotateY(180deg) translateZ(${HALF}px)` },
  { preset: 'right', label: 'RIGHT', transform: `rotateY(90deg) translateZ(${HALF}px)` },
  { preset: 'left', label: 'LEFT', transform: `rotateY(-90deg) translateZ(${HALF}px)` },
  { preset: 'top', label: 'TOP', transform: `rotateX(90deg) translateZ(${HALF}px)` },
  { preset: 'bottom', label: 'BTM', transform: `rotateX(-90deg) translateZ(${HALF}px)` },
]

export function ViewCubeOverlay({ go, back }: { go: (view: Orientation | 'fit') => void; back: () => void }) {
  return (
    <div className="view-cube">
      <button className="previous" title="上一视图" aria-label="上一视图" onClick={back}>
        <Undo2 />
      </button>
      <div className="cube-stage">
        <div data-cube="">
          {CUBE_FACES.map((face) => (
            <button
              key={face.preset}
              title={'转到' + orientationNames[face.preset]}
              onClick={() => go(face.preset)}
              style={{ transform: face.transform }}
            >
              {face.label}
            </button>
          ))}
        </div>
      </div>
      <div className="cube-actions">
        <button title="等轴测 (End)" onClick={() => go('iso')}>
          <Compass /> ISO
        </button>
        <button title="适应窗口 (F)" onClick={() => go('fit')}>
          <Focus /> Fit
        </button>
      </div>
    </div>
  )
}
export function EasyCadCubeMark() {
  const size = 18,
    sw = 1.55
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {/* Outer isometric B-rep prism */}
      <path
        d="M4.2 7.5L12 3L19.8 7.5V16.5L12 21L4.2 16.5V7.5Z"
        fill="#38BDF8"
        fillOpacity={0.18}
        stroke="currentColor"
        strokeOpacity={0.92}
        strokeWidth={sw}
      />
      {/* Top chamfered datum plane */}
      <path d="M12 3L19.8 7.5L12 12L4.2 7.5L12 3Z" fill="#7DD3FC" fillOpacity={0.42} />
      {/* Front axis edges */}
      <path d="M4.2 7.5L12 12L19.8 7.5M12 12V21" stroke="#7DD3FC" strokeWidth={Math.max(1.25, sw - 0.1)} />
      {/* Nested machined parametric core */}
      <path
        d="M12 7.8L15.7 9.95V14.25L12 16.4L8.3 14.25V9.95L12 7.8Z"
        fill="#0A0F18"
        stroke="#E0F2FE"
        strokeWidth={Math.max(1.15, sw - 0.2)}
      />
      <path
        d="M8.3 9.95L12 12.1L15.7 9.95M12 12.1V16.4"
        stroke="#7DD3FC"
        strokeWidth={Math.max(1.05, sw - 0.35)}
      />
      <circle cx="12" cy="12.1" r="1.25" fill="#FFFFFF" />
    </svg>
  )
}
