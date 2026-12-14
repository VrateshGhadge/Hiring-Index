import { useEffect, useRef, useState } from 'react'
import { api, ApiError, errorMessage } from './api'
import { applyRunEvent, eventTypes, hydrateRun, isTerminal, type RunView } from './runState'
import type { RunEvent } from './schema'

export function useRunStream(runId: string) {
  const [view, setView] = useState<RunView | null>(null)
  const [issue, setIssue] = useState<{ message: string; expired: boolean } | null>(null)
  const [reconnecting, setReconnecting] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const refreshCurrent = useRef<() => void>(() => {})

  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    let source: EventSource | undefined
    let current: RunView | null = null
    let refreshVersion = 0
    let retryTimer: number | undefined
    let delay = 500

    const publish = (next: RunView) => {
      current = next
      setView(next)
    }
    function scheduleProbe() {
      if (retryTimer !== undefined || signal.aborted) return
      retryTimer = window.setTimeout(() => {
        retryTimer = undefined
        void refresh(true)
      }, delay)
      delay = Math.min(delay * 2, 8000)
    }
    async function refresh(retry: boolean) {
      const version = ++refreshVersion
      try {
        const run = await api.snapshot(runId, signal)
        if (signal.aborted || version !== refreshVersion) return
        publish(hydrateRun(current, run, Date.now()))
        setIssue(null)
        if (isTerminal(run.status)) {
          source?.close()
          setReconnecting(false)
        } else if (!source || source.readyState === EventSource.CLOSED) connect()
        else if (retry && source.readyState !== EventSource.OPEN) scheduleProbe()
      } catch (error) {
        if (signal.aborted || version !== refreshVersion) return
        const expired = error instanceof ApiError && error.code === 'run_expired'
        if (expired || !current) {
          source?.close()
          setIssue({ message: expired ? 'This run is no longer available.' : errorMessage(error), expired })
        } else {
          setReconnecting(true)
          scheduleProbe()
        }
      }
    }
    function connect() {
      source?.close()
      const connection = api.events(runId)
      source = connection
      const active = () => !signal.aborted && source === connection
      connection.onopen = () => {
        if (!active()) return
        setReconnecting(false)
        window.clearTimeout(retryTimer)
        retryTimer = undefined
        delay = 500
      }
      connection.onerror = () => {
        if (!active() || !current || isTerminal(current.run.status)) return
        // The native connection sends Last-Event-ID on retry. A snapshot probe
        // detects expired runs and can recover a permanently closed connection.
        setReconnecting(true)
        scheduleProbe()
      }
      for (const type of eventTypes) connection.addEventListener(type, (message: MessageEvent<string>) => {
        if (!active() || !current) return
        const event = JSON.parse(message.data) as RunEvent
        if (event.type !== type || event.run_id !== runId || event.seq <= current.seq) return
        publish(applyRunEvent(current, event, Date.now()))
        if (isTerminal(current.run.status)) {
          connection.close()
          window.clearTimeout(retryTimer)
          setReconnecting(false)
        } else if (event.type === 'interrupt.clarify' || event.type === 'recap') {
          // Replay may contain a pause that has already been answered.
          void refresh(false)
        }
      })
    }
    // StrictMode cleans up its rehearsal before the first network request.
    refreshCurrent.current = () => void refresh(false)
    const setup = window.setTimeout(() => void refresh(false), 0)
    return () => {
      refreshCurrent.current = () => {}
      controller.abort()
      window.clearTimeout(setup)
      window.clearTimeout(retryTimer)
      source?.close()
    }
  }, [runId, attempt])

  return {
    view: view?.run.run_id === runId ? view : null,
    issue, reconnecting,
    retry: () => { setIssue(null); setAttempt(value => value + 1) },
    refresh: () => refreshCurrent.current(),
  }
}
