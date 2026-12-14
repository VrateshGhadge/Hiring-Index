import type { ComponentPropsWithoutRef } from 'react'

type GlassPanelProps = ComponentPropsWithoutRef<'section'> & {
  as?: 'section' | 'article' | 'aside' | 'div'
}

export function GlassPanel({ as: Element = 'section', className = '', ...props }: GlassPanelProps) {
  return <Element {...props} className={`glass min-w-0 ${className}`} />
}
