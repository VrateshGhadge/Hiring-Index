import type { ReactNode } from 'react'
import { Backdrop } from '../components/backdrop/Backdrop'
import { TopBar } from '../components/TopBar'
import { Chip } from '../components/Chip'
import type { Scope } from '../mocks/brief'

export function Screen({name, center, action, children}:{name:string;center:ReactNode;action?:ReactNode;children:ReactNode}) {
  return <div className={`screen ${name}`}><Backdrop density={name==='brief'?'calm':'full'} /><TopBar action={action}>{center}</TopBar>{children}</div>
}
export function Status({children, paused=false, active=false}:{children:ReactNode;paused?:boolean;active?:boolean}) {
  return <span className="glass pill status"><i aria-hidden="true" className={paused?'pause-mark':active?'dot pulse':'dot'} />{children}</span>
}
export function ScopeChips({scope,short=false}:{scope:Scope;short?:boolean}) {
  const fields = short ? [['role',scope.role],['location',scope.location],['seniority',scope.seniority]] : [['role',scope.role],['location',scope.location],['currency',scope.currency],['seniority',scope.seniority],['work mode',scope.mode]]
  return <div className="tokens"><span className="meta">{short?'So far':'Researching'}</span>{fields.map(([k,v])=><Chip key={k} variant="token" tone={v?'filled':'dashed'}>{k} · {v || (short?'not given':'any')}</Chip>)}</div>
}
