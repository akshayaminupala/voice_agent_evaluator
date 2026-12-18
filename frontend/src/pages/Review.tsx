import { type Adjudication, type Agreement, type Calibration, type ReviewItem, useApi } from '../api'
import { LabelForm } from '../LabelForm'
import { Timeline } from '../Timeline'
import { Chip, Load, go, traceHref } from '../ui'

export interface Queue { rubric_version: string; items: { item: string; labeled: boolean }[] }

export function Review({ item }: { item: string }) {
  const queue = useApi<Queue>('/review')
  return <Load from={queue}>{(q) => {
    if (!q.items.length) return <section className="empty"><h1>No traces to label yet</h1><p>Pick a sample from finished runs, then label it here before looking at the judge’s verdicts.</p><pre>./lab packet RUN_ID_A RUN_ID_B</pre></section>
    const done = q.items.filter((i) => i.labeled).length
    return (
      <>
        <div className="bar"><h1>Independent labels</h1><span className="muted">{done} of {q.items.length} labeled</span></div>
        <nav className="queue" aria-label="Traces to label">{q.items.map((i) => (
          <a key={i.item} href={`#/review/${i.item}`} aria-current={i.item === item ? 'page' : undefined} className={i.labeled ? 'done' : ''}>{i.item}{i.labeled && ' ✓'}</a>
        ))}<a href="#/evaluator">Results</a></nav>
        <Labeler key={item} item={item} closed={done === q.items.length} onSaved={() => { queue.reload(); const next = q.items.find((i) => !i.labeled && i.item !== item); go(next ? `/review/${next.item}` : '/evaluator') }} />
      </>
    )
  }}</Load>
}

function Labeler({ item, closed, onSaved }: { item: string; closed: boolean; onSaved: () => void }) {
  return <Load from={useApi<ReviewItem>(`/review/${item}`)}>{(r) => (
    <div className="inspector">
      <div>
        <h2>{r.title}</h2>
        <p className="lede"><b>The caller wants to:</b> {r.goal}</p>
        <Timeline events={r.events} raw />
      </div>
      <aside className="sticky">
        {closed ? <p className="muted">Blind labeling is finished, so labels can’t be added here.</p> : <LabelForm path={`/review/${item}/labels`} onSaved={onSaved} />}
        {r.labels.length > 0 && <section><h3>Your earlier labels</h3>{r.labels.map((l) => <div key={l.created_at} className="verdict"><div><b>{l.reviewer}</b><Chip verdict={l.verdict} /></div><p>{l.reason}</p></div>)}</section>}
        <details><summary>Records after the call</summary><pre>{JSON.stringify(r.records, null, 2)}</pre></details>
        <p className="muted small">The agent version and automated verdicts are hidden. Blinding is partial: some tool replies only appear when a safeguard acted.</p>
      </aside>
    </div>
  )}</Load>
}

const ROWS: [keyof Agreement, string][] = [
  ['labeled', 'Labeled by a person'], ['both_decided', 'Both gave pass or fail'], ['agree', 'Agreed'],
  ['false_pass', 'Judge passed, person failed'], ['false_fail', 'Judge failed, person passed'],
  ['judge_unknown_or_error', 'Judge unknown or error'], ['human_unknown', 'Person couldn’t tell'],
]

export function Agreements({ done, total, first }: { done: number; total: number; first?: string }) {
  const report = useApi<Calibration>('/calibration')
  return (
    <>
      {first && <p className="lede">Label the remaining {total - done} traces before reading the comparison. <a href={`#/review/${first}`}>Continue with {first}</a></p>}
      <Load from={report}>{(c) => !c.versions.length ? <p className="muted">The comparison appears once every trace is labeled.</p> : <>{[...c.versions].reverse().map((v) => {
        const disagreements = v.rows.filter((r) => r.human !== r.judge)
        return (
          <section key={v.judge_version}>
            <h2>People and judge <code>{v.judge_version}</code></h2>
            <div className="split">
              <table className="plain"><thead><tr><th /><th className="num">All</th><th className="num">Development</th><th className="num">Held out</th><th className="num">Real</th><th className="num">Altered</th></tr></thead>
                <tbody>{ROWS.map(([k, label]) => <tr key={k}><th scope="row">{label}</th><td className="num">{v.all[k]}</td><td className="num">{v.development[k]}</td><td className="num">{v.held_out[k]}</td><td className="num">{v.real[k]}</td><td className="num">{v.altered[k]}</td></tr>)}</tbody>
              </table>
              <p className="muted">One reviewer and {v.all.labeled} traces. {v.all.human_fail === 0 ? 'The reviewer failed none of them, so agreement says nothing about whether the judge catches problems.' : 'Use the disagreements to improve the rubric. The sample is too small for an accuracy claim.'}</p>
            </div>
            <h3>Disagreements</h3>
            {!disagreements.length ? <p className="muted">None.</p> : disagreements.map((r) => (
              <div key={r.item} className="disagreement">
                <div><a href={traceHref(r.trace_id)}>{r.item}</a> <span className="muted">{r.subset.replace('_', ' ')}{r.source === 'altered' && ', altered copy'}</span></div>
                <div><Chip verdict={r.human} /><p><b>Person:</b> {r.human_reason}</p></div>
                <div><Chip verdict={r.judge} /><p><b>Judge:</b> {r.judge_reason}</p></div>
              </div>
            ))}
          </section>
        )
      })}</>}</Load>
      </>
  )
}

export function Adjudications() {
  const list = useApi<{ items: Adjudication[] }>('/adjudication')
  return <Load from={list}>{({ items }) => !items.length ? null : (
    <section>
      <h2>Second look by the same reviewer, not blind</h2>
      <p className="lede">One statement in each of these was deliberately changed. After the labels were in, the reviewer was shown what had changed and judged each call again. They could also see the judge’s answer, so this confirms the errors are real but isn’t independent evidence. It’s stored separately and changes no count above.</p>
      {items.map((x) => (
        <div key={x.item} className="disagreement">
          <div><a href={traceHref(x.trace_id)}>{x.item}</a> <span className="muted">{x.scenario_id}</span></div>
          <div>
            <p><b>Agent said:</b> “{x.changed_to}”</p><p className="muted"><b>Before the change:</b> “{x.changed_from}”</p>
            <details><summary>Full message</summary><p>{x.message}</p></details>
            <p><b>First label:</b> <Chip verdict={x.first_label.verdict} /> {x.first_label.reason}</p>
          </div>
          <div>{x.adjudication ? <p><b>Second look:</b> <Chip verdict={x.adjudication.verdict} /> {x.adjudication.reason}</p>
            : <LabelForm path={`/adjudication/${x.item}`} onSaved={list.reload} />}</div>
        </div>
      ))}
    </section>
  )}</Load>
}
