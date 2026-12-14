export type HistogramBin = { from: number; to: number; count: number }

type PixelHistogramProps = {
  label: string
  bins: readonly HistogramBin[]
  formatValue: (value: number) => string
  ticks: readonly number[]
  middleRange?: readonly [number, number]
  median?: number
}

export function PixelHistogram({ label, bins, formatValue, ticks, middleRange, median }: PixelHistogramProps) {
  const first = bins[0]
  const last = bins.at(-1)
  if (!first || !last || last.to <= first.from) {
    return <p className="font-mono text-sm text-ink-muted">No distribution data available.</p>
  }

  const start = first.from
  const end = last.to
  const position = (value: number) => ((value - start) / (end - start)) * 100
  const peak = Math.max(1, ...bins.map(bin => bin.count))
  // Keep individual postings visible in small samples and group pixels for larger counts.
  const perPixel = Math.max(1, Math.ceil(peak / 20))
  const middleStart = middleRange && Math.max(0, position(middleRange[0]))
  const middleEnd = middleRange && Math.min(100, position(middleRange[1]))
  const hasMedian = median !== undefined && median >= start && median <= end

  return (
    <figure aria-label={label}>
      <div aria-hidden="true" className="relative pt-8">
        <div className="relative h-[190px] sm:h-[250px]">
          {middleStart !== undefined && middleEnd !== undefined && middleEnd > middleStart && (
            <div className="absolute inset-y-0 rounded-xl bg-white/40"
              style={{ left: `${middleStart}%`, width: `${middleEnd - middleStart}%` }} />
          )}
          {bins.map(bin => {
            const midpoint = (bin.from + bin.to) / 2
            const inside = middleRange && midpoint >= middleRange[0] && midpoint <= middleRange[1]
            return (
              <div key={bin.from} title={`${formatValue(bin.from)}–${formatValue(bin.to)} · ${bin.count} postings`}
                className="absolute bottom-0 px-[1px] sm:px-[3px]"
                style={{ left: `${position(bin.from)}%`, width: `${position(bin.to) - position(bin.from)}%`, height: `${bin.count / peak * 100}%` }}>
                <div className={`histogram-column ${inside || !middleRange ? 'bg-accent' : 'bg-accent/40'}`}
                  style={{ maskSize: `100% ${100 * perPixel / Math.max(1, bin.count)}%` }} />
              </div>
            )
          })}
          {hasMedian && (
            <div className="pointer-events-none absolute -top-7 bottom-0 border-l-2 border-dashed border-accent"
              style={{ left: `${position(median)}%` }}>
              <span className={`absolute -top-1 whitespace-nowrap font-mono text-xs font-medium ${position(median) > 65 ? 'right-2' : 'left-2'}`}>
                Median {formatValue(median)}
              </span>
            </div>
          )}
        </div>
        <div className="relative mt-2 h-7 border-t border-ink/25">
          {ticks.filter(tick => tick >= start && tick <= end).map(tick => (
            <span key={tick} className="absolute top-1.5 font-mono text-[11px] text-ink-secondary sm:text-xs"
              style={{ left: `${position(tick)}%`, transform: `translateX(${tick === start ? 0 : tick === end ? -100 : -50}%)` }}>
              {formatValue(tick)}
            </span>
          ))}
        </div>
      </div>
      <figcaption className="sr-only">
        {label}. {hasMedian && `Median ${formatValue(median)}. `}
        {middleRange && `Middle 50% from ${formatValue(middleRange[0])} to ${formatValue(middleRange[1])}.`}
      </figcaption>
      <table className="sr-only">
        <caption>Postings by range</caption>
        <thead><tr><th scope="col">Range</th><th scope="col">Postings</th></tr></thead>
        <tbody>{bins.map(bin => <tr key={bin.from}><th scope="row">{formatValue(bin.from)}–{formatValue(bin.to)}</th><td>{bin.count}</td></tr>)}</tbody>
      </table>
    </figure>
  )
}
