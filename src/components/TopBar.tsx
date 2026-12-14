import type { ReactNode } from 'react'

type TopBarProps = {
  homeHref?: string
  children?: ReactNode
  action?: ReactNode
}

export function ScoutMark() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" fill="currentColor" aria-hidden="true" className="shrink-0 text-accent">
      {Array.from({ length: 8 }, (_, i) => (
        <rect key={i} x={(i % 3) * 6.5} y={Math.floor(i / 3) * 6.5} width="5" height="5" rx="1" opacity={i % 2 ? 0.45 : 1} />
      ))}
    </svg>
  )
}

export function TopBar({ children, action, homeHref = '/' }: TopBarProps) {
  return (
    <header className="scout-topbar">
      <a href={homeHref} className="inline-flex w-fit items-center gap-2.5 rounded-sm text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-4">
        <ScoutMark /> Talent Market Scout
      </a>
      {children && <div className="topbar-center">{children}</div>}
      {action && <div className="topbar-action">{action}</div>}
    </header>
  )
}
