import type { ComponentPropsWithoutRef, ReactNode } from 'react'

type ChoiceProps = ComponentPropsWithoutRef<'button'> & {
  variant?: 'choice'
  selected?: boolean
}

type TokenProps = {
  variant: 'token'
  children: ReactNode
  tone: 'filled' | 'dashed'
}

export function Chip(props: ChoiceProps | TokenProps) {
  if (props.variant === 'token') {
    const color = props.tone === 'filled'
      ? 'border-transparent bg-accent/90 text-white'
      : 'border-dashed border-ink/55 bg-white/30'
    return <span className={`inline-block rounded-lg border px-2.5 py-1 font-mono text-[12.5px] ${color}`}>{props.children}</span>
  }

  const { selected, variant: _variant, className = '', ...button } = props
  const color = selected
    ? 'border-accent bg-accent text-white hover:bg-accent/90'
    : 'border-white/80 bg-white/45 hover:bg-white/75'
  return (
    <button
      type="button" {...button} aria-pressed={selected}
      className={`min-h-11 cursor-pointer rounded-full border px-5 text-[15px] font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-3 focus-visible:outline-accent disabled:cursor-default disabled:opacity-50 ${color} ${className}`}
    />
  )
}
