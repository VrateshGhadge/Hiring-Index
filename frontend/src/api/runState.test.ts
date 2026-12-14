import { expect, test } from 'vitest'
import type { RunSnapshot } from './api'
import { applyRunEvent, hydrateRun } from './runState'

const initial:RunSnapshot={
  run_id:'same',status:'running',started_at:'2026-12-14T12:00:00Z',tokens:[],steps:[],
  percent:25,step_index:3,elapsed_ms:4000,questions:[],parsed_so_far:null,
  original_text:'Engineer, Texas',brief_id:null,synthetic:true,llm_calls:2,terminal_event:null,
}
const base={run_id:'same',ts:initial.started_at}
test('understands pause, resume and terminal state on the same run',()=>{
  const started=hydrateRun(null, initial, 1000)
  const paused=hydrateRun(started,{...initial,status:'needs_input'},2000)
  expect(paused.run.status).toBe('needs_input')
  const resumed=hydrateRun(paused,{...initial,status:'running'},3000)
  expect(resumed.run.status).toBe('running')
  const completed=applyRunEvent(resumed,{...base,seq:12,type:'run.completed',brief_id:'saved'},4000)
  expect(completed.run.status).toBe('completed')
  expect(completed.run.brief_id).toBe('saved')
  expect(hydrateRun(completed,initial,5000)).toBe(completed)
})
test('replays activity once, preserves progress, and ignores events from other runs',()=>{
  const view=hydrateRun(null, initial, 1000)
  const feed={...base,seq:6,type:'feed',text:'Search page processed',t:'now'} as const
  const withFeed=applyRunEvent(view,feed,2000)
  expect(applyRunEvent(withFeed,feed,2500)).toBe(withFeed)
  expect(applyRunEvent(withFeed,{...feed,seq:7,run_id:'another'},2500)).toBe(withFeed)
  const update=applyRunEvent(withFeed,{...base,seq:7,type:'progress',percent:5,elapsed_ms:100,step_index:1},3000)
  expect(update.run.percent).toBe(25)
  expect(update.run.elapsed_ms).toBe(4000)
  expect(update.feed).toEqual([feed])
})
