import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { examples, initialScope } from '../mocks/brief'
import { Screen } from './Shared'

function History() {
  const [open,setOpen]=useState(false)
  const root=useRef<HTMLDivElement>(null)
  const toggle=useRef<HTMLButtonElement>(null)
  const navigate=useNavigate()
  useEffect(()=>{
    if (!open) return
    function close(e:PointerEvent){if(!root.current?.contains(e.target as Node))setOpen(false)}
    function escape(e:KeyboardEvent){if(e.key==='Escape'){setOpen(false);toggle.current?.focus()}}
    document.addEventListener('pointerdown',close); document.addEventListener('keydown',escape)
    return ()=>{document.removeEventListener('pointerdown',close);document.removeEventListener('keydown',escape)}
  },[open])
  return <div ref={root} className="history-wrap"><button ref={toggle} className="glass pill lift" aria-expanded={open} onClick={()=>setOpen(!open)}><span aria-hidden="true">◷</span> History <span className={open?'chev open':'chev'}>⌄</span></button>
    {open && <div className="glass history"><p className="eyebrow">Recent briefs</p>{[examples[0]!,examples[1]!,'Product Designer, Toronto'].map((prompt,i)=><button key={prompt} onClick={()=>navigate('/brief',{state:{scope:initialScope(prompt)}})}>{['Backend Engineer, Bengaluru','Senior Data Scientist, Berlin (remote)','Product Designer, Toronto'][i]}<small>{['Today','Yesterday','Mon'][i]} · mock brief</small></button>)}</div>}</div>
}
export function Home() {
  const [prompt,setPrompt]=useState('')
  const navigate=useNavigate()
  const start=(text:string)=>{if(text.trim())navigate('/clarification',{state:{scope:initialScope(text.trim())}})}
  return <Screen name="home" center={<History/>}><main className="intake">
    <div className="eyebrow enter"><i className="dot pulse"/>AI talent market research</div>
    <h1 className="enter">Who are you looking to <em>hire</em>?</h1>
    <p className="intro enter">Describe a role in your own words. I’ll read live job postings and write you a market brief: demand, pay, skills and who’s hiring.</p>
    <form className="glass composer enter" onSubmit={e=>{e.preventDefault();start(prompt)}}>
      <textarea required aria-label="Describe your hiring requirements" rows={3} placeholder="Describe your hiring requirements..." value={prompt} onChange={e=>setPrompt(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();e.currentTarget.form?.requestSubmit()}}}/>
      <div className="composer-tools"><span>role · location · seniority · work mode · currency</span><div>↵ send · ⇧↵ newline <button className="send" aria-label="Start research">↗</button></div></div>
    </form><div className="suggestions enter"><span className="meta">Try</span>{examples.map((s,i)=><button className="glass pill lift" key={s} onClick={()=>start(s)}>{s}{i===2&&<small>vague</small>}</button>)}</div>
    </main><footer><span className="glass pill meta">Reads live job postings · Figures in this prototype are mock data</span></footer></Screen>
}
