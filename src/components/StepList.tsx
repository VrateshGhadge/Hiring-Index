export type ResearchStep = {
  id: string
  title: string
  detail: string
  status: 'done' | 'active' | 'pending' | 'paused'
}

const markers = {
  done: 'bg-accent text-white',
  active: 'step-active border-2 border-accent bg-white/90',
  paused: 'border-2 border-accent bg-white/90',
  pending: 'border-[1.5px] border-dashed border-ink/50',
}

export function StepList({ steps }: { steps: readonly ResearchStep[] }) {
  return (
    <ol aria-label="Research steps" className="divide-y divide-white/55">
      {steps.map(({ id, title, detail, status }) => (
        <li key={id} aria-current={status === 'active' || status === 'paused' ? 'step' : undefined}
          className="flex items-start gap-4 py-4">
          <span aria-hidden="true" className={`mt-0.5 grid size-6 shrink-0 place-items-center rounded-[7px] text-[13px] font-semibold ${markers[status]}`}>
            {status === 'done' && '✓'}
            {status === 'paused' && 'Ⅱ'}
          </span>
          <div className="min-w-0">
            <span className={`text-[17px] leading-tight ${status === 'pending' ? 'text-ink-muted' : status === 'done' ? 'font-medium' : 'font-semibold'}`}>
              {title}<span className="sr-only">, {status}</span>
            </span>
            <p className="mt-1 font-mono text-[12.5px] leading-normal text-ink-secondary">{detail}</p>
          </div>
        </li>
      ))}
    </ol>
  )
}
