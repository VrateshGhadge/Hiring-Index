const levels = { low: 1, medium: 2, high: 3 } as const
export type Confidence = keyof typeof levels

export function ConfidenceMeter({ level }: { level: Confidence }) {
  return (
    <span role="img" aria-label={`${level} confidence`} className="inline-flex flex-col gap-1.5">
      <span aria-hidden="true" className="flex gap-[3px]">
        {[1, 2, 3].map(segment => (
          <span key={segment} className={`h-2 w-[22px] rounded-[2px] ${segment <= levels[level] ? 'bg-accent' : 'border-[1.5px] border-accent/55'}`} />
        ))}
      </span>
      <span aria-hidden="true" className="font-mono text-xs font-medium tracking-widest uppercase">{level}</span>
    </span>
  )
}
