// Response types from docs/schemas/brief.json and run_event.json. The API includes default fields.

export type Ambiguity = {
  field: string
  reason: string
  severity: "blocking" | "high" | "optional"
}

export type BatchRecord = {
  index: number
  model_calls: number
  fallback: string | null
  missing_ids: Array<string>
  discarded_entries: number
  uncertain_ids: Array<string>
}

export type Brief = {
  brief_id: string
  generated_at: string
  request: ParsedRequest
  summary: string
  stats: StatsBundle
  insights: Array<Insight>
  recommendation: Recommendation
  outlook: HiringOutlook
  run_notes: RunNotes
}

export type Broadening = {
  seq: number
  run_id: string
  ts: string
  type: "broadening"
  attempt: number
  of: 3
  reason: string
  added: Array<string>
}

export type BroadeningRecord = {
  attempt: number
  reason: string
  added_titles: Array<string>
  widened_location: string | null
  new_max_days_old: number
}

export type CategoryShare = {
  name: string
  count: number
  share: number
}

export type ClarificationRecord = {
  question: string
  answer: string | null
}

export type ClarifyAnswers = {
  answers: Record<string, string | null>
  free_text: string | null
  skipped: boolean
}

export type ClarifyOption = {
  value: string
  label: string
}

export type ClarifyQuestion = {
  id: string
  field: string
  title: string
  options: Array<ClarifyOption>
  allow_free_text: boolean
}

export type CompStats = {
  median: number | null
  p25: number | null
  p75: number | null
  disclosed_n: number
  disclosure_rate: number
  histogram: Array<HistogramBin> | null
  currency: string
  period: "annual" | "monthly" | "weekly" | "daily" | "hourly"
  usable_n: number
  missing_n: number
  unverified_n: number
  predicted_n: number
  minimum: number | null
  maximum: number | null
  bin_start: number | null
  bin_width: number | null
  excluded: Record<string, number>
  limitations: Record<string, string>
  fx_notes: Array<string>
}

export type DemandStats = {
  postings_n: number
  last_7_days_n: number
  last_30_days_n: number
  undated_n: number
  median_age_days: number | null
  last_7_days_share: number
  last_30_days_share: number
}

export type EmployerStat = {
  name: string
  count: number
  share: number
  is_staffing_agency: boolean
}

export type Feed = {
  seq: number
  run_id: string
  ts: string
  type: "feed"
  t: string
  text: string
}

export type HiringOutlook = {
  rating: "Favourable" | "Competitive" | "Hard to fill"
  reason: string
  stat_ids: Array<string>
}

export type HistogramBin = {
  lower: number
  upper: number
  count: number
}

export type Insight = {
  text: string
  confidence: "High" | "Medium" | "Low"
  n: number
  confidence_note: string | null
  stat_id: string
  evidence_ids: Array<string>
}

export type InterruptClarify = {
  seq: number
  run_id: string
  ts: string
  type: "interrupt.clarify"
  questions: Array<ClarifyQuestion>
  parsed_so_far: ParsedRequest
  original_text: string
}

export type ParsedRequest = {
  role: string | null
  title_variants: Array<string>
  role_family: string | null
  location_text: string | null
  city: string | null
  region: string | null
  country_code: string | null
  seniority: "entry" | "mid" | "senior" | "lead" | "any"
  work_mode: "onsite" | "hybrid" | "remote" | "any"
  currency: string | null
  salary_period_pref: "annual" | "monthly" | "weekly" | "daily" | "hourly"
  extra_notes: string
  ambiguities: Array<Ambiguity>
}

export type Progress = {
  seq: number
  run_id: string
  ts: string
  type: "progress"
  percent: number
  step_index: number
  elapsed_ms: number
}

export type Recap = {
  seq: number
  run_id: string
  ts: string
  type: "recap"
  tokens: Array<RecapToken>
}

export type RecapToken = {
  key: "role" | "location" | "currency" | "seniority" | "work_mode"
  label: string
  known: boolean
}

export type Recommendation = {
  job_title: string
  salary_min: number | null
  salary_max: number | null
  currency: string
  period: "annual" | "monthly" | "weekly" | "daily" | "hourly"
  top_skills: Array<string>
  salary_band: SalaryBand | null
  salary_reason: string | null
  salary_stat_ids: Array<string>
  must_have_skills: Array<string>
  nice_to_have_skills: Array<string>
  rationale: string
}

export type RunCancelled = {
  seq: number
  run_id: string
  ts: string
  type: "run.cancelled"
}

export type RunCompleted = {
  seq: number
  run_id: string
  ts: string
  type: "run.completed"
  brief_id: string
}

export type RunEvent = RunStarted | Recap | StepUpdate | Progress | Feed | Broadening | InterruptClarify | RunCompleted | RunInsufficientData | RunFailed | RunCancelled

export type RunFailed = {
  seq: number
  run_id: string
  ts: string
  type: "run.failed"
  code: string
  message: string
  recoverable: boolean
}

export type RunInsufficientData = {
  seq: number
  run_id: string
  ts: string
  type: "run.insufficient_data"
  message: string
  suggestions: Array<string>
}

export type RunNotes = {
  questions: Array<ClarifyQuestion>
  answers: ClarifyAnswers | null
  postings_analysed: number
  assumptions: Array<string>
  limitations: Array<string>
  broaden_level: number
  qa_log: Array<ClarificationRecord>
  broaden_log: Array<BroadeningRecord>
  batch_notes: Array<BatchRecord>
  fetch_errors: Array<string>
  postings_fetched: number
  postings_removed: number
  removal_reasons: Record<string, number>
  outside_market_n: number
  query_count: number
  locations: Array<string>
  duration_ms: number
  source: string
  narrative_fallback: boolean
}

export type RunStarted = {
  seq: number
  run_id: string
  ts: string
  type: "run.started"
  started_at: string
}

export type SalaryBand = {
  minimum: number
  maximum: number
}

export type SeniorityPay = {
  seniority: "entry" | "mid" | "senior" | "lead" | "any"
  median: number | null
  p40: number | null
  p80: number | null
  n: number
  currency: string
  period: "annual" | "monthly" | "weekly" | "daily" | "hourly"
}

export type SkillStat = {
  name: string
  count: number
  share: number
}

export type StatsBundle = {
  demand: DemandStats
  compensation: CompStats
  skills: Array<SkillStat>
  employers: Array<EmployerStat>
  seniority_pay: Array<SeniorityPay>
  work_modes: Array<WorkModeShare>
  top_employers_share: number
  categories: Array<CategoryShare>
  category_known_n: number
  work_mode_known_n: number
  synthetic: boolean
  evidence: Record<string, Array<string>>
}

export type StepUpdate = {
  seq: number
  run_id: string
  ts: string
  type: "step.update"
  step: "understand" | "plan" | "fetch" | "dedupe" | "analyse" | "report"
  status: "todo" | "active" | "done"
  detail: string
}

export type WorkModeShare = {
  work_mode: "onsite" | "hybrid" | "remote" | "any"
  count: number
  share: number
}
