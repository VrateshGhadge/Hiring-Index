import { Navigate, useNavigate } from 'react-router-dom'
import { api } from '../api/api'
import { useAction } from '../api/useAction'
import { useRunStream } from '../api/useRunStream'
import { Clarification } from './Clarification'
import { Progress } from './Progress'
import { ScreenNotice } from './Shared'

export function RunScreen({id}:{id:string}) {
  const {view,issue,reconnecting,retry,refresh}=useRunStream(id)
  const navigate=useNavigate()
  const {submit,pending,error}=useAction()
  if (issue) return <ScreenNotice heading={issue.message}>
    {!issue.expired && <button className="primary" onClick={retry}>Try again</button>}
  </ScreenNotice>
  if (!view) return <ScreenNotice heading="Loading research…" loading/>
  const {run}=view
  const stop=async()=>{
    const result=await api.stop(id)
    if(result.status==='cancelled') navigate('/',{replace:true,state:{cancelled:true}})
    else refresh()
  }
  if (run.status==='completed' && run.brief_id) return <Navigate replace to={`/brief/${run.brief_id}`}/>
  if (run.status==='cancelled') return <Navigate replace to="/" state={{cancelled:true}}/>
  if (run.status==='needs_input') return <Clarification run={run} reconnecting={reconnecting} stop={stop} refresh={refresh}/>
  if (run.status==='failed' || run.status==='insufficient_data') {
    const terminal=run.terminal_event
    const start=(text:string)=>void submit(async()=>{
      const result=await api.start(text)
      navigate(`/runs/${result.run_id}`,{replace:true})
    })
    return <ScreenNotice heading={run.status==='failed'?'Research paused':'Not enough data for a market brief'}
      message={terminal && 'message' in terminal ? terminal.message : undefined}>
      {terminal?.type==='run.failed' && terminal.recoverable && <button className="primary" disabled={pending} onClick={()=>start(run.original_text)}>Try again</button>}
      {terminal?.type==='run.insufficient_data' && terminal.suggestions.map(suggestion=>
        <button className="glass pill lift" key={suggestion} disabled={pending} onClick={()=>{
          // Suggestions are instructions to edit the request, not search queries.
          navigate('/',{state:{prompt:run.original_text,suggestion}})
        }}>{suggestion}</button>)}
      {pending && <p role="status">Starting research…</p>}
      {error && <p role="alert">{error}</p>}
    </ScreenNotice>
  }
  return <Progress view={view} reconnecting={reconnecting} stop={stop}/>
}
