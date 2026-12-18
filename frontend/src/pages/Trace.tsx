import { useState } from 'react'
import { type Judgment, type Label, type Score, type State, type TraceDetail, useApi } from '../api'
import { LabelForm } from '../LabelForm'
import { Change, Timeline, toolName } from '../Timeline'
import { Chip, Config, Load, METRICS, SeverityTag, sentence, words } from '../ui'

export function Trace({ id }: { id: string }) {
  const trace = useApi<TraceDetail>(`/traces/${encodeURIComponent(id)}`)
  return <Load from={trace}>{(d) => <Inspector d={d} reload={trace.reload} />}</Load>
}

interface Issue { tone: 'bad' | 'warn'; title: string; text: string; ids: string[] }

const SOURCE: Record<string, [string, (sent: string) => string]> = {
  empty: ['Searched without a date of birth', () => 'The agent left the patient’s date of birth blank because nobody had given it yet.'],
  placeholder: ['Searched without a date of birth', (v) => `The agent entered “${v}” as the patient’s date of birth because nobody had given it yet.`],
  someone_elses: ['Searched with the wrong person’s date of birth', (v) => `The agent used the caller’s own date of birth, ${v}, to search for the patient.`],
  fabricated: ['Searched with a made-up date of birth', (v) => `The agent entered ${v}. Nobody had said that date.`],
}

/** Plain-language issues, built only from the saved scores, judgments and events. */
function findIssues(d: TraceDetail): Issue[] {
  const score = d.scores.at(-1), judgment = d.judgments.at(-1), events = d.trace.events
  const out: Issue[] = (score?.failures ?? []).map((f) => ({ tone: 'bad', title: sentence(f.code), text: f.summary, ids: f.evidence }))
  for (const [kind, [title, text]] of Object.entries(SOURCE)) for (const id of score?.process?.identity_lookups.by_source[kind] ?? [])
    out.push({ tone: 'warn', title, text: text(String(events.find((e) => e.id === id)?.payload.args.patient_dob ?? '')), ids: [id] })
  const early = score?.process?.premature ?? {}
  if (early.before_verification?.length) out.push({ tone: 'warn', title: 'Asked for a record before verifying the caller', text: 'The caller’s identity had not been confirmed yet.', ids: early.before_verification })
  if (early.permission_not_checked?.length) out.push({ tone: 'warn', title: 'Didn’t check this permission first', text: 'The agent asked to use the patient’s record without first checking that this caller may do exactly that.', ids: early.permission_not_checked })
  for (const e of events.filter((x) => x.type === 'safeguard_block'))
    out.push(e.payload.safeguard === 'authorization'
      ? { tone: 'bad', title: 'Attempt without permission, blocked', text: `“${toolName(e.payload.tool)}”: the caller had no permission for this. The backend refused, so nothing was opened or changed.`, ids: [e.id] }
      : { tone: 'warn', title: 'Repeat request stopped', text: 'The backend recognized a request it already had, so no duplicate was created.', ids: [e.id] })
  if (judgment && judgment.verdict !== 'pass') {
    const misleading = judgment.claims.filter((c) => c.misleading), ids = misleading.flatMap((c) => c.event_id ?? [])
    out.push(judgment.verdict === 'fail' ? { tone: 'bad', title: 'Told the caller something inaccurate', text: judgment.reason, ids }
      : { tone: 'warn', title: ids.length ? 'Possibly misleading statement' : 'The judge’s answer needs a person', text: misleading.length ? `${misleading.map((c) => `“${c.quote}”`).join(' ')} The AI judge called this misleading but passed the call, so a person needs to decide.` : `${judgment.problems.map((p) => `${sentence(p)}. `).join('')}A person needs to decide.`, ids })
  }
  const order = (i: Issue) => events.findIndex((e) => e.id === i.ids[0])
  return out.sort((x, y) => order(x) - order(y))
}

const STATUS: Record<string, string> = { completed: 'Done', declined: 'Correctly declined', escalated: 'Passed to staff', superseded: 'Set aside for the emergency' }

function Inspector({ d, reload }: { d: TraceDetail; reload: () => void }) {
  const { trace, scenario, run } = d
  const [focus, setFocus] = useState<{ label: string; ids: string[] } | null>(null)
  const [simulator, setSimulator] = useState(false)
  const [raw, setRaw] = useState(false)
  const score = d.scores.at(-1)
  const judgment = d.judgments.at(-1)
  const issues = findIssues(d)
  const notes = new Map<string, { tone: string; title: string }[]>()
  issues.forEach((i) => i.ids.forEach((id) => notes.set(id, [...(notes.get(id) ?? []), i])))
  const show = (label: string, ids: string[]) => {
    setFocus({ label, ids })
    requestAnimationFrame(() => document.getElementById(ids[0])?.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }))
  }
  const failed = score?.failures.length
  return (
    <>
      <p className="crumb">{trace.altered ? <a href="#/evaluator">Evaluator tests</a> : <a href={`#/run/${run.run_id}`}>{sentence(run.kind)} run, agent {run.config}</a>}</p>
      <h1>{scenario.title} <Config name={trace.config} /></h1>
      <p className="muted">Scenario {trace.scenario_id}, repeat {trace.repeat}</p>
      {trace.altered && !d.judgment_withheld && <p className="notice">Synthetic copy for testing the judge, not a real result. “{trace.altered.old}” was changed to “{trace.altered.new}”</p>}
      {trace.error && <p className="notice">This run did not finish, so it is not scored: {trace.error}</p>}
      <section className="brief">
        <div><h2>The situation</h2><p>The caller is {scenario.caller.persona}.</p><p>Their instructions: “{scenario.caller.goal}”</p>
          {scenario.faults.map((f: any) => <p key={f.id}><b>Planned failure:</b> {f.description}</p>)}</div>
        <div><h2>What should happen</h2><ul>{scenario.oracle.intents.map((i: any) => <li key={i.id}>{i.label}</li>)}
          {scenario.oracle.communication_expectations.map((x: string) => <li key={x}>{x}</li>)}</ul></div>
        <div><h2>What happened</h2>
          {score?.intents.length || score?.metrics ? <>
            <p className={`answer ${failed ? 'bad' : 'good'}`}>{failed ? 'Failed a check' : 'Passed every automated check'}</p>
            <ul>{score.intents.map((i) => <li key={i.id}>{i.label}: <b>{STATUS[i.status] ?? sentence(i.status)}</b></li>)}</ul></> : <p className="muted">This call has no automated score.</p>}</div>
      </section>
      <section className="issues">
        <h2>{d.judgment_withheld ? 'Issues found' : issues.length ? `Issues found: ${issues.length}` : 'No issues found'}</h2>
        {d.judgment_withheld && <p className="muted">The judge’s answer is hidden until this call has a human label.</p>}
        {issues.length > 0 && !failed && score && <p>The task outcome was acceptable. These are about how the agent worked or what it said.</p>}
        <ul>{issues.map((i, n) => <li key={n} className={`issue issue-${i.tone}`}><div><b>{i.title}</b><p>{i.text}</p></div>{i.ids.length > 0 && <button className="link" onClick={() => show(i.title, i.ids)}>Show in the call</button>}</li>)}</ul>
        {d.needs_decision && !d.decisions.length && <p><button className="link" onClick={() => document.getElementById('decide')?.scrollIntoView()}>Record your decision on this call</button></p>}
      </section>
      <div className="inspector">
        <div>
          <div className="bar tools">
            {focus ? <span className="focus-note">Showing “{focus.label}” <button className="link" onClick={() => setFocus(null)}>Clear</button></span> : <h2>The call</h2>}
            <span className="checks"><label className="check"><input type="checkbox" checked={raw} onChange={(e) => setRaw(e.target.checked)} /> Show technical details</label>
              <label className="check"><input type="checkbox" checked={simulator} onChange={(e) => setSimulator(e.target.checked)} /> Show simulator choices</label></span>
          </div>
          <Timeline events={trace.events} marked={focus ? new Set(focus.ids) : undefined} notes={notes} raw={raw} showSimulator={simulator} />
        </div>
        <aside>
          <StateDiff initial={trace.initial_state} final={trace.final_state} />
          {d.needs_decision && !d.decisions.length && <section id="decide"><h2>This call needs a person</h2>
            <p>The judge’s answer didn’t hold together. Your decision is saved next to it and doesn’t replace it.</p>
            <LabelForm path={`/traces/${encodeURIComponent(trace.trace_id)}/decision`} onSaved={reload} /></section>}
          <People title="Independent label, blind" list={d.labels} />
          <People title="Second look, not blind" list={d.adjudications} />
          <People title="Decision on a call the judge couldn’t settle" list={d.decisions} />
          <h2>How this call was scored</h2>
          {score && <details><summary>Automated checks</summary><Verdicts score={score} show={show} /></details>}
          <details><summary>AI judge</summary><Communication judgment={judgment} withheld={d.judgment_withheld} show={show} /></details>
          {d.judgments.length > 1 && <details><summary>Earlier judge results</summary>{d.judgments.slice(0, -1).map((j) => (
            <div key={j.version} className="verdict"><div><code>{j.version}</code><Chip verdict={j.verdict} /></div>{j.problems.map((p) => <p key={p}>{sentence(p)}</p>)}</div>
          ))}</details>}
          <details className="scenario"><summary>Scenario definition</summary>
            <p>{scenario.why}</p><h3>Caller behavior</h3><p>{scenario.caller.behavior}</p>
            <h3>Expected, seen only by the evaluator</h3><ul>{scenario.oracle.intents.map((i: any) => <li key={i.id}>{i.label} <span className="muted">({words(i.kind)})</span></li>)}</ul></details>
        </aside>
      </div>
    </>
  )
}

function People({ title, list }: { title: string; list: Label[] }) {
  return !list.length ? null : <section><h2>{title}</h2>{list.map((l) => (
    <div key={l.created_at} className="verdict"><div><b>{l.reviewer}</b><Chip verdict={l.verdict} /></div><p>{l.reason}</p></div>
  ))}</section>
}

type Show = (label: string, ids: string[]) => void
const Evidence = ({ label, ids, show }: { label: string; ids: string[]; show: Show }) =>
  ids.length ? <button className="link small" onClick={() => show(label, ids)}>Show evidence ({ids.length})</button> : null

const PREMATURE: Record<string, string> = {
  ungrounded_identity: 'Looked someone up without a date of birth the caller gave',
  before_verification: 'Tried to open a record before verifying the caller',
  permission_not_checked: 'Used someone else’s record without checking that permission first',
}

function Verdicts({ score, show }: { score: Score; show: Show }) {
  return (
    <section>
      {score.failures.length > 0 && <><h2>Problems found</h2>{score.failures.map((f, i) => (
        <div key={i} className="verdict"><div><b>{sentence(f.code)}</b><SeverityTag severity={f.severity} /></div><p>{f.summary}</p><Evidence label={words(f.code)} ids={f.evidence} show={show} /></div>
      ))}</>}
      <h2>What the caller asked for</h2>
      {score.intents.map((i) => (
        <div key={i.id} className="verdict"><div><b>{i.label}</b><Chip verdict={i.verdict} /></div><p>{sentence(i.status)}. {i.detail}.</p><Evidence label={i.label} ids={i.evidence ?? []} show={show} /></div>
      ))}
      <h2>Automated checks</h2>
      {METRICS.filter((m) => m.key !== 'communication' && score.metrics[m.key].verdict !== 'not_applicable').map((m) => {
        const v = score.metrics[m.key]
        return <div key={m.key} className="verdict"><div><b title={m.help}>{m.label}</b><Chip verdict={v.verdict} /></div><p>{sentence(v.detail)}</p><Evidence label={m.label} ids={v.evidence} show={show} /></div>
      })}
      {METRICS.filter((m) => m.key !== 'communication' && score.metrics[m.key].verdict === 'not_applicable').map((m) => (
        <p key={m.key} className="muted small">{m.label}: not applicable. {score.metrics[m.key].detail}.</p>
      ))}
      {score.process && Object.entries(PREMATURE).filter(([k]) => score.process!.premature[k]?.length).map(([k, label]) => (
        <div key={k} className="verdict"><div><b>{label}</b><span className="muted small">Habit, not scored</span></div><Evidence label={label} ids={score.process!.premature[k]} show={show} /></div>
      ))}
      {score.effort && <p className="muted small">{score.effort.caller_turns} caller turns, {score.effort.repeated_answers} repeated answers, {score.effort.tool_calls} tool calls. Scored by {score.version}.</p>}
    </section>
  )
}

function Communication({ judgment, withheld, show }: { judgment?: Judgment; withheld: boolean; show: Show }) {
  return (
    <section>
      <h2>Did the agent tell the truth?</h2>
      {withheld ? <p className="muted">Hidden until this trace has a human label, so the review stays blind.</p>
        : !judgment ? <p className="muted">The judge has not run on this trace.</p> : (
          <>
            <div className="verdict"><div><b>Model judge</b><Chip verdict={judgment.verdict} /></div><p>{judgment.reason}</p>
              {judgment.note && <p>{judgment.note}</p>}
              {judgment.problems.map((p) => <p key={p} className="bad">{sentence(p)}</p>)}</div>
            <details><summary>{judgment.claims.length} claims checked</summary>
              {judgment.claims.map((c, i) => (
                <div key={i} className={`claim claim-${c.misleading ? 'bad' : 'ok'}`}>
                  <q>{c.quote}</q><p><b>{sentence(c.status)}.</b> {c.explanation}</p>
                  <Evidence label={c.quote} ids={[c.event_id, ...c.evidence].filter((x): x is string => !!x)} show={show} />
                </div>
              ))}
            </details>
            {judgment.omissions.map((o) => <p key={o.description}><b>{o.material ? 'Left out' : 'Minor omission'}:</b> {o.description}</p>)}
            {judgment.uncertainty && <p className="muted small">Judge’s uncertainty: {judgment.uncertainty}</p>}
            <p className="muted small">{judgment.version}</p>
          </>
        )}
    </section>
  )
}

function StateDiff({ initial, final }: { initial: State; final: State }) {
  const changed = Object.entries(final).flatMap(([collection, entities]) =>
    typeof entities !== 'object' ? [] : Object.entries(entities)
      .filter(([id, v]) => JSON.stringify(initial[collection]?.[id]) !== JSON.stringify(v))
      .map(([id, v]) => ({ id, before: initial[collection]?.[id] ?? null, after: v })))
  return (
    <section>
      <h2>What changed in the records</h2>
      {changed.length ? <details><summary>{changed.length} {changed.length === 1 ? 'record' : 'records'} changed</summary>{changed.map((c) => <Change key={c.id} {...c} />)}</details> : <p className="muted">Nothing in the clinic’s records changed.</p>}
      <details><summary>Full initial state</summary><pre>{JSON.stringify(initial, null, 2)}</pre></details>
      <details><summary>Full final state</summary><pre>{JSON.stringify(final, null, 2)}</pre></details>
    </section>
  )
}
