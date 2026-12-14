import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { PixelBar } from '../components/PixelBar'
import { StepList } from '../components/StepList'
import { GlassPanel } from '../components/GlassPanel'
import type { Scope } from '../mocks/brief'
import { Screen, ScopeChips, Status } from './Shared'

const stages = ['Understand','Plan','Fetch','Dedupe','Analyse','Report']
const titles = ['Understanding your request','Creating a search plan','Fetching job postings','Removing duplicates','Analysing market data','Generating the report']
const stamp=(n:number)=>`00:${String(n).padStart(2,'0')}`
export function Progress({scope, started}:{scope:Scope;started:number}) {
  const navigate=useNavigate()
  const [elapsed,setElapsed]=useState(()=>Math.max(0,Math.floor((Date.now()-started)/1000)))
  useEffect(()=>{
    const id=window.setInterval(()=>setElapsed(Math.max(0,Math.floor((Date.now()-started)/1000))),250)
    return ()=>clearInterval(id)
  },[started])
  useEffect(()=>{if(elapsed>=52)navigate('/brief',{state:{scope},replace:true})},[elapsed,navigate,scope])
  const events=[
    {at:0,stage:0,percent:3,message:`Reading your request: ${scope.prompt}`},
    {at:3,stage:1,percent:12,message:`Understood: ${scope.role} · ${scope.location}`},
    {at:7,stage:2,percent:24,message:`Plan ready: 4 queries, 1 location, ${scope.currency} salaries`},
    {at:14,stage:2,percent:31,message:`Query 1 of 4 “${scope.role}” → 41 postings`},
    {at:19,stage:2,percent:36,message:'Only 41 postings, below the 100 needed. Broadening.'},
    {at:21,stage:2,percent:40,message:`Added 3 related titles and the wider ${scope.location} metro`},
    {at:28,stage:2,percent:44,message:'Fetching page 2 of ~4 · 187 postings so far'},
    {at:40,stage:3,percent:66,message:'438 postings fetched · removing duplicates and off-target roles'},
    {at:44,stage:4,percent:81,message:'Analysing 312 relevant postings · 118 disclose pay'},
    {at:48,stage:5,percent:94,message:'Writing the market brief and checking confidence levels'}]
  const feed=events.filter(e=>e.at<=elapsed).reverse()
  const current=feed[0]!
  const [first,...rest]=titles[current.stage]!.split(' ')
  const details=[`${scope.role} · ${scope.location} · ${scope.currency}`,'4 queries · titles and synonyms',elapsed>=40?'438 postings fetched':elapsed>=28?'187 postings so far · page 2 of ~4':'Reading pages of job postings','Match on title, employer and location','Salary, skills and employers','Insights with confidence levels']
  return <Screen name="progress" center={<Status active>Researching · {stamp(Math.min(52,elapsed))}</Status>}><main className="progress-body">
    <div className="enter"><ScopeChips scope={scope}/></div>
    <GlassPanel className="progress-summary enter"><div className="split"><div><p className="eyebrow">Step {current.stage+1} of 6</p><h1>{first} <em>{rest.join(' ')}</em></h1></div><div className="percentage"><span className="meta">{stamp(Math.min(elapsed,52))} elapsed</span> {current.percent}<small>%</small></div></div>
    <PixelBar variant="progress" label="Research progress" value={current.percent}/><div className="stage-names">{stages.map((s,i)=><span key={s} aria-current={current.stage===i?'step':undefined}>{s}</span>)}</div></GlassPanel>
    <div className="progress-columns"><GlassPanel className="steps-panel enter"><StepList steps={titles.map((title,i)=>({id:stages[i]!,title,detail:details[i]!,status:i<current.stage?'done':i===current.stage?'active':'pending'}))}/></GlassPanel>
    <div className="activity enter">{elapsed>=19&&<aside className="broaden"><span aria-hidden="true">✦</span><div><h2>Broadening the search <small>attempt 2 of 3</small></h2><p>The first pass found only 41 postings, too few for stable salary figures. Widening to nearby areas and related titles.</p><div className="tokens">{[scope.location+' metro',scope.role==='Backend Engineer'?'Backend Developer':scope.role,'Related titles'].map(s=><small key={s}>+ {s}</small>)}</div></div></aside>}
    <GlassPanel className="feed"><h2 className="eyebrow"><i className="dot pulse"/>Live activity</h2><ul aria-live="polite">{feed.slice(0,6).map((e,i)=><li key={e.at} style={{opacity:1-i*.12}}><time>{i===0?'now':stamp(e.at)}</time><span>{e.message}{i===0&&<i className="cursor"/>}</span></li>)}</ul></GlassPanel></div></div>
    <div className="split"><button className="glass pill lift" onClick={()=>navigate('/')}>▫ Stop run</button><button className="text-link" onClick={()=>navigate('/brief',{state:{scope},replace:true})}>Prototype: skip to the finished brief →</button></div>
  </main></Screen>
}
