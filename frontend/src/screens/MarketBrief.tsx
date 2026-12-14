import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { GlassPanel } from '../components/GlassPanel'
import { Chip } from '../components/Chip'
import { PixelHistogram } from '../components/PixelHistogram'
import { ConfidenceMeter, type Confidence } from '../components/ConfidenceMeter'
import { PixelBar } from '../components/PixelBar'
import { api, errorMessage } from '../api/api'
import type { Brief } from '../api/schema'
import { count, histogram, money, percent, ticks } from '../format/brief'
import { Screen, ScreenNotice, Status } from './Shared'
import { salaryTrack } from '../format/salaryTrack'

function Exports({id}:{id:string}) {
  return <div className="exports">{(['json','md'] as const).map(format=>
    <a key={format} className="glass pill lift" href={api.exportUrl(id,format)} download>⤓　Export {format==='json'?'JSON':'Markdown'}</a>)}</div>
}
function Rankings({brief}:{brief:Brief}){
  const {skills,employers,demand,evidence,top_employers_share}=brief.stats
  if (!skills.length && !employers.length) return null
  const max=Math.max(1,...employers.map(row=>row.count))
  const total=count.format(demand.postings_n)
  return <GlassPanel className="rankings">
    {skills.length>0 && <section><h2>Most in-demand skills</h2><p className="meta">Share of {total} postings that mention the skill</p>
      {skills.map(row=><div className="rank" key={row.name}><span>{row.name}</span><PixelBar label={row.name} value={row.share*100}/><small>{percent.format(row.share)}</small></div>)}
    </section>}
    {employers.length>0 && <section><h2>Top hiring employers</h2><p className="meta">Postings per employer · {evidence.top_employers_share
      ? `${count.format(evidence.top_employers_share.length)} of ${total}` : percent.format(top_employers_share)} from the top eight</p>
      {employers.map((row,i)=><div className="rank" key={row.name}><span><small>{String(i+1).padStart(2,'0')}　</small>{row.name}{row.is_staffing_agency && <small> · Staffing agency</small>}</span><PixelBar label={row.name} value={row.count} max={max}/><small>{count.format(row.count)}</small></div>)}
    </section>}
  </GlassPanel>
}

function Recommendation({brief,middle}:{brief:Brief;middle?:readonly [number, number]}){
  const {recommendation, stats}=brief
  const pay=(value:number)=>money(recommendation.currency,value)
  const band=recommendation.salary_band
  const compensation=stats.compensation
  const comparable=compensation.currency===recommendation.currency && compensation.period===recommendation.period
  const market=comparable ? middle : undefined
  const observed=comparable && compensation.minimum!==null && compensation.maximum!==null
    ? [compensation.minimum,compensation.maximum] as const : undefined
  const track=salaryTrack(band ? [band.minimum,band.maximum] : undefined,market,observed)
  const bandLabel=band ? `${pay(band.minimum)}–${pay(band.maximum)}` : undefined
  const marketLabel=market ? `${pay(market[0])}–${pay(market[1])}` : undefined
  const titleWords=recommendation.job_title.trim().split(/\s+/)
  const accent=titleWords.pop()
  const must=recommendation.must_have_skills
  const nice=recommendation.nice_to_have_skills
  const segments=[
    {key:'middle', label:'market middle 50%', amount:marketLabel, geometry:track?.middle},
    {key:'recommended', label:'recommended', amount:bandLabel, geometry:track?.recommended},
  ].filter(item=>item.geometry!==undefined)
  return <GlassPanel className="report-card recommendation-card" aria-label="Recommendation">
    <div className="recommend-heading"><p className="eyebrow">Recommended brief</p><h2>What to post</h2></div>
    <div className="recommend">
      <div className="recommend-column"><p className="recommend-label">Job title</p>
        <h3>{titleWords.length>0&&`${titleWords.join(' ')} `}<em>{accent}</em></h3>
        {must[0] && <p className="recommend-lead">{must[0]}</p>}
      </div>
      <div className="recommend-column"><p className="recommend-label">Salary band · {recommendation.period}</p>
        {bandLabel ? <h3>{bandLabel}</h3> : <p className="body-note">{recommendation.salary_reason ?? 'No salary band available.'}</p>}
        {track && <>
          <div className="range-line" role="img" aria-label={segments.map(item=>`${item.label}: ${item.amount}`).join(', ')}>
            {segments.map(({key,geometry})=>geometry && <span key={key} className={`range-segment range-${key}${geometry.width===0?' range-point':''}`}
              style={{left:`${geometry.start}%`,width:`${geometry.width}%`}}/>)}
          </div>
          <div className="range-legend">
            {segments.slice().reverse().map(({key,label})=><span key={key}><i className={`range-${key}`} aria-hidden="true"/>{label}</span>)}
          </div>
        </>}
        {recommendation.salary_stat_ids.length>0 && <details className="recommend-evidence"><summary className="meta">Evidence</summary>
          <ul>{recommendation.salary_stat_ids.map(id=><li key={id}><small>{id}</small></li>)}</ul>
        </details>}
      </div>
      {(must.length>0 || nice.length>0) && <div className="recommend-column"><p className="recommend-label">Skills</p><div className="tokens">
        {must.map(skill=><span className="must" key={skill}>{skill}</span>)}
        {nice.map(skill=><span className="nice" key={skill}>{skill}</span>)}
      </div><small>Filled = must have · outlined = nice to have</small></div>}
    </div>
    {recommendation.rationale && <p className="body-note recommend-rationale">{recommendation.rationale}</p>}
  </GlassPanel>
}

function NoteRows({rows}:{rows:readonly (readonly [string,string])[]}) {
  return <dl className="note-rows">{rows.map(([key,value],i)=><div key={i}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>
}

function RunNotes({brief}:{brief:Brief}) {
  const notes=brief.run_notes
  const pay=brief.stats.compensation
  const questionTitles=new Set(notes.questions.map(question=>question.title))
  const questions=notes.questions.map(question=>{
    const submitted=notes.answers?.answers[question.id]
    const label=question.options.find(option=>option.value===submitted)?.label??submitted
    const applied=notes.qa_log.find(entry=>entry.question===question.title)?.answer ?? label ?? 'Skipped'
    return [question.title,label && label!==applied ? `${applied} · Submitted: ${label}` : applied] as const
  }).concat(notes.qa_log.filter(entry=>!questionTitles.has(entry.question)).map(entry=>[entry.question,entry.answer??'Skipped'] as const))
  const widened=[...new Set(notes.broaden_log.map(entry=>entry.widened_location).filter(Boolean))].join(', ')
  const addedTitles=new Set(notes.broaden_log.flatMap(entry=>entry.added_titles)).size
  const broadened=[widened && `widened to ${widened}`,addedTitles>0 && `added ${addedTitles} related ${addedTitles===1?'title':'titles'}`].filter(Boolean).join(' · ')
  const rows=[
    ['Search plan', `${notes.query_count} ${notes.query_count===1?'query':'queries'}${notes.locations.length ? ' · '+notes.locations.join(', ') : ''}`],
    ['Broadened', notes.broaden_level ? `Yes · ${broadened || `${notes.broaden_level} ${notes.broaden_level===1?'time':'times'}`}` : 'No'],
    ['Fetched', `${count.format(notes.postings_fetched)} postings`],
    ['After clean-up', `${count.format(notes.postings_analysed)} postings (${count.format(notes.postings_removed)} removed)`],
    ['Currency', `${pay.currency} · ${pay.period}`],
    ['Source', `${notes.source} · ${Math.round(notes.duration_ms/1000)} s run`],
  ] as const
  const research=[
    ...notes.broaden_log.map(entry=>[`Attempt ${entry.attempt}`, [entry.reason,...entry.added_titles,entry.widened_location,`Last ${entry.new_max_days_old} days`].filter(Boolean).join(' · ')] as const),
    ...Object.entries(notes.removal_reasons).filter(([reason])=>reason!=='outside_market')
      .map(([reason,value])=>[reason.replaceAll('_',' '),count.format(value)] as const),
    ['Outside market', count.format(notes.outside_market_n)] as const,
    ...questions,
    ...(notes.answers?.free_text ? [['Your notes',notes.answers.free_text] as const] : []),
    ...(notes.answers?.skipped ? [['Clarification','Skipped and used defaults'] as const] : []),
    ...(notes.narrative_fallback ? [['Narrative','Deterministic fallback'] as const] : []),
  ]
  const limits=[...new Set([...notes.assumptions,...notes.limitations,...notes.fetch_errors,...Object.values(pay.limitations),...pay.fx_notes])]
  return <GlassPanel className="run-notes" aria-label="Run notes and limitations">
    <section><h2>Run notes</h2><NoteRows rows={rows}/>
      <details className="research-details"><summary className="meta">Research details</summary>
        <NoteRows rows={research}/>
        {notes.batch_notes.length>0 && <div className="batch-notes"><h3 className="meta">Analysis batches</h3>
          <ul>{notes.batch_notes.map(batch=><li key={batch.index}>Batch {batch.index+1} · {batch.model_calls} model calls
            {batch.fallback && ` · ${batch.fallback}`}{batch.missing_ids.length>0 && ` · Missing: ${batch.missing_ids.join(', ')}`}
            {batch.uncertain_ids.length>0 && ` · Uncertain: ${batch.uncertain_ids.join(', ')}`}{batch.discarded_entries>0 && ` · ${batch.discarded_entries} discarded`}</li>)}</ul>
        </div>}
      </details>
    </section>
    <section><h2>Assumptions and limitations</h2>
      <ul className="limitation-list" role="list">{limits.map(item=><li key={item}><span aria-hidden="true">–</span><span>{item}</span></li>)}</ul>
    </section>
  </GlassPanel>
}

function BriefContent({brief}:{brief:Brief}) {
  const request=brief.request
  const numbers=brief.stats
  const compensation=numbers.compensation
  const notes=brief.run_notes
  const total=numbers.demand.postings_n
  const pay=(value:number|null)=>money(compensation.currency,value)
  const middle=compensation.p25!==null&&compensation.p75!==null?[compensation.p25,compensation.p75] as const:undefined
  const bins=histogram(compensation)
  const stats=[
    [count.format(total),'Relevant postings analysed',`of ${count.format(notes.postings_fetched)} fetched · ${count.format(notes.postings_removed)} removed`],
    [pay(compensation.median),'Median salary',`${compensation.period} · ${count.format(compensation.usable_n)} usable`],
    [middle?middle.map(pay).join('–'):'—','Middle 50% of salaries','25th to 75th percentile'],
    [percent.format(compensation.disclosure_rate),'Salary disclosure',`${count.format(compensation.disclosed_n)} of ${count.format(total)} postings`],
  ]
  return <Screen name="brief" center={<Status>Brief ready · {Math.round(notes.duration_ms/1000)} s</Status>} action={<Link className="glass pill lift" to="/">＋ New research</Link>}><main className="brief-body">
    <header className="brief-title enter"><div><p className="eyebrow">Market brief · {new Date(brief.generated_at).toLocaleDateString('en-GB',{dateStyle:'medium'})} {numbers.synthetic&&<b>Synthetic fixture data</b>}</p>
    <h1>{request.role??'Market brief'}, <em>{request.city??request.location_text??request.country_code??'Any location'}</em></h1>
    <div className="tokens">{[request.country_code,`${compensation.currency} · ${compensation.period}`].filter(Boolean).map(token=><Chip key={token} variant="token" tone="filled">{token}</Chip>)}
      <Chip variant="token" tone={request.seniority==='any'?'dashed':'filled'}>{request.seniority==='any'?'any seniority':request.seniority}</Chip>
      <Chip variant="token" tone={request.work_mode==='any'?'dashed':'filled'}>{request.work_mode==='any'?'any work mode':request.work_mode}</Chip></div></div><Exports id={brief.brief_id}/></header>
    <GlassPanel className="summary report-card enter"><div><p className="eyebrow">Market summary</p><p className="summary-copy">{brief.summary}</p></div><div><p className="eyebrow">Hiring outlook</p><h3><em>{brief.outlook.rating}</em></h3>
      <div className="outlook" role="group" aria-label="Hiring outlook">{['Favourable','Competitive','Hard to fill'].map(label=><span key={label} aria-current={label===brief.outlook.rating?'true':undefined} className={label===brief.outlook.rating?'on':''}>{label}</span>)}</div><p className="body-note">{brief.outlook.reason}</p>{brief.outlook.stat_ids.length>0&&<details><summary className="meta">Evidence</summary><small>{brief.outlook.stat_ids.join(', ')}</small></details>}</div></GlassPanel>
    <GlassPanel className="stats enter">{stats.map(([value,label,detail])=><div key={label}><strong>{value}</strong><p>{label}</p><small>{detail}</small></div>)}</GlassPanel>
    <GlassPanel className="report-card"><h2>Salary distribution</h2>
      {bins.length ? <><div className="split distribution-meta"><p className="meta">{compensation.currency} · {compensation.period} pay · {count.format(compensation.usable_n)} usable observations</p>
        <small>■ middle 50%　 ▧ outside　┆ median</small></div>
        <PixelHistogram label="Salary distribution" bins={bins} formatValue={pay} median={compensation.median??undefined} middleRange={middle} ticks={ticks(bins)}/>
      </> : <p className="body-note">{compensation.usable_n===0?'No pay data in these postings':compensation.limitations.histogram??'Salary distribution unavailable.'}</p>}
    </GlassPanel>
    <Rankings brief={brief}/><GlassPanel className="report-card"><h2>What the postings suggest</h2><p className="meta">Confidence reflects how many postings support each finding</p>
      <ul className="findings">{brief.insights.map(item=><li key={item.stat_id}><ConfidenceMeter level={item.confidence.toLowerCase() as Confidence}/><div><p>{item.text}</p>{item.confidence_note && <small>{item.confidence_note}</small>}
        <details><summary className="meta">Evidence</summary><small>{item.stat_id}{item.evidence_ids.length>0&&` · ${item.evidence_ids.join(', ')}`}</small></details></div><small>n = {item.n} {item.n===1?'posting':'postings'}</small></li>)}</ul>
    </GlassPanel>
    <Recommendation brief={brief} middle={middle}/><RunNotes brief={brief}/>
    <footer className="split">{numbers.synthetic && <small>This brief uses synthetic fixtures.</small>}<div className="exports"><Exports id={brief.brief_id}/><Link to="/" className="primary">Start a new brief</Link></div></footer>
  </main></Screen>
}

export function MarketBrief({id}:{id:string}) {
  const [brief,setBrief]=useState<Brief|null>(null)
  const [error,setError]=useState('')
  const [attempt,setAttempt]=useState(0)
  useEffect(()=>{
    const controller=new AbortController()
    api.brief(id,controller.signal).then(data=>{if(!controller.signal.aborted)setBrief(data)})
      .catch(cause=>{if(!controller.signal.aborted)setError(errorMessage(cause))})
    return ()=>controller.abort()
  },[id,attempt])
  if(error) return <ScreenNotice name="brief" heading={error}><button className="primary" onClick={()=>{setError('');setAttempt(value=>value+1)}}>Try again</button></ScreenNotice>
  return brief ? <BriefContent brief={brief}/> : <ScreenNotice name="brief" heading="Loading the market brief…" loading/>
}
