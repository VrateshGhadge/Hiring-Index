import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Chip } from '../components/Chip'
import { GlassPanel } from '../components/GlassPanel'
import type { Scope } from '../mocks/brief'
import { Screen, ScopeChips, Status } from './Shared'
import { ScoutMark } from '../components/TopBar'

export function Clarification({initial}:{initial:Scope}) {
  const [scope,setScope]=useState(initial)
  const navigate=useNavigate()
  const texas=/texas/i.test(initial.prompt)
  const questions: {key:'role'|'location'|'seniority';title:string;options:string[]}[]=[
    {key:'role',title:texas?'Which type of engineer?':'Which role should I research?',options:texas?['Software','Data / ML','Electrical','Mechanical','Civil','Something else']:[initial.role,'Something else'].filter(Boolean)},
    {key:'location',title:texas?'Where in Texas?':'Which location should I focus on?',options:texas?['Austin, TX','Dallas–Fort Worth','Houston','San Antonio','Anywhere in Texas']:[initial.location,'Any location'].filter(Boolean)},
    {key:'seniority',title:'What seniority level?',options:['Entry','Mid-level','Senior','Lead / Staff','Any level']}]
  const resume=()=>navigate('/progress',{state:{scope:{...scope,role:scope.role || initial.role,location:scope.location || initial.location},started:Date.now()}})
  return <Screen name="clarify" center={<Status paused>Paused · waiting for you</Status>}><main className="clarify-body">
    <div className="user-message enter"><span className="eyebrow">You</span><p className="glass">{scope.prompt}</p></div>
    <div className="agent-message enter"><div className="eyebrow"><span className="glass avatar"><ScoutMark/></span>Scout · 3 quick questions</div>
    <h1>{texas?'“Engineer” and “Texas” leave a lot open.':'Let’s narrow down your search. '} <em>Tell me what you can</em> and I’ll take it from there.</h1><ScopeChips scope={scope} short/></div>
    <GlassPanel className="questions enter" aria-label="Clarifying questions">{questions.map(({key,title,options},i)=><fieldset key={key}><legend><span className="meta">0{i+1}</span>{title}</legend><div className="choices">{options.map(o=><Chip key={o} selected={scope[key]===o} onClick={()=>setScope({...scope,[key]:scope[key]===o?'':o})}>{o==='Austin, TX'?'Austin':o}</Chip>)}</div></fieldset>)}</GlassPanel>
    <form className="answer enter" onSubmit={e=>{e.preventDefault();resume()}}><div className="answer-row"><input className="glass" aria-label="Answer in your own words" placeholder="Or answer in your own words, e.g. “backend, Austin, senior”" value={scope.note} onChange={e=>setScope({...scope,note:e.target.value})}/><button className="primary">Resume research ↗</button></div><div className="answer-foot"><span className="meta">{questions.filter(q=>scope[q.key]).length} of 3 answered · anything unanswered gets a sensible default</span><button type="button" className="text-link" onClick={resume}>Skip and use best guesses</button></div></form>
  </main></Screen>
}
