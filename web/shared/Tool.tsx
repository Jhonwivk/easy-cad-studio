import type { ReactNode } from 'react'
import { Tooltip } from 'radix-ui'

export function Tool({
  title,
  shortcut,
  active,
  disabled,
  className = '',
  onClick,
  children,
}: {
  title: string
  shortcut?: string
  active?: boolean
  disabled?: boolean
  className?: string
  onClick: () => void
  children: ReactNode
}) {
  const button = (
    <button
      type="button"
      disabled={disabled}
      aria-label={title}
      aria-pressed={active}
      className={('tool ' + (active ? 'on ' : '') + className).trim()}
      onClick={onClick}
    >
      {children}
    </button>
  )

  return (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>{button}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content className="cad-tooltip" sideOffset={7}>
          <span>{title}</span>
          {shortcut && <kbd>{shortcut}</kbd>}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  )
}
