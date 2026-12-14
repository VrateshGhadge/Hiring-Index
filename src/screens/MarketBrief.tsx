import { Link } from 'react-router-dom'
import { GlassPanel } from '../components/GlassPanel'
import { Chip } from '../components/Chip'
import { PixelHistogram } from '../components/PixelHistogram'
import { ConfidenceMeter } from '../components/ConfidenceMeter'
import { PixelBar } from '../components/PixelBar'
import { createBrief, money, type Brief, type Scope } from '../mocks/brief'
import { Screen, Status } from './Shared'

function download(b:Brief, format:'json'|'md') {
  const pay=(n:number)=>money(b.scope.currency,n)
  const content=format==='json'?JSON.stringify(b,null,2):[
    `# ${b.scope.role}, ${b.scope.location}`,`Mock market brief · ${b.date}`,
    '## Research scope',...Object.entries(b.scope).filter(([,v])=>v).map(([k,v])=>`- ${k}: ${v}`),
    '## Market summary',b.summary,`## Hiring outlook — ${b.outlook}`,b.outlookNote,
    '## Salary distribution',`Median ${pay(b.median)} · middle 50% ${b.middle.map(pay).join('–')}`,...b.bins.map(bin=>`- ${pay(bin.from)}–${pay(bin.to)}: ${bin.count} postings`),
    '## Most in-demand skills',...b.skills.map(s=>`- ${s.name}: ${s.value}%`),'## Top hiring employers',...b.employers.map(e=>`- ${e.name}: ${e.value} postings`),
    '## What the postings suggest',...b.findings.map(f=>`- ${f.text} (${f.confidence} confidence, n = ${f.support})`),
    '## What to post',b.recommendedTitle,b.band.map(pay).join('–'),`Required: ${b.mustHave.join(', ')}`,`Preferred: ${b.niceToHave.join(', ')}`,
    '## Run notes',`${b.postings} of ${b.fetched} postings retained · ${b.disclosed} salaries disclosed · ${b.duration} seconds`,'## Assumptions and limitations',...b.limitations.map(s=>'- '+s),
  ].join('\n\n')
  const url=URL.createObjectURL(new Blob([content],{type:format==='json'?'application/json':'text/markdown;charset=utf-8'}))
  const a=document.createElement('a');a.href=url;a.download=`talent-market-brief.${format}`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
}
function Exports({brief}:{brief:Brief}) {
  return <div className="exports">{(['json','md'] as const).map(f=><button key={f} className="glass pill lift" onClick={()=>download(brief,f)}>⤓　Export {f==='json'?'JSON':'Markdown'}</button>)}</div>
}
function Rankings({b}:{b:Brief}){
  return <GlassPanel className="rankings">{[b.skills,b.employers].map((rows,i)=><section key={i}><h2>{i?'Top hiring employers':'Most in-demand skills'}</h2><p className="meta">{i?'Postings per employer · 72 of 312 from the top eight':'Share of 312 postings that mention the skill'}</p>{rows.map(({name,value},j)=><div className="rank" key={name}><span>{i===1&&<small>{String(j+1).padStart(2,'0')}　</small>}{name}</span><PixelBar label={name} value={value} max={i?14:70}/><small>{value}{i?'':'%'}</small></div>)}</section>)}</GlassPanel>
}
function Recommendation({b}:{b:Brief}){
  const pay=(n:number)=>money(b.scope.currency,n)
  return <GlassPanel className="report-card"><p className="eyebrow">Recommended brief</p><h2>What to post</h2><div className="recommend"><div><p className="eyebrow">Job title</p><h3>{b.recommendedTitle}</h3><small>{b.mustHave[0]}</small></div><div><p className="eyebrow">Salary band · annual</p><h3>{b.band.map(pay).join('–')}</h3><div className="range-line"><i/></div><small>■ recommended　 ░ market middle 50%</small></div><div><p className="eyebrow">Skills</p><div className="tokens">{[...b.mustHave,...b.niceToHave].map(s=><span className={b.mustHave.includes(s)?'must':'nice'} key={s}>{s}</span>)}</div><small>Filled = must have · outlined = nice to have</small></div></div><p className="body-note">The band brackets the senior-titled median and clears the overall median of {pay(b.median)}, so offers stay credible without chasing the top of the market.</p></GlassPanel>
}
export function MarketBrief({scope}:{scope:Scope}){
  const b=createBrief(scope)
  const pay=(n:number)=>money(scope.currency,n)
  const stats=[[String(b.postings),'Relevant postings analysed','of 438 fetched · 126 removed'],[pay(b.median),'Median salary','annual base · 118 disclosed'],[b.middle.map(pay).join('–'),'Middle 50% of salaries','25th to 75th percentile'],['38%','Salary disclosure','118 of 312 postings']]
  return <Screen name="brief" center={<Status>Brief ready · 52 s</Status>} action={<Link className="glass pill lift" to="/">＋ New research</Link>}><main className="brief-body">
    <header className="brief-title enter"><div><p className="eyebrow">Market brief · 13 Dec 2026 <b>Mock data</b></p><h1>{b.scope.role}, <em>{b.scope.location}</em></h1><div className="tokens">{[b.country,b.scope.currency+' · annual'].map(t=><Chip key={t} variant="token" tone="filled">{t}</Chip>)}<Chip variant="token" tone={scope.seniority?'filled':'dashed'}>{scope.seniority||'any seniority'}</Chip><Chip variant="token" tone={scope.mode?'filled':'dashed'}>{scope.mode||'any work mode'}</Chip></div></div><Exports brief={b}/></header>
    <GlassPanel className="summary report-card enter"><div><p className="eyebrow">Market summary</p><p className="summary-copy">{b.summary}</p></div><div><p className="eyebrow">Hiring outlook</p><h3><em>{b.outlook}</em></h3><div className="outlook">{['Favourable','Competitive','Hard to fill'].map(t=><span key={t} className={t===b.outlook?'on':''}>{t}</span>)}</div><p className="body-note">{b.outlookNote}</p></div></GlassPanel>
    <GlassPanel className="stats enter">{stats.map(([v,l,s])=><div key={l}><strong>{v}</strong><p>{l}</p><small>{s}</small></div>)}</GlassPanel>
    <GlassPanel className="report-card"><h2>Salary distribution</h2><div className="split distribution-meta"><p className="meta">Annual base in {scope.currency==='INR'?'₹ lakh':scope.currency+' thousands'} · 118 postings disclose pay</p><small>■ middle 50%　 ▧ outside　┆ median</small></div><PixelHistogram label="Salary distribution" bins={b.bins} formatValue={pay} median={b.median} middleRange={b.middle} ticks={[0,3,6,9,12].map(i=>b.bins[i]!.from).concat(b.bins.at(-1)!.to)}/><p className="body-note">The middle 50% of disclosed salaries sit between {pay(b.middle[0])} and {pay(b.middle[1])}. A long right tail of senior and staff roles reaches past {pay(b.bins[12]!.from)}.</p></GlassPanel>
    <Rankings b={b}/><GlassPanel className="report-card"><h2>What the postings suggest</h2><p className="meta">Confidence reflects how many postings support each finding</p><ul className="findings">{b.findings.map(f=><li key={f.text}><ConfidenceMeter level={f.confidence}/><p>{f.text}</p><small>n = {f.support} postings</small></li>)}</ul></GlassPanel>
    <Recommendation b={b}/><GlassPanel className="run-notes"><section><h2>Run notes</h2><dl>{[['Search plan','4 queries · 1 location'],['Broadened','Yes · wider metro and related titles'],['Fetched','438 postings'],['After clean-up','312 postings (126 removed)'],['Currency',scope.currency+' · annual base'],['Source','Job postings fixture · 52 s run'],...(scope.note?[['Your notes',scope.note]]:[])].map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl></section><section><h2>Assumptions and limitations</h2><ul>{b.limitations.map(l=><li key={l}>{l}</li>)}</ul></section></GlassPanel>
    <footer className="split"><small>All figures on this screen are mock data for design review.</small><div className="exports"><Exports brief={b}/><Link to="/" className="primary">Start a new brief</Link></div></footer>
  </main></Screen>
}
