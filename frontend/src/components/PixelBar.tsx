type PixelBarProps = {
  label: string
  value: number
  max?: number
  variant?: 'metric' | 'progress'
}

const glyphs = 'SXt$%#tSX$tS%Xt$SXt#tS$X%tSXt$%#tSX$'
const segments = 36

export function progressCells(fraction: number) {
  if (!Number.isFinite(fraction)) return 0
  if (fraction >= 1) return segments
  return Math.min(segments - 1, Math.round(Math.max(0, fraction) * segments))
}

export function PixelBar({ label, value, max = 100, variant = 'metric' }: PixelBarProps) {
  const limit = Number.isFinite(max) && max > 0 ? max : 100
  const current = Number.isFinite(value) ? Math.min(limit, Math.max(0, value)) : 0
  const fraction = current / limit
  const accessibility = { 'aria-label': label, 'aria-valuemin': 0, 'aria-valuemax': limit, 'aria-valuenow': current }

  if (variant === 'metric') {
    return (
      <div role="meter" {...accessibility} className="pixel-track">
        <div className="h-full bg-accent" style={{ width: `${fraction * 100}%` }} />
      </div>
    )
  }

  const filled = progressCells(fraction)
  return (
    <div role="progressbar" {...accessibility} className="grid grid-flow-col auto-cols-fr gap-px sm:gap-[3px]">
      {Array.from({ length: segments }, (_, i) => (
        <span key={i} aria-hidden="true" style={{animationDelay: i < filled ? `${i * 110}ms` : undefined}} className={`progress-tile ${i < filled ? 'pixel-filled bg-accent/85 text-white' : i === filled ? 'pixel-current bg-white/95 text-accent' : 'bg-white/30 text-ink-muted'}`}>
          {i <= filled ? glyphs[i % glyphs.length] : '·'}
        </span>
      ))}
    </div>
  )
}
