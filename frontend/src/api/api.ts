import type { Brief, ClarifyAnswers, ClarifyQuestion, ParsedRequest, RecapToken, RunEvent, StepUpdate } from './schema'

export type RunStatus = 'running' | 'needs_input' | 'completed' | 'insufficient_data' | 'failed' | 'cancelled'
export type TerminalEvent = Extract<RunEvent, { type: 'run.completed' | 'run.insufficient_data' | 'run.failed' | 'run.cancelled' }>
export type RunStep = Pick<StepUpdate, 'step' | 'status' | 'detail'>
export type RunSnapshot = {
  run_id: string
  status: RunStatus
  started_at: string
  tokens: RecapToken[]
  steps: RunStep[]
  percent: number
  step_index: number
  elapsed_ms: number
  questions: ClarifyQuestion[]
  parsed_so_far: ParsedRequest | null
  original_text: string
  brief_id: string | null
  synthetic: boolean
  llm_calls: number
  terminal_event: TerminalEvent | null
}
export type HistoryEntry = { id: string; title: string; meta: string; created_at: string; synthetic: boolean }

const base = (import.meta.env.VITE_API_BASE_URL?.trim() || '').replace(/\/+$/, '')
const url = (path: string) => base + '/api' + path
const runPath = (id: string) => `/runs/${encodeURIComponent(id)}`
const briefPath = (id: string) => `/briefs/${encodeURIComponent(id)}`

export class ApiError extends Error {
  constructor(message: string, readonly code: string, readonly recoverable: boolean) {
    super(message)
    this.name = 'ApiError'
  }
}

export function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : 'Could not reach Scout. Check your connection and try again.'
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url(path), options)
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    if (body && typeof body === 'object' && 'code' in body && typeof body.code === 'string'
      && 'message' in body && typeof body.message === 'string') {
      throw new ApiError(body.message, body.code, 'recoverable' in body && body.recoverable === true)
    }
    throw new ApiError('Scout could not complete the request. Try again.', 'request_failed', true)
  }
  return response.json() as Promise<T>
}

const post = <T>(path: string, body?: object) => request<T>(path, {
  method: 'POST',
  ...(body && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
})
type RunAction = { run_id: string; status: RunStatus }

export const api = {
  start: (text: string) => post<{ run_id: string }>('/runs', { request_text: text }),
  snapshot: (id: string, signal?: AbortSignal) => request<RunSnapshot>(runPath(id), { signal }),
  events: (id: string) => new EventSource(url(runPath(id) + '/events')),
  resume: (id: string, answers: ClarifyAnswers) => post<RunAction>(runPath(id) + '/resume', answers),
  stop: (id: string) => post<RunAction>(runPath(id) + '/stop'),
  history: (signal?: AbortSignal) => request<HistoryEntry[]>('/history?limit=10', { signal }),
  brief: (id: string, signal?: AbortSignal) => request<Brief>(briefPath(id), { signal }),
  exportUrl: (id: string, format: 'json' | 'md') => url(briefPath(id) + '/export.' + format),
}
