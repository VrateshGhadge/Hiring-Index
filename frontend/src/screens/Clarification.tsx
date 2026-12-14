import { useRef, useState } from 'react'
import { Chip } from '../components/Chip'
import { GlassPanel } from '../components/GlassPanel'
import { ScoutMark } from '../components/TopBar'
import { api, type RunSnapshot } from '../api/api'
import { useAction } from '../api/useAction'
import { Screen, ScopeChips, Status } from './Shared'

export function Clarification({run, reconnecting, refresh, stop}:{run:RunSnapshot;reconnecting:boolean;refresh:()=>void;stop:()=>Promise<void>}) {
  const [answers,setAnswers]=useState<Record<string,string>>({})
  const [freeText,setFreeText]=useState('')
  const {submit,pending,error}=useAction()
  const accepted=useRef(false)
  const selected = run.questions.filter(question=>answers[question.id]?.trim())
  const tokens = run.tokens.map(token => {
    const question=selected.find(question=>question.field===token.key)
    if (!question) return token
    const answer=answers[question.id]!
    return {...token,known:true,label:question.options.find(option=>option.value===answer)?.label ?? answer}
  })
  const resume=(skipped:boolean)=>void submit(async()=>{
    if (accepted.current) return
    try {
      await api.resume(run.run_id,{
        answers:skipped?{}:Object.fromEntries(selected.map(question=>[question.id,answers[question.id]!.trim()])),
        free_text:skipped?null:freeText.trim()||null,skipped,
      })
      accepted.current=true
    } finally {refresh()}
  })
  function answer(id:string,value:string){setAnswers(current=>({...current,[id]:value}))}
  return <Screen name="clarify" center={<Status paused>Paused · waiting for you</Status>}><main className="clarify-body">
    <div className="user-message enter"><span className="eyebrow">You</span><p className="glass">{run.original_text}</p></div>
    <div className="agent-message enter"><div className="eyebrow"><span className="glass avatar"><ScoutMark/></span>Scout · {run.questions.length} quick {run.questions.length===1?'question':'questions'}</div>
    <h1>Let’s narrow down your search. <em>Tell me what you can</em> and I’ll take it from there.</h1><ScopeChips tokens={tokens} short/></div>
    <GlassPanel className="questions enter" aria-label="Clarifying questions">{run.questions.map(({id,title,options,allow_free_text},i)=>
      <fieldset key={id} disabled={pending}><legend><span className="meta">{String(i+1).padStart(2,'0')}</span>{title}</legend>
        <div className="choices">{options.map(option=><Chip key={option.value} selected={answers[id]===option.value} onClick={()=>answer(id,answers[id]===option.value?'':option.value)}>{option.label}</Chip>)}
          {allow_free_text && <input className="glass custom-answer" aria-label={`Custom answer for ${title}`} maxLength={1000} placeholder="Custom answer" value={options.some(option=>option.value===answers[id])?'':answers[id]??''} onChange={event=>answer(id,event.target.value)}/>}
        </div>
      </fieldset>)}</GlassPanel>
    <form className="answer enter" onSubmit={e=>{e.preventDefault();resume(false)}}>
      <div className="answer-row"><input className="glass" aria-label="Answer in your own words" placeholder="Or answer in your own words, e.g. “backend, Austin, senior”" maxLength={1000} value={freeText} disabled={pending} onChange={e=>setFreeText(e.target.value)}/><button className="primary" disabled={pending}>Resume research ↗</button></div>
      <div className="answer-foot"><span className="meta">{selected.length} of {run.questions.length} answered · anything unanswered gets a sensible default</span><button type="button" className="text-link" disabled={pending} onClick={()=>resume(true)}>Skip and use best guesses</button></div>
      <div className="answer-foot"><button type="button" className="glass pill lift" disabled={pending} onClick={()=>void submit(stop)}>▫ Stop run</button>
        {run.synthetic && <small>Synthetic fixture data</small>}</div>
      {reconnecting && <p className="body-note" role="status">Reconnecting…</p>}
      {error && <p className="body-note" role="alert">{error}</p>}
    </form>
  </main></Screen>
}
