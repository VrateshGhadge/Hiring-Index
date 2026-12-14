import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Backdrop } from '../components/backdrop/Backdrop'
import { TopBar } from '../components/TopBar'
import { Chip } from '../components/Chip'
import { GlassPanel } from '../components/GlassPanel'
import type { RecapToken } from '../api/schema'

export function Screen({name, center, action, children}:{name:string;center?:ReactNode;action?:ReactNode;children:ReactNode}) {
  return <div className={`screen ${name}`}><Backdrop density={name==='brief'?'calm':'full'} /><TopBar action={action}>{center}</TopBar>{children}</div>
}
export function Status({children, paused=false, active=false}:{children:ReactNode;paused?:boolean;active?:boolean}) {
  return <span className="glass pill status"><i aria-hidden="true" className={paused?'pause-mark':active?'dot pulse':'dot'} />{children}</span>
}
export function ScopeChips({tokens, short=false}:{tokens:RecapToken[];short?:boolean}) {
  return <div className="tokens"><span className="meta">{short?'So far':'Researching'}</span>{tokens.map(({key,label,known}) =>
    <Chip key={key} variant="token" tone={known?'filled':'dashed'}>{key.replace('_',' ')} · {known ? label : short ? 'not given' : 'any'}</Chip>)}</div>
}

export function ScreenNotice({name='progress', heading, message, loading=false, children}:{
  name?:string; heading:string; message?:string; loading?:boolean; children?:ReactNode
}) {
  return <Screen name={name}><main className={`${name==='brief'?'brief':'progress'}-body`}>
    <GlassPanel className="report-card enter screen-notice" aria-busy={loading || undefined}>
      <h1>{heading}</h1>
      {message && <p className="body-note" role="status">{message}</p>}
      {loading ? <div className="load-lines pulse" aria-hidden="true"><i/><i/></div> :
        <div className="suggestions">{children}<Link to="/" className="glass pill lift">Start new research</Link></div>}
    </GlassPanel>
  </main></Screen>
}
