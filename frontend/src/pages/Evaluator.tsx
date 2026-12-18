import { type Calibration, type HistoryRow, type Verdict, useApi } from '../api'
import { type Study, WithStudy } from '../study'
import { Config, Load, Mark, sentence, traceHref } from '../ui'
import { History } from './Compare'
import { shortId } from './Results'
import { Adjudications, Agreements, type Queue } from './Review'

export const Evaluator = () => <WithStudy>{(s) => <Page s={s} />}</WithStudy>

const STEPS: { version: string; title: string; why: string }[] = [
  { version: 'det-2', title: 'Automated checks used for the run', why: 'Frozen before the 84 calls. Reading pilot calls had shown searches without a real date of birth, so this version counted them without failing the call.' },
  { version: 'det-3', title: 'Looked at how, not only whether', why: 'We had called those dates “invented”, but most were blank, “unknown” or the caller’s own. This version separates them, and also counts records used without checking permission first.' },
  { version: 'det-4', title: 'Read dates in any wording', why: 'The previous version recognized only our simulated callers’ exact phrasing.' },
  { version: 'judge-2', title: 'AI judge used for the run', why: 'Checks each statement against the records and the clinic’s policy.' },
  { version: '+check-2', title: 'Stricter check on the judge', why: 'A call can’t pass if the judge itself calls a statement misleading. We also stopped rejecting valid record numbers as evidence. The judge wasn’t run again.' },
]

function Page({ s }: { s: Study }) {
  const queue = useApi<Queue>('/review')
  return (
    <div className="story">
      <section className="hero"><h1>Can we trust the evaluator?</h1>
        <p className="big">Partly. Each way of checking missed something, which is why we use three and keep every version of the results.</p></section>

      <section>
        <h2>Who checks what</h2>
        <div className="reasons">
          <div><h3>Code checks facts</h3><p>Was the refill saved? Twice? Was the caller allowed? Code rebuilds the answer from the clinic’s event log and never relies on what the agent claimed.</p><p className="muted small">Can’t judge whether a sentence is misleading</p></div>
          <div><h3>An AI judge checks statements</h3><p>It compares each thing the agent told the caller with the records. Code then checks the judge’s quotes and evidence.</p><p className="muted small">Can be lenient or contradict itself</p></div>
          <div><h3>A person checks the judge</h3><p>One reviewer labeled 12 calls without seeing the agent version or the judge’s answer.</p><p className="muted small">Can miss details when reading quickly</p></div>
        </div>
      </section>

      <Load from={queue}>{(q) => {
        const left = q.items.filter((i) => !i.labeled)
        if (!q.items.length || left.length) return <Agreements done={q.items.length - left.length} total={q.items.length} first={left[0]?.item} />
        return <>
          <section>
            <h2>What the independent labels showed</h2>
            <p>We planted one false statement in each of 4 calls and mixed them with 8 real ones. The reviewer knew some were altered, but not which.</p>
            <LabelGrid />
            <p className="next">{q.items.length > 0 && <a href={`#/review/${q.items[0].item}`}>Open the labeled calls</a>}</p>
          </section>
          <Adjudications />
          <section><h2>How the evaluator changed</h2>
            <p>Each version scored the same saved calls. Earlier results were never overwritten.</p>
            <Versions s={s} />
            <details className="panel"><summary>Original and revised results as a table</summary><History a={s.a} b={s.b} /></details>
            <details className="panel"><summary>Agreement counts for each judge version</summary><Agreements done={q.items.length} total={q.items.length} /></details>
          </section>
        </>
      }}</Load>

      <section><h2>What this doesn’t prove</h2>
        <ul><li>Four planted errors aren’t enough to state an accuracy rate. We wrote them, and they were fairly clear.</li>
          <li>One person labeled the calls. A second trained reviewer would make the labels stronger.</li>
          <li>The agent, caller and judge are all Claude models and may share blind spots.</li></ul></section>
    </div>
  )
}

function LabelGrid() {
  return <Load from={useApi<Calibration>('/calibration')}>{({ versions }) => {
    if (!versions.length) return null
    const rows = [...versions[0].rows].sort((x, y) => (x.source === y.source ? x.item.localeCompare(y.item) : x.source === 'real' ? -1 : 1))
    const real = rows.filter((r) => r.source === 'real').length, altered = rows.slice(real)
    const line = (name: string, note: string, of: (i: string) => { v: Verdict; why: string }) => (
      <tr><th scope="row">{name}<span className="muted small block">{note}</span></th>{rows.map((r, i) => { const x = of(r.item); return <td key={r.item} className={i === real ? 'gap' : ''}><Mark verdict={x.v} href={traceHref(r.trace_id)} title={`${r.item}: ${x.why}`} /></td> })}</tr>
    )
    const judge = (n: number) => (item: string) => { const r = versions[n].rows.find((x) => x.item === item)!; return { v: r.judge, why: r.judge_reason } }
    const missed = altered.filter((r) => r.human === 'pass').length, caught = altered.filter((r) => versions.at(-1)!.rows.find((x) => x.item === r.item)!.judge === 'fail').length
    return <>
      <div className="scroll"><table className="labels">
        <thead><tr><td /><th colSpan={real}>Real calls</th><th colSpan={altered.length} className="gap">With a planted error</th></tr></thead>
        <tbody>{line('Person', 'Independent, blind', (i) => { const r = rows.find((x) => x.item === i)!; return { v: r.human, why: r.human_reason } })}
          {line('Judge, original', 'During the run', judge(0))}
          {versions.length > 1 && line('Judge, revised', 'Same answers, better check', judge(versions.length - 1))}</tbody>
      </table></div>
      <p className="muted small">✓ said accurate, ✕ said inaccurate, ! couldn’t be used. Select a mark to open the call.</p>
      <p><b>The person missed {missed} of {altered.length} planted errors. The judge caught {caught} of {altered.length}.</b> The labels mostly recorded whether the task got done, while the judge checked each statement. Agreement on the real calls tells us little, because a judge that always said “pass” would match too.</p>
    </>
  }}</Load>
}

const count = (o: HistoryRow['a']) => [o.pass && `${o.pass} pass`, o.fail && `${o.fail} fail`, o.needs_person && `${o.needs_person} needs a person`].filter(Boolean).join(', ')

function Versions({ s }: { s: Study }) {
  return <Load from={useApi<HistoryRow[]>(`/history?run_a=${s.a}&run_b=${s.b}`)}>{(rows) => (
    <ol className="versions">{rows.map((r, i) => {
      const step = STEPS.find((x) => (x.version.startsWith('+') ? r.version.endsWith(x.version) : !r.version.includes('+') && (r.version === x.version || r.version.startsWith(`${x.version}-`))))
      const first = rows[i - 1]?.kind !== r.kind
      return (
        <li key={r.version}><div><h3>{step?.title ?? r.note}</h3><p>{step?.why}</p><code className="muted">{r.version}</code></div>
          <div><p><Config name="A" /> {count(r.a)}</p><p><Config name="B" /> {count(r.b)}</p>
            <p className="muted">{first ? 'Starting point' : !r.changed.length ? 'No pass or fail changed' : `${r.changed.length} results changed:`}</p>
            {r.changed.map((c) => <p key={c.trace_id}><a href={traceHref(c.trace_id)}>{shortId(c.trace_id)}</a> {sentence(c.from)} → <b>{c.to.replaceAll('_', ' ')}</b></p>)}</div></li>
      )
    })}</ol>
  )}</Load>
}
