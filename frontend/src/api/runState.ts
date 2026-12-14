import type { RunSnapshot, RunStatus } from './api'
import type { Broadening, Feed, RunEvent } from './schema'

export const eventTypes = [
  'run.started', 'recap', 'step.update', 'progress', 'feed', 'broadening', 'interrupt.clarify',
  'run.completed', 'run.insufficient_data', 'run.failed', 'run.cancelled',
] as const satisfies readonly RunEvent['type'][]

export const isTerminal = (status: RunStatus) => status !== 'running' && status !== 'needs_input'

export type RunView = { run: RunSnapshot; seq: number; feed: Feed[]; broadening: Broadening | null; observedAt: number }
export function hydrateRun(previous: RunView | null, run: RunSnapshot, observedAt: number): RunView {
  if (!previous || previous.run.run_id !== run.run_id) {
    return { run, seq: 0, feed: [], broadening: null, observedAt }
  }
  if (isTerminal(previous.run.status)) return previous
  return {
    ...previous,
    run: { ...run, percent: Math.max(previous.run.percent, run.percent) },
    observedAt,
  }
}

export function applyRunEvent(view: RunView, event: RunEvent, observedAt: number): RunView {
  if (view.run.run_id !== event.run_id || event.seq <= view.seq) return view
  const next = { ...view, seq: event.seq }
  if (event.type === 'feed') return { ...next, feed: [event, ...view.feed].slice(0, 6) }
  if (event.type === 'broadening') return { ...next, broadening: event }
  if (isTerminal(view.run.status)) return next
  const run = { ...view.run }
  if (event.type === 'recap') run.tokens = event.tokens
  if (event.type === 'step.update') {
    run.steps = run.steps.map(step => step.step === event.step
      ? { step: event.step, status: event.status, detail: event.detail } : step)
  }
  if (event.type === 'progress' && event.percent >= run.percent) {
    run.percent = event.percent
    run.step_index = event.step_index
    if (event.elapsed_ms >= run.elapsed_ms) {
      run.elapsed_ms = event.elapsed_ms
      next.observedAt = observedAt
    }
  }
  switch (event.type) {
    case 'run.completed': run.brief_id = event.brief_id; run.status = 'completed'; break
    case 'run.insufficient_data': run.status = 'insufficient_data'; break
    case 'run.failed': run.status = 'failed'; break
    case 'run.cancelled': run.status = 'cancelled'; break
  }
  if (isTerminal(run.status)) run.terminal_event = event as RunSnapshot['terminal_event']
  return { ...next, run }
}
