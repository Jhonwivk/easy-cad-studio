import type { ReactNode } from 'react'

const KIND_TITLES: Record<string, string> = {
  rigid: '固定副',
  revolute: '转动副',
  slider: '移动副',
  cylindrical: '圆柱副',
  ball: '球面副',
  planar: '平面副',
  fixed: '固定基准',
  coaxial: '同轴',
  coincident: '重合',
  parallel: '平行',
  perpendicular: '垂直',
  distance: '距离',
}

function renderGeometry(kind: string): ReactNode {
  switch (kind) {
    case 'rigid':
      return (
        <>
          <rect x="2.2" y="4.5" width="4.6" height="7" rx="0.8" />
          <rect x="9.2" y="4.5" width="4.6" height="7" rx="0.8" />
          <path d="M5 6.5h6M5 9.5h6M8 2.8v10.4" />
        </>
      )
    case 'revolute':
      return (
        <>
          <circle cx="8" cy="8.5" r="2.2" />
          <line x1="1.8" y1="8.5" x2="5.8" y2="8.5" />
          <line x1="10.2" y1="8.5" x2="14.2" y2="8.5" />
          <path d="M4.6 4.1A5.1 5.1 0 0 1 12.1 5" />
          <path d="M10.2 5.2l2.1-.1-.2-2.1" />
        </>
      )
    case 'slider':
      return (
        <>
          <line x1="2" y1="12.6" x2="14" y2="12.6" />
          <rect x="4.8" y="6.8" width="6.4" height="4" rx="0.8" />
          <path d="M2.8 3.8h10.4M4.6 2.2L2.8 3.8l1.8 1.6M11.4 2.2l1.8 1.6-1.8 1.6" />
        </>
      )
    case 'cylindrical':
      return (
        <>
          <rect x="4.8" y="4.6" width="6.4" height="6.8" rx="1" />
          <line x1="1.5" y1="8" x2="4.8" y2="8" />
          <line x1="11.2" y1="8" x2="14.5" y2="8" />
          <path d="M4.5 2.4h7M9.8 1.3l1.7 1.1-1.7 1.1" />
          <path d="M5.2 13.4a4.2 4.2 0 0 0 5.6 0" />
        </>
      )
    case 'ball':
      return (
        <>
          <circle cx="8" cy="6.8" r="2.9" />
          <path d="M3.1 7.6a5 5 0 0 0 9.8 0" />
          <line x1="4" y1="13.4" x2="12" y2="13.4" />
          <path d="M5.2 2.9a4.6 4.6 0 0 1 5.6 0" />
        </>
      )
    case 'planar':
      return (
        <>
          <polygon points="4.2,4.8 13.6,4.8 11.8,11.6 2.4,11.6" />
          <path d="M6.4 8.2h4.2M9.2 6.9l1.4 1.3-1.4 1.3" />
          <path d="M7.9 6.3l-.9 3.8" />
        </>
      )
    case 'fixed':
      return (
        <>
          <line x1="2.4" y1="5.6" x2="13.6" y2="5.6" />
          <path d="M8 2.4v3.2M4 5.6l-1.8 4.2M6.8 5.6L5 9.8M9.6 5.6l-1.8 4.2M12.4 5.6l-1.8 4.2" />
        </>
      )
    case 'coaxial':
      return (
        <>
          <line x1="1.5" y1="8" x2="14.5" y2="8" strokeDasharray="2 1.5" />
          <circle cx="5.4" cy="8" r="2.6" />
          <circle cx="10.6" cy="8" r="2.6" />
        </>
      )
    case 'coincident':
      return (
        <>
          <rect x="2.8" y="4.2" width="3.8" height="7.6" rx="0.6" />
          <rect x="9.4" y="4.2" width="3.8" height="7.6" rx="0.6" />
          <line x1="8" y1="2.2" x2="8" y2="13.8" />
        </>
      )
    case 'parallel':
      return (
        <>
          <line x1="3.4" y1="12.6" x2="8.4" y2="3.4" />
          <line x1="7.6" y1="12.6" x2="12.6" y2="3.4" />
        </>
      )
    case 'perpendicular':
      return (
        <>
          <line x1="2.8" y1="12.6" x2="13.2" y2="12.6" />
          <line x1="8" y1="2.8" x2="8" y2="12.6" />
          <path d="M8 9.4h3.2v3.2" />
        </>
      )
    case 'distance':
      return (
        <>
          <line x1="2.8" y1="3" x2="2.8" y2="13" />
          <line x1="13.2" y1="3" x2="13.2" y2="13" />
          <path d="M4.2 8h7.6M5.8 6.2L4 8l1.8 1.8M10.2 6.2L12 8l-1.8 1.8" />
        </>
      )
    default:
      return (
        <>
          <circle cx="8" cy="8" r="4.2" />
          <circle cx="8" cy="8" r="1.2" />
        </>
      )
  }
}

export function JointIcon({
  kind,
  className,
  title,
}: {
  kind: string
  className?: string
  title?: string
}) {
  const label = title || KIND_TITLES[kind] || kind
  return (
    <svg
      data-joint-icon={kind}
      className={('joint-icon ' + (className || '')).trim()}
      viewBox="0 0 16 16"
      width="14"
      height="14"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      role="img"
      aria-label={label}
    >
      <title>{label}</title>
      {renderGeometry(kind)}
    </svg>
  )
}
