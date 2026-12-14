import { useEffect, useState } from 'react'
import { PixelBar } from '../components/PixelBar'
import { StepList } from '../components/StepList'
import { GlassPanel } from '../components/GlassPanel'
import { useAction } from '../api/useAction'
import type { RunView } from '../api/runState'
import { Screen, ScopeChips, Status } from './Shared'

const stages = ['Understand','Plan','Fetch','Dedupe','Analyse','Report']
const titles = ['Understanding your request','Creating a search plan','Fetching job postings','Removing duplicates','Analysing market data','Generating the report']
const stamp=(milliseconds:number)=>{
  const seconds=Math.max(0,Math.floor(milliseconds/1000))
  return `${String(Math.floor(seconds/60)).padStart(2,'0')}:${String(seconds%60).padStart(2,'0')}`
}
export function Progress({view,reconnecting,stop}:{view:RunView;reconnecting:boolean;stop:()=>Promise<void>}) {
  const {run,observedAt,feed,broadening}=view
  const [clock,setClock]=useState(Date.now)
  const {submit,pending,error}=useAction()
  useEffect(()=>{
    const id=window.setInterval(()=>setClock(Date.now()),250)
    return ()=>clearInterval(id)
  },[])
  const elapsed=stamp(run.elapsed_ms+Math.max(0,clock-observedAt))
  const stage=run.step_index-1
  const [first,...rest]=(titles[stage]??titles[0]!).split(' ')
  return <Screen name="progress" center={<Status active>Researching · {elapsed}</Status>}><main className="progress-body">
    <div className="enter"><ScopeChips tokens={run.tokens}/></div>
    <GlassPanel className="progress-summary enter"><div className="split"><div><p className="eyebrow">Step {run.step_index} of 6</p><h1>{first} <em>{rest.join(' ')}</em></h1></div><div className="percentage"><span className="meta">{elapsed} elapsed</span> {run.percent}<small>%</small></div></div>
    <PixelBar variant="progress" label="Research progress" value={run.percent}/><div className="stage-names">{stages.map((name,i)=><span key={name} aria-current={stage===i?'step':undefined}>{name}</span>)}</div></GlassPanel>
    <div className="progress-columns"><GlassPanel className="steps-panel enter"><StepList steps={run.steps.map((step,i)=>({id:step.step,title:titles[i]??step.step,detail:step.detail,status:step.status==='todo'?'pending':step.status}))}/></GlassPanel>
    <div className="activity enter">{broadening&&<aside className="broaden"><span aria-hidden="true">✦</span><div><h2>Broadening the search <small>attempt {broadening.attempt} of {broadening.of}</small></h2><p>{broadening.reason}</p><div className="tokens">{broadening.added.map((item,i)=><small key={i}>+ {item}</small>)}</div></div></aside>}
    <GlassPanel className="feed"><h2 className="eyebrow"><i className="dot pulse"/>Live activity</h2><ul aria-live="polite">{feed.map((event,i)=><li key={event.seq} style={{opacity:1-i*.12}}><time dateTime={event.ts}>{i===0?'now':stamp(Date.parse(event.ts)-Date.parse(run.started_at))}</time><span>{event.text}{i===0&&<i className="cursor"/>}</span></li>)}</ul></GlassPanel></div></div>
    <div className="split"><button className="glass pill lift" disabled={pending} onClick={()=>void submit(stop)}>▫ Stop run</button>{run.synthetic && <small>Synthetic fixture data</small>}</div>
    {reconnecting && <p role="status" className="body-note">Reconnecting…</p>}
    {error && <p role="alert" className="body-note">{error}</p>}
  </main></Screen>
}
