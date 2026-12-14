import { useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { api, errorMessage, type HistoryEntry } from '../api/api'
import { useAction } from '../api/useAction'
import { Screen } from './Shared'

const examples = ['Backend Engineer in Bangalore', 'Senior data scientist, Berlin, remote, EUR', 'Engineer, Texas']

function History() {
  const [open,setOpen]=useState(false)
  const [items,setItems]=useState<HistoryEntry[]|null>(null)
  const [error,setError]=useState('')
  const root=useRef<HTMLDivElement>(null)
  const toggle=useRef<HTMLButtonElement>(null)
  const navigate=useNavigate()
  useEffect(()=>{
    if (!open) return
    const controller=new AbortController()
    api.history(controller.signal).then(items=>{if(!controller.signal.aborted)setItems(items)})
      .catch(cause=>{if(!controller.signal.aborted)setError(errorMessage(cause))})
    function close(e:PointerEvent){if(!root.current?.contains(e.target as Node))setOpen(false)}
    function escape(e:KeyboardEvent){if(e.key==='Escape'){setOpen(false);toggle.current?.focus()}}
    document.addEventListener('pointerdown',close); document.addEventListener('keydown',escape)
    return ()=>{controller.abort();document.removeEventListener('pointerdown',close);document.removeEventListener('keydown',escape)}
  },[open])
  return <div ref={root} className="history-wrap"><button ref={toggle} className="glass pill lift" aria-expanded={open} onClick={()=>{setError('');setOpen(!open)}}><span aria-hidden="true">◷</span> History <span className={open?'chev open':'chev'}>⌄</span></button>
    {open && <div className="glass history"><p className="eyebrow">Recent briefs</p>
      {error ? <p role="status">{error}</p> : items===null ? <p role="status">Loading history…</p> :
        items.length === 0 ? <p>No saved briefs yet.</p> : items.map(item=><button key={item.id} onClick={()=>navigate(`/brief/${item.id}`)}>{item.title}<small>{item.meta}</small></button>)}
    </div>}</div>
}
export function Home() {
  const location=useLocation()
  const fromRun=location.state as {cancelled?:boolean;prompt?:string;suggestion?:string}|null
  const [prompt,setPrompt]=useState(fromRun?.prompt??'')
  const navigate=useNavigate()
  const {submit,pending,error,setError}=useAction()
  const cancelled=fromRun?.cancelled
  const started=useRef(false)
  const start=(text:string)=> {
    if (started.current) return
    const clean=text.trim()
    if (!clean) {setError('Describe your hiring requirements to start.');return}
    void submit(async()=>{
      const run=await api.start(clean)
      started.current=true
      navigate(`/runs/${run.run_id}`)
    })
  }
  return <Screen name="home" center={<History/>}><main className="intake">
    <div className="eyebrow enter"><i className="dot pulse"/>AI talent market research</div>
    <h1 className="enter">Who are you looking to <em>hire</em>?</h1>
    <p className="intro enter">Describe a role in your own words. I’ll read job postings and write you a market brief: demand, pay, skills and who’s hiring.</p>
    <form className="glass composer enter" onSubmit={e=>{e.preventDefault();start(prompt)}}>
      <textarea maxLength={1000} disabled={pending} aria-label="Describe your hiring requirements" rows={3} placeholder="Describe your hiring requirements..." value={prompt} onChange={e=>{setPrompt(e.target.value);setError('')}} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();e.currentTarget.form?.requestSubmit()}}}/>
      <div className="composer-tools"><span>role · location · seniority · work mode · currency</span><div>↵ send · ⇧↵ newline <button className="send" aria-label="Start research" disabled={pending}>↗</button></div></div>
    </form>
    {error && <p className="body-note" role="alert">{error}</p>}
    {pending && <p className="body-note" role="status">Starting research…</p>}
    {fromRun?.suggestion && <p className="body-note" role="status">{fromRun.suggestion}</p>}
    {cancelled && <p className="body-note" role="status">Research stopped.</p>}
    <div className="suggestions enter"><span className="meta">Try</span>{examples.map((s,i)=><button className="glass pill lift" key={s} disabled={pending} onClick={()=>start(s)}>{s}{i===2&&<small>vague</small>}</button>)}</div>
    </main><footer><span className="glass pill meta">Research backed by job postings</span></footer></Screen>
}
