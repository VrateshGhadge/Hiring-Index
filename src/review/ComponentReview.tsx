import { useState } from 'react'
import { Chip } from '../components/Chip'
import { ConfidenceMeter, type Confidence } from '../components/ConfidenceMeter'
import { GlassPanel } from '../components/GlassPanel'
import { PixelBar } from '../components/PixelBar'
import { PixelHistogram } from '../components/PixelHistogram'
import { StepList, type ResearchStep } from '../components/StepList'
import { TopBar } from '../components/TopBar'
import { Backdrop } from '../components/backdrop/Backdrop'

const heading = 'text-2xl font-medium leading-tight tracking-[-0.02em]'
const note = 'font-mono text-[12.5px] leading-relaxed text-ink-secondary'
const padding = 'p-5 sm:p-8'
const levels = ['Entry', 'Mid-level', 'Senior', 'Lead / Staff']
const findings: readonly [Confidence, string][] = [
  ['high', 'Java and Python lead demand.'],
  ['medium', 'Hybrid roles are most common.'],
  ['low', 'Go may carry a pay premium.'],
]
const steps: readonly ResearchStep[] = [
  { id: 'understand', title: 'Understanding your request', detail: 'Backend Engineer · Bengaluru · INR', status: 'done' },
  { id: 'plan', title: 'Creating a search plan', detail: '4 queries · titles and synonyms', status: 'done' },
  { id: 'fetch', title: 'Fetching job postings', detail: '187 postings so far · page 2 of ~4', status: 'active' },
  { id: 'dedupe', title: 'Removing duplicates', detail: 'Match on title, employer and location', status: 'pending' },
  { id: 'analyse', title: 'Analysing market data', detail: 'Salary, skills and employers', status: 'pending' },
  { id: 'report', title: 'Generating the report', detail: 'Insights with confidence levels', status: 'pending' },
]
const bins = [2, 5, 9, 14, 17, 18, 16, 12, 9, 7, 4, 3, 1, 1, 0].map((count, i) => ({
  from: 8 + i * 4, to: 12 + i * 4, count,
}))
const skills = [
  { name: 'Java', share: 58 }, { name: 'Python', share: 52 },
  { name: 'Node.js', share: 41 }, { name: 'SQL', share: 39 },
  { name: 'AWS', share: 37 }, { name: 'Microservices', share: 33 },
  { name: 'Kubernetes', share: 24 }, { name: 'Kafka', share: 19 },
]

function ChoiceReview() {
  const [level, setLevel] = useState<string | null>('Senior')

  return (
    <section aria-labelledby="chips-title" className={padding}>
      <h2 id="chips-title" className={heading}>Clarification chips</h2>
      <fieldset className="mt-5">
        <legend className="mb-3 text-[15px] font-medium">What seniority level?</legend>
        <div className="flex flex-wrap gap-2">
          {levels.map(option => (
            <Chip key={option} selected={level === option} onClick={() => setLevel(level === option ? null : option)}>
              {option}
            </Chip>
          ))}
        </div>
      </fieldset>
      <div aria-live="polite" className="mt-5 flex flex-wrap items-center gap-2">
        <Chip variant="token" tone={level ? 'filled' : 'dashed'}>seniority · {level ?? 'any'}</Chip>
        <Chip variant="token" tone="dashed">work mode · any</Chip>
      </div>
    </section>
  )
}

function DistributionReview() {
  return (
    <GlassPanel aria-labelledby="distribution-title" className={`${padding} rounded-panel-lg`}>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 id="distribution-title" className={heading}>Salary distribution</h2>
          <p className={`mt-1.5 ${note}`}>Annual base in ₹ lakh · 118 disclosed salaries</p>
        </div>
        <div className="flex flex-wrap gap-4 font-mono text-xs text-ink-secondary">
          <span className="flex items-center gap-2"><i aria-hidden="true" className="h-2 w-3.5 rounded-xs bg-accent" />middle 50%</span>
          <span className="flex items-center gap-2"><i aria-hidden="true" className="h-2 w-3.5 rounded-xs bg-accent/40" />outside</span>
          <span className="flex items-center gap-2"><i aria-hidden="true" className="h-3 border-l-2 border-dashed border-accent" />median</span>
        </div>
      </div>
      <PixelHistogram label="Annual salary distribution" bins={bins} ticks={[8, 20, 32, 44, 56, 68]}
        middleRange={[24, 39]} median={31} formatValue={value => `₹${value}L`} />
    </GlassPanel>
  )
}

function ProgressReview() {
  return (
    <GlassPanel aria-labelledby="progress-title" className="rounded-panel-lg">
      <div className={padding}>
        <div className="mb-4 flex items-baseline justify-between gap-3">
          <h2 id="progress-title" className={heading}>Research progress</h2>
          <span className="font-mono text-sm">44%</span>
        </div>
        <PixelBar variant="progress" label="Research progress" value={44} />
      </div>
      <div className="grid border-t border-white/60 md:grid-cols-2">
        <section aria-labelledby="steps-title" className={padding}>
          <h3 id="steps-title" className={`${heading} mb-2`}>Research steps</h3>
          <StepList steps={steps} />
        </section>
        <section aria-labelledby="skills-title" className={`${padding} border-t border-white/60 md:border-t-0 md:border-l`}>
          <h3 id="skills-title" className={heading}>Most in-demand skills</h3>
          <p className={`mt-1 ${note}`}>Share of 312 postings mentioning each skill</p>
          <div className="mt-5 grid gap-4">
            {skills.map(({ name, share }) => (
              <div key={name} className="grid grid-cols-[6.25rem_minmax(0,1fr)_2.5rem] items-center gap-2">
                <span className="text-[15px] font-medium">{name}</span>
                <PixelBar label={`Postings mentioning ${name}, percent`} value={share} />
                <span className="text-right font-mono text-[13px]">{share}%</span>
              </div>
            ))}
          </div>
        </section>
      </div>
    </GlassPanel>
  )
}

export function ComponentReview() {
  return (
    <div className="component-review relative isolate min-h-svh">
      <Backdrop density="calm" />
      <TopBar>
        <span className="glass inline-flex h-[42px] items-center gap-2.5 rounded-full px-[18px] font-mono text-xs">
          <span aria-hidden="true" className="size-2 rounded-xs bg-accent" />Mock data
        </span>
      </TopBar>
      <main className="mx-auto grid w-[min(1040px,calc(100%-32px))] gap-5 pt-9 pb-12 sm:w-[min(1040px,calc(100%-72px))] sm:gap-6 sm:pt-12">
        <h1 className="mb-1 text-[clamp(40px,4.4vw,62px)] leading-[1.05] font-normal tracking-[-0.035em]">
          Component <em className="headline-accent">review</em>
        </h1>
        <GlassPanel as="div" className="grid rounded-panel-lg md:grid-cols-[1.12fr_1fr]">
          <ChoiceReview />
          <section aria-labelledby="confidence-title" className={`${padding} border-t border-white/60 md:border-t-0 md:border-l`}>
            <h2 id="confidence-title" className={heading}>Confidence meter</h2>
            <ul className="mt-5 grid gap-4">
              {findings.map(([level, text]) => (
                <li key={level} className="flex items-center gap-5"><ConfidenceMeter level={level} /><span className="text-[15px]">{text}</span></li>
              ))}
            </ul>
          </section>
        </GlassPanel>
        <DistributionReview />
        <ProgressReview />
      </main>
    </div>
  )
}
