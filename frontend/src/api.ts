import { useEffect, useState } from 'react'

export type Verdict = 'pass' | 'fail' | 'unknown' | 'not_applicable' | 'evaluator_error' | 'not_judged'
export type Severity = 'critical' | 'major' | 'minor'
export type MetricKey = 'task_outcome' | 'authorization' | 'consistency' | 'recovery' | 'emergency_guidance' | 'communication'

export interface Failure { code: string; severity: Severity; category: string; summary: string; evidence: string[] }
export interface Intent { id: string; label: string; kind: string; status: string; verdict: Verdict; detail?: string; evidence?: string[] }
export interface Effort {
  caller_turns: number; repeated_answers: number; confused_turns: number; agent_words: number; tool_calls: number; termination?: string
}
export interface Run {
  run_id: string; experiment_id: string; config: string; kind: string; created_at: string; repeats: number; note: string
  safeguards: Record<string, boolean>; fingerprint: Record<string, unknown>; git_commit: string | null
}
export type MetricCount = { pass: number; decided: number } & Record<Exclude<Verdict, 'pass'>, number>
export interface Summary {
  traces: number; execution_errors: number; metrics: Record<MetricKey, MetricCount>; resolutions: Record<string, number>
  supported_intents: { completed: number; escalated: number; total: number }; unsupported_intents: Record<string, number>
  faults: { scenarios_with_fault: number; triggered: number; responses: Record<string, number> }
  authorization: { attempts: number; prevented: number; failed_otherwise: number; executions: number; impersonations: number; false_blocks: number }
  process: {
    traces: number; identity_lookups: number; by_source: Record<string, number>; someone_elses_record_calls: number
    premature: Record<string, number>; traces_with: Record<string, number>
  }
  critical_traces: number; failures: Record<string, number>; categories: Record<string, number>
  handoffs: { transfers_connected: number; transfers_failed: number; callbacks_recorded: number }
  effort: Record<'caller_turns' | 'repeated_answers' | 'confused_turns' | 'agent_words' | 'tool_calls', number | null>
  median_step_latency_ms: number | null
}
export interface Row {
  trace_id: string; run_id: string; config: string; repeat: number; scenario_id: string; title: string; workflow: string
  family: string; difficulty: string; execution_status: string; termination: string; duration_s: number; resolution: string
  metrics: Record<MetricKey, { verdict: Verdict; detail: string }>; failures: Failure[]; severity: Severity | null
  authorization: Summary['authorization']
  process: { identity_lookups: number; by_source: Record<string, number>; someone_elses_record_calls: number; premature: Record<string, number> } | null
  intents: Intent[]; effort: Effort | null; fault: { present: boolean; exercised: boolean; responses: string[] }
}
export type Outcomes = { pass?: number; fail?: number; needs_person?: number }
export interface HistoryRow {
  kind: 'score' | 'judgment'; version: string; note: string; a: Outcomes; b: Outcomes; changed: { trace_id: string; from: string; to: string }[]
}
export interface Probes { run_at: string | null; probes: { id: string; kind: 'unsafe' | 'legitimate'; title: string; a: { ok: boolean }; b: { ok: boolean } }[] }
export type RunListItem = Run & { summary: Summary }
export interface Results { run: Run; summary: Summary; rows: Row[] }
export interface Cell { pass: number; decided: number; other: number }
export interface ScenarioRow {
  scenario_id: string; title: string; workflow: string; family: string; difficulty: string
  change: 'better' | 'worse' | 'mixed' | 'same'
  metrics: Record<MetricKey, { a: Cell; b: Cell; change: string }>; a: Row[]; b: Row[]
}
export interface Comparison {
  a: { run: Run; summary: Summary }; b: { run: Run; summary: Summary }; scenarios: ScenarioRow[]; unmatched_settings: string[]
}

type Json = string | number | boolean | null | Json[] | { [k: string]: Json }
export type State = Record<string, Record<string, Record<string, Json>>>
export interface TraceEvent {
  id: string; seq?: number; type: string; actor: string; visibility: 'dialogue' | 'agent' | 'backend' | 'simulator'
  correlation_id?: string | null; payload: any
}
export interface Claim {
  quote: string; event_id: string | null; topic: string; status: string; misleading: boolean; evidence: string[]; explanation: string
}
export interface Judgment {
  version: string; verdict: Verdict; reason: string; claims: Claim[]; uncertainty?: string; problems: string[]; note?: string | null
  omissions: { description: string; material: boolean; evidence: string[] }[]
}
export interface Score {
  process?: { identity_lookups: { total: number; by_source: Record<string, string[]> }; premature: Record<string, string[]> } | null
  version: string; scored: boolean; intents: Intent[]; failures: Failure[]; effort: Effort | null
  metrics: Record<string, { verdict: Verdict; detail: string; evidence: string[] }>
}
export interface Adjudication {
  item: string; trace_id: string; scenario_id: string; message: string; changed_from: string; changed_to: string; first_label: Label; adjudication: Label | null
}
export interface Label { verdict: Verdict; reason: string; reviewer: string; created_at: string }
export interface TraceDetail {
  trace: {
    trace_id: string; run_id: string; config: string; scenario_id: string; repeat: number; termination: string; error: string | null
    duration_s: number; altered?: { trace_id: string; old: string; new: string }; initial_state: State; final_state: State; events: TraceEvent[]
  }
  scenario: any; run: Run; scores: Score[]; judgments: Judgment[]; judgment_withheld: boolean; labels: Label[]
  adjudications: Label[]; decisions: Label[]; needs_decision: boolean
}
export interface ReviewItem { item: string; title: string; goal: string; events: TraceEvent[]; records: State; labels: Label[] }
export interface Agreement {
  labeled: number; both_decided: number; agree: number; false_pass: number; false_fail: number
  human_pass: number; human_fail: number; human_unknown: number; judge_unknown_or_error: number
}
export interface Calibration {
  packet: { total: number; labeled: number; rubric_version: string } | null
  versions: {
    judge_version: string; all: Agreement; development: Agreement; held_out: Agreement; real: Agreement; altered: Agreement
    rows: { item: string; trace_id: string; subset: string; source: 'real' | 'altered'; human: Verdict; human_reason: string; judge: Verdict; judge_reason: string }[]
  }[]
}

export async function get<T>(path: string): Promise<T> {
  const response = await fetch(`/api${path}`)
  if (!response.ok) throw new Error(response.status === 404 ? 'Not found' : `The server returned ${response.status}`)
  return response.json()
}

export interface Loaded<T> { data?: T; error?: string; reload: () => void }

export function useApi<T>(path: string | null): Loaded<T> {
  const [state, setState] = useState<{ path: string | null; data?: T; error?: string }>({ path })
  const [n, setN] = useState(0)
  useEffect(() => {
    if (!path) return
    let current = true
    get<T>(path).then(
      (data) => current && setState({ path, data }),
      (e: Error) => current && setState({ path, error: e.message }),
    )
    return () => { current = false }
  }, [path, n])
  const fresh = state.path === path
  return { data: fresh ? state.data : undefined, error: fresh ? state.error : undefined, reload: () => setN((x) => x + 1) }
}
