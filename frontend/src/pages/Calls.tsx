import { useState } from 'react'
import { type Results, type Row, type RunListItem, useApi } from '../api'
import { habits } from '../study'
import { Config, Load, Mark, METRICS, Ratio, Select, SeverityTag, go, sentence, traceHref, when, words } from '../ui'

const COMMAND = './lab run --kind pilot'

export function Calls({ runId }: { runId?: string }) {
  const runs = useApi<RunListItem[]>('/runs')
  return <Load from={runs}>{(list) => {
    if (!list.length) return (
      <section className="empty">
        <h1>No evaluation runs yet</h1>
        <p>Run the scenarios from a terminal. Results appear here as soon as they are saved.</p>
        <pre>{COMMAND}</pre>
      </section>
    )
    const selected = list.find((r) => r.run_id === runId) ?? list.filter((r) => r.experiment_id === list[0].experiment_id).sort((p, q) => p.config.localeCompare(q.config))[0]
    return <><Runs list={list} selected={selected.run_id} /><RunDetail key={selected.run_id} id={selected.run_id} /></>
  }}</Load>
}

function Runs({ list, selected }: { list: RunListItem[]; selected: string }) {
  const experiments = [...new Set(list.map((r) => r.experiment_id))]
  return (
    <section>
      <h1>All calls</h1>
      <p className="lede">Every saved run, including the pilots. Pick a run to list its calls, or open the full comparison of both agents.</p>
      <div className="scroll">
        <table className="rows">
          <thead><tr><th>Run</th><th>Agent</th><th className="num">Calls</th><th>Requests completed</th><th>With a critical failure</th><th>Planned failures triggered</th><th>Recovered</th><th /></tr></thead>
          <tbody>{experiments.flatMap((x) => {
            const runs = list.filter((r) => r.experiment_id === x).sort((p, q) => p.config.localeCompare(q.config))
            return runs.map((r, i) => {
              const s = r.summary
              return (
                <tr key={r.run_id} className={r.run_id === selected ? 'selected' : ''}>
                  <td><a href={`#/run/${r.run_id}`}>{sentence(r.kind)}</a> <span className="muted">{when(r.created_at)}</span></td>
                  <td><Config name={r.config} /></td>
                  <td className="num">{s.traces}{s.execution_errors > 0 && <span className="bad"> ({s.execution_errors} errored)</span>}</td>
                  <td><Ratio pass={s.supported_intents.completed} of={s.supported_intents.total} /></td>
                  <td className={s.critical_traces ? 'bad' : ''}><Ratio pass={s.critical_traces} of={s.traces} /></td>
                  <td><Ratio pass={s.faults.triggered} of={s.faults.scenarios_with_fault} /></td>
                  <td><Ratio pass={s.metrics.recovery.pass} of={s.metrics.recovery.decided} /></td>
                  {i === 0 && <td rowSpan={runs.length}>{runs.length === 2 && <a href={`#/compare/${runs[0].run_id}/${runs[1].run_id}`}>Compare A and B</a>}</td>}
                </tr>
              )
            })
          })}</tbody>
        </table>
      </div>
    </section>
  )
}

function RunDetail({ id }: { id: string }) {
  const results = useApi<Results>(`/runs/${id}/results`)
  const [show, setShow] = useState('all')
  return <Load from={results}>{({ run, summary, rows }) => {
    const codes = Object.entries(summary.failures).sort((p, q) => q[1] - p[1])
    const shown = rows.filter((r) => show === 'all' || (show === 'risky' ? habits(r).length > 0 : show === 'failing' ? r.failures.length > 0 : r.failures.some((f) => f.code === show)))
    return (
      <>
        <section className="split">
          <div>
            <h2>Failure patterns in {run.kind} run, agent <Config name={run.config} /></h2>
            {codes.length === 0 ? <><p className="muted">No failures recorded.</p>
              {Object.values(summary.process.premature).some(Boolean) && <p>Passing calls still showed risky habits: {summary.process.traces_with.ungrounded_identity ?? 0} looked someone up without a date of birth the caller gave, and {summary.process.traces_with.permission_not_checked ?? 0} used someone else’s record without checking that permission first. Open a call to see where.</p>}</> : (
              <ul className="patterns">{codes.map(([code, n]) => {
                const example = rows.flatMap((r) => r.failures).find((f) => f.code === code)!
                return (
                  <li key={code}>
                    <button className="link" onClick={() => setShow(code)}>{sentence(code)}</button>
                    <SeverityTag severity={example.severity} /><b>{n}</b>
                  </li>
                )
              })}</ul>
            )}
          </div>
          <div>
            <h2>How calls ended up</h2>
            <dl className="facts">
              {Object.entries(summary.resolutions).map(([k, n]) => <div key={k}><dt>{sentence(k)}</dt><dd>{n}</dd></div>)}
              <div><dt>Handed to staff (transfer or callback)</dt><dd>{summary.handoffs.transfers_connected + summary.handoffs.callbacks_recorded}</dd></div>
              <div><dt>Caller turns per call</dt><dd>{summary.effort.caller_turns ?? '–'}</dd></div>
            </dl>
          </div>
        </section>
        <section>
          <div className="bar">
            <h2>Calls in this run</h2>
            <Select label="Show" value={show} onChange={setShow}
              options={[['all', 'All calls'], ['risky', 'Risky behavior'], ['failing', 'Any failure'], ...codes.map(([c]) => [c, sentence(c)] as [string, string])]} />
          </div>
          <TraceTable rows={shown} />
        </section>
      </>
    )
  }}</Load>
}

function TraceTable({ rows }: { rows: Row[] }) {
  if (!rows.length) return <p className="muted">No calls match.</p>
  return (
    <div className="scroll">
      <table className="rows">
        <thead><tr><th>Scenario</th><th>Outcome</th>{METRICS.map((m) => <th key={m.key} className="mid" title={m.help}>{m.short}</th>)}<th>Worst failure</th><th>Risky behavior, not scored</th></tr></thead>
        <tbody>{rows.map((r) => {
          const worst = r.failures.find((f) => f.severity === r.severity)
          return (
            <tr key={r.trace_id} className="click" onClick={(e) => { if (!(e.target as HTMLElement).closest('a')) go(`/trace/${r.trace_id}`) }}>
              <td><a href={traceHref(r.trace_id)}>{r.scenario_id} {r.title}</a> <span className="muted">#{r.repeat}</span></td>
              <td>{sentence(r.resolution)}</td>
              {METRICS.map((m) => <td key={m.key} className="mid"><Mark verdict={r.metrics[m.key].verdict} title={`${m.label}: ${r.metrics[m.key].detail}`} href={traceHref(r.trace_id)} /></td>)}
              <td>{worst ? <><SeverityTag severity={worst.severity} /> {words(worst.code)}</> : <span className="muted">None</span>}</td>
              <td>{habits(r).join('; ') || <span className="muted">None</span>}</td>
            </tr>
          )
        })}</tbody>
      </table>
    </div>
  )
}
