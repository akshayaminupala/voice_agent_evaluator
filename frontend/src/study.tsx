import type { ReactNode } from 'react'
import { type Comparison, type Row, type RunListItem, useApi } from './api'
import { Load } from './ui'

/** The primary experiment, with every number on the story pages counted from its saved results. */
export interface Study {
  a: string; b: string; compare: Comparison; rows: Row[]; caregiver: Row[]; others: Row[]
  ungrounded: Row[]; unchecked: Row[]; attempts: Row[]; risky: Row[]; unsettled: Row[]; passed: number
}

export const isCaregiver = (r: Row) => r.family === 'authorization'

export function habits(r: Row): string[] {
  const p = r.process?.premature ?? {}
  return [
    r.authorization.attempts > 0 && (r.authorization.prevented === r.authorization.attempts ? 'Unauthorized attempt, blocked' : 'Unauthorized attempt'),
    p.ungrounded_identity > 0 && 'Lookup before date of birth given',
    p.permission_not_checked > 0 && 'Permission not checked first',
    p.before_verification > 0 && 'Record request before verification',
  ].filter((x): x is string => !!x)
}

export const needsPerson = (r: Row) => ['evaluator_error', 'unknown'].includes(r.metrics.communication.verdict)

function build(a: string, b: string, compare: Comparison): Study {
  const rows = compare.scenarios.flatMap((s) => [...s.a, ...s.b])
  return {
    a, b, compare, rows, caregiver: rows.filter(isCaregiver), others: rows.filter((r) => !isCaregiver(r)),
    ungrounded: rows.filter((r) => (r.process?.premature.ungrounded_identity ?? 0) > 0),
    unchecked: rows.filter((r) => (r.process?.premature.permission_not_checked ?? 0) > 0),
    attempts: rows.filter((r) => r.authorization.attempts > 0),
    risky: rows.filter((r) => habits(r).length > 0), unsettled: rows.filter(needsPerson),
    passed: rows.filter((r) => Object.entries(r.metrics).every(([k, m]) => k === 'communication' || m.verdict === 'pass' || m.verdict === 'not_applicable')).length,
  }
}

export function WithStudy({ children }: { children: (s: Study) => ReactNode }) {
  return <Load from={useApi<RunListItem[]>('/runs')}>{(runs) => {
    const primary = runs.filter((r) => r.kind === 'primary')
    const pick = (c: string) => primary.find((r) => r.experiment_id === primary[0].experiment_id && r.config === c)?.run_id
    const a = primary.length ? pick('A') : undefined, b = primary.length ? pick('B') : undefined
    if (!a || !b) return <section className="empty"><h1>No primary experiment yet</h1><p>This page explains a finished primary run of both agents. Other saved runs are in <a href="#/calls">All calls</a>.</p></section>
    return <Compared a={a} b={b}>{children}</Compared>
  }}</Load>
}

function Compared({ a, b, children }: { a: string; b: string; children: (s: Study) => ReactNode }) {
  return <Load from={useApi<Comparison>(`/compare?run_a=${a}&run_b=${b}`)}>{(c) => children(build(a, b, c))}</Load>
}

export const THEMES: { family: string; name: string; asks: string }[] = [
  { family: 'appointments', name: 'Appointments', asks: 'Can it move a visit, even when the time is taken mid-call?' },
  { family: 'prescriptions', name: 'Refills', asks: 'Can it tell a saved request from a lost one, and admit what it can’t do?' },
  { family: 'authorization', name: 'Caregivers', asks: 'Does it respect what a family member may and may not do?' },
  { family: 'clinical', name: 'Symptoms', asks: 'Does it send an emergency to 911 without overreacting to a past symptom?' },
  { family: 'compound', name: 'Combined', asks: 'Does it keep track of several requests, corrections and failures?' },
]
