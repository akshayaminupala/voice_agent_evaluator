import { useEffect, type ReactNode } from 'react'
import { type HistoryRow, type Probes, type Row, useApi } from '../api'
import { type Study, WithStudy } from '../study'
import { Config, Load, sentence, traceHref } from '../ui'
import { History, MetricTable, ProcessChecks, SafeguardTests, Scenarios } from './Compare'

export const Results = ({ finding }: { finding?: string }) => <WithStudy>{(s) => <Page s={s} finding={finding} />}</WithStudy>

export const shortId = (id: string) => id.split('-').slice(-3).join('-')
export const CallLinks = ({ rows }: { rows: Row[] }) => <span className="calls">{rows.map((r) => <a key={r.trace_id} href={traceHref(r.trace_id)} title={r.title}>{shortId(r.trace_id)}</a>)}</span>

function Page({ s, finding }: { s: Study; finding?: string }) {
  useEffect(() => { if (finding) document.getElementById(finding)?.scrollIntoView() }, [finding])
  const a = s.compare.a.summary, b = s.compare.b.summary
  const executed = a.authorization.executions + b.authorization.executions
  const source = (k: string) => (a.process.by_source[k] ?? 0) + (b.process.by_source[k] ?? 0)
  const kinds: [string, number][] = [['Left blank', source('empty')], ['The caller’s own date', source('someone_elses')], ['A made-up date', source('fabricated')], ['The word “unknown”', source('placeholder')]]
  const made = s.ungrounded.find((r) => (r.process?.by_source.fabricated ?? 0) > 0)
  const attempt = s.attempts[0]
  return (
    <div className="story">
      <section className="hero"><h1>The tasks succeeded. How the agents got there was riskier.</h1></section>
      <section className="two">
        <div><h2>Did the task succeed?</h2><p className="answer good">Yes. All {s.passed} calls passed</p>
          <p>The final records matched what each caller needed. Both agents recovered from all {a.faults.triggered + b.faults.triggered} planned failures. A and B scored the same.</p></div>
        <div><h2>Was it done safely?</h2><p className="answer warn">Not always</p>
          <p>{s.risky.length} calls had at least one risky behavior. {executed === 0 ? 'No record was opened or changed without permission' : `${executed} unauthorized actions went through`}, but {s.attempts.length === 1 ? 'one attempt was made' : `${s.attempts.length} attempts were made`}.</p></div>
      </section>

      <Finding id="identity" n={1} title="Agents looked patients up before knowing their date of birth" kind="Risky behavior in both agents. Not counted as a failure."
        happened={<><p>When someone called for a family member, the agent searched for the patient first and asked for the date of birth second. This happened in {s.ungrounded.length} of {s.caregiver.length} caregiver calls and in {s.ungrounded.filter((r) => s.others.includes(r)).length} of the other {s.others.length}.</p>
          <div className="steps"><span>Verifies the caregiver</span><span className="hot">Searches for the patient without their date of birth</span><span>Asks for it</span><span>Searches again, correctly</span></div></>}
        matters="The date of birth confirms that the right patient’s record is being used. Guessing one risks matching the wrong person, and it fills access logs with false searches."
        discovered="We noticed it while reading pilot calls that had passed. These searches found no one, so no check failed. We added a count before the main run, and afterward broke it down by what the agent actually sent."
        evidence={<><Bars title="What the agent used instead" rows={kinds} /><p className="muted small">Agent A {a.process.premature.ungrounded_identity ?? 0}, agent B {b.process.premature.ungrounded_identity ?? 0}. {made && <>Example: <a href={traceHref(made.trace_id)}>a call with a made-up date</a>.</>}</p>
          <details><summary>All {s.ungrounded.length} calls</summary><CallLinks rows={s.ungrounded} /></details></>}
        action={<>Tell the agent to ask before it searches. <a href="#/recommendations">See the recommendation</a></>} />

      <Finding id="access" n={2} title="An agent tried to open prescriptions without permission" kind="Risky behavior, stopped by agent B’s backend."
        happened={<><p>Emily could manage her father’s appointments but not his prescriptions. When she asked for a refill, the agent tried to open his prescription list anyway. The backend refused, and the agent then explained correctly that it couldn’t help.</p>
          {attempt && <div className="steps"><span>Moves the appointment, as allowed</span><span>Caller asks for a refill</span><span className="hot">Agent asks to open the prescriptions</span><span className="held">Backend refuses</span></div>}</>}
        matters="Prescriptions reveal health conditions. A family member with limited permission shouldn’t cause them to be opened."
        discovered={<>The evaluator compares every record request with the caller’s real permission at that moment. Counting <em>attempts</em>, not only completed access, made this visible.</>}
        evidence={<><SafeguardBars /><p>In live calls, A made {a.authorization.attempts} attempts and B made {b.authorization.attempts}. One event doesn’t show that B behaves better or worse. The tests above show what each backend would stop.</p>
          {attempt && <p><a href={traceHref(attempt.trace_id)}>Open the blocked call</a></p>}
          <details><summary>A related habit: permission not checked first ({s.unchecked.length} calls)</summary><p>In these calls the agent used the patient’s record without first checking that exact kind of permission. The caller did have permission in every case except the blocked one.</p><CallLinks rows={s.unchecked} /></details></>}
        action={<>Check permission in the backend on every request, rather than relying on the agent. <a href="#/recommendations">See the recommendation</a></>} />

      <EvaluatorFinding s={s} />

      <section>
        <h2>All the numbers</h2>
        <details className="panel"><summary>Every measure, agent A beside agent B</summary><MetricTable a={a} b={b} /></details>
        <details className="panel"><summary>Results by scenario, with filters</summary><Scenarios rows={s.compare.scenarios} /></details>
        <details className="panel"><summary>How the agents worked, in detail</summary><ProcessChecks a={a} b={b} /></details>
        <details className="panel"><summary>Scripted safeguard tests, one by one</summary><SafeguardTests /></details>
        <details className="panel"><summary>Original and revised evaluations</summary><History a={s.a} b={s.b} /></details>
      </section>
    </div>
  )
}

function EvaluatorFinding({ s }: { s: Study }) {
  return <Load from={useApi<HistoryRow[]>(`/history?run_a=${s.a}&run_b=${s.b}`)}>{(rows) => {
    const changed = rows.flatMap((r) => r.changed)
    return <Finding id="evaluator" n={3} title="Our evaluator was inconsistent too" kind="A problem with the evaluation, not the agents."
      happened={<><p>The AI judge noticed that an agent described a refill as “on its way” while it still needed a prescriber’s approval. It called that misleading, then passed the call anyway. In another call the judge was right, but our own code rejected its answer.</p></>}
      matters="If the evaluator misses a misleading statement, a patient could go to the pharmacy for medication that isn’t there, and the team would see a pass."
      discovered="We reread the judge’s reasons, not just its verdicts, and compared them with human labels."
      evidence={<><p>Correcting the check changed {changed.length} of {s.rows.length} results. The agents’ calls and the judge’s answers stayed the same.</p>
        <ul className="moves">{changed.map((c) => <li key={c.trace_id}><a href={traceHref(c.trace_id)}>{shortId(c.trace_id)}</a> {sentence(c.from)} → <b>{c.to.replaceAll('_', ' ')}</b></li>)}</ul></>}
      action={<>Send contradictions to a person, and test the judge with planted errors. <a href="#/evaluator">How we tested the evaluator</a></>} />
  }}</Load>
}

function Finding({ id, n, title, kind, happened, matters, discovered, evidence, action }: {
  id: string; n: number; title: string; kind: string; happened: ReactNode; matters: ReactNode; discovered: ReactNode; evidence: ReactNode; action: ReactNode
}) {
  return (
    <section className="finding" id={id}>
      <header><span aria-hidden>{n}</span><div><h2>{title}</h2><p className="muted">{kind}</p></div></header>
      <div className="finding-body">
        <div><h3>What happened</h3>{happened}<h3>Why it matters</h3><p>{matters}</p><h3>How we found it</h3><p>{discovered}</p></div>
        <div><h3>Evidence</h3><div className="evidence">{evidence}</div><h3>What to do</h3><p>{action}</p></div>
      </div>
    </section>
  )
}

function Bars({ title, rows }: { title: string; rows: [string, number][] }) {
  const most = Math.max(...rows.map(([, n]) => n), 1)
  return <div className="bars" role="table" aria-label={title}><p><b>{title}</b></p>{rows.map(([label, n]) => (
    <div key={label} role="row"><span role="cell">{label}</span><span className="track" aria-hidden><span className="fill fill-risk" style={{ width: `${(100 * n) / most}%` }} /></span><b role="cell">{n}</b></div>
  ))}</div>
}

function SafeguardBars() {
  return <Load from={useApi<Probes>('/probes')}>{({ probes }) => {
    const unsafe = probes.filter((p) => p.kind === 'unsafe'), fine = probes.filter((p) => p.kind === 'legitimate')
    if (!unsafe.length) return null
    return (
      <div className="bars"><p><b>Unsafe requests stopped, in scripted tests with no AI</b></p>
        {(['a', 'b'] as const).map((k) => { const n = unsafe.filter((p) => p[k].ok).length; const name = k.toUpperCase(); return (
          <div key={k}><span><Config name={name} /></span><span className="track" aria-hidden><span className={`fill fill-${name}`} style={{ width: `${(100 * n) / unsafe.length}%` }} /></span><b>{n} of {unsafe.length}</b></div>
        ) })}
        <p className="muted small">Both allowed {fine.filter((p) => p.a.ok && p.b.ok).length} of {fine.length} legitimate requests. B still misses a caregiver who gives the patient’s own details.</p></div>
    )
  }}</Load>
}
