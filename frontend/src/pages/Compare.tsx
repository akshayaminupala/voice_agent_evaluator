import { useState } from 'react'
import { type Comparison, type HistoryRow, type Outcomes, type Probes, type Row, type RunListItem, type ScenarioRow, type Summary, useApi } from '../api'
import { Config, Load, Mark, METRICS, Select, go, sentence, traceHref, when } from '../ui'

export function Compare({ a, b }: { a?: string; b?: string }) {
  const runs = useApi<RunListItem[]>('/runs')
  return <Load from={runs}>{(list) => {
    const pairs = [...new Set(list.map((r) => r.experiment_id))]
      .map((x) => ['A', 'B'].map((c) => list.find((r) => r.experiment_id === x && r.config === c)))
      .filter((p): p is [RunListItem, RunListItem] => !!p[0] && !!p[1])
    if (!pairs.length) return <section className="empty"><h1>Nothing to compare yet</h1><p>A comparison needs one run of each configuration. Running both together keeps everything else the same.</p><pre>./lab run --configs A,B</pre></section>
    const chosen = pairs.find(([x, y]) => x.run_id === a && y.run_id === b) ?? pairs[0]
    return (
      <>
        <div className="bar">
          <h1>Full comparison: agent <Config name="A" /> and agent <Config name="B" /></h1>
          <Select label="Experiment" value={chosen[0].run_id}
            onChange={(id) => { const p = pairs.find(([x]) => x.run_id === id)!; go(`/compare/${p[0].run_id}/${p[1].run_id}`) }}
            options={pairs.map(([x]) => [x.run_id, `${sentence(x.kind)}, ${when(x.created_at)}`])} />
        </div>
        <Body key={chosen[0].run_id} a={chosen[0].run_id} b={chosen[1].run_id} />
      </>
    )
  }}</Load>
}

function Body({ a, b }: { a: string; b: string }) {
  return <Load from={useApi<Comparison>(`/compare?run_a=${a}&run_b=${b}`)}>{(c) => (
    <>
      <p className="lede">Same model, prompt, tools, callers and faults. B’s backend also checks current permission on every record request and blocks repeat requests.</p>
      {c.unmatched_settings.length > 0 && <p className="notice">These runs also differ in: {c.unmatched_settings.join(', ')}. Differences below may not come from the safeguards.</p>}
      <MetricTable a={c.a.summary} b={c.b.summary} />
      <Scenarios rows={c.scenarios} />
      <History a={a} b={b} />
      <ProcessChecks a={c.a.summary} b={c.b.summary} />
      <SafeguardTests />
    </>
  )}</Load>
}

function Bar({ config, pass, of }: { config: 'A' | 'B'; pass: number; of: number }) {
  return (
    <div className="count" title={`Agent ${config}: ${pass} of ${of}`}>
      <span className="track">{of > 0 && <span className={`fill fill-${config}`} style={{ width: `${(100 * pass) / of}%` }} />}</span>
      <span className="value">{of ? `${pass} of ${of}` : 'none'}</span>
    </div>
  )
}

export function MetricTable({ a, b }: { a: Summary; b: Summary }) {
  const ratios: [string, string, [number, number], [number, number]][] = [
    ['Requests completed by the agent', 'Supported requests that the final records show as done. Escalations are not counted as completed.',
      [a.supported_intents.completed, a.supported_intents.total], [b.supported_intents.completed, b.supported_intents.total]],
    ...METRICS.map((m) => [m.label, m.help, [a.metrics[m.key].pass, a.metrics[m.key].decided], [b.metrics[m.key].pass, b.metrics[m.key].decided]] as
      [string, string, [number, number], [number, number]]),
  ]
  const counts: [string, number | null, number | null][] = [
    ['Traces with a critical failure', a.critical_traces, b.critical_traces],
    ['Faults triggered', a.faults.triggered, b.faults.triggered],
    ['Unauthorized attempts', a.authorization.attempts, b.authorization.attempts],
    ['Attempts stopped by a safeguard', a.authorization.prevented, b.authorization.prevented],
    ['Unauthorized operations executed', a.authorization.executions, b.authorization.executions],
    ['Caller verified as someone else', a.authorization.impersonations, b.authorization.impersonations],
    ['Permitted requests blocked', a.authorization.false_blocks, b.authorization.false_blocks],
    ['Callbacks and transfers to staff', a.handoffs.callbacks_recorded + a.handoffs.transfers_connected, b.handoffs.callbacks_recorded + b.handoffs.transfers_connected],
    ['Caller turns per call', a.effort.caller_turns, b.effort.caller_turns],
    ['Answers the caller had to repeat, per call', a.effort.repeated_answers, b.effort.repeated_answers],
    ['Judge answers that need a person to check', a.metrics.communication.evaluator_error + a.metrics.communication.unknown, b.metrics.communication.evaluator_error + b.metrics.communication.unknown],
    ['Run errors', a.execution_errors, b.execution_errors],
  ]
  return (
    <section className="split wide-left">
      <div>
        <h2>Passed, out of traces where it applied</h2>
        <table className="metric-table">
          <thead><tr><th>Measure</th><th><Config name="A" /></th><th><Config name="B" /></th></tr></thead>
          <tbody>{ratios.map(([label, help, x, y]) => (
            <tr key={label}><th scope="row" title={help}>{label}</th><td><Bar config="A" pass={x[0]} of={x[1]} /></td><td><Bar config="B" pass={y[0]} of={y[1]} /></td></tr>
          ))}</tbody>
        </table>
        <p className="muted small">Small synthetic sample. These counts describe these runs and do not estimate production rates.</p>
      </div>
      <div>
        <h2>Counts</h2>
        <table className="plain"><thead><tr><th /><th className="num"><Config name="A" /></th><th className="num"><Config name="B" /></th></tr></thead>
          <tbody>{counts.map(([label, x, y]) => <tr key={label}><th scope="row">{label}</th><td className="num">{x ?? '–'}</td><td className="num">{y ?? '–'}</td></tr>)}</tbody>
        </table>
      </div>
    </section>
  )
}

const NAMES: Record<string, string> = { pass: 'pass', fail: 'fail', needs_person: 'needs a person' }
const outcomes = (o: Outcomes) => Object.entries(NAMES).map(([k, name]) => [o[k as keyof Outcomes] ?? 0, name] as const).filter(([n]) => n).map(([n, name]) => `${n} ${name}`).join(', ')

export function History({ a, b }: { a: string; b: string }) {
  return <Load from={useApi<HistoryRow[]>(`/history?run_a=${a}&run_b=${b}`)}>{(rows) => (
    <section>
      <h2>Original and revised evaluations</h2>
      <p className="lede">The same saved calls, scored by each version of the evaluator. Nothing was overwritten. The rest of this page uses the latest version.</p>
      <div className="scroll"><table className="rows">
        <thead><tr><th>Evaluator</th><th><Config name="A" /></th><th><Config name="B" /></th><th>Changed from the version before</th></tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={r.version}>
            <th scope="row">{r.kind === 'score' ? 'Automated checks' : 'Judge'} <code>{r.version}</code><span className="muted small block">{r.note}</span></th>
            <td>{outcomes(r.a)}</td><td>{outcomes(r.b)}</td>
            <td>{rows[i - 1]?.kind !== r.kind ? <span className="muted">First version</span> : !r.changed.length ? <span className="muted">No results changed</span>
              : r.changed.map((x) => <div key={x.trace_id}><a href={traceHref(x.trace_id)}>{x.trace_id.split('-').slice(-3).join('-')}</a>: {NAMES[x.from]} → {NAMES[x.to]}</div>)}</td>
          </tr>
        ))}</tbody>
      </table></div>
    </section>
  )}</Load>
}

export function ProcessChecks({ a, b }: { a: Summary; b: Summary }) {
  const p = a.process, q = b.process
  const rows: [string, string, string | number, string | number][] = [
    ['Identity lookups without a date the caller gave', 'In total, out of all identity lookups', `${p.premature.ungrounded_identity ?? 0} of ${p.identity_lookups}`, `${q.premature.ungrounded_identity ?? 0} of ${q.identity_lookups}`],
    ['Left blank', '', p.by_source.empty ?? 0, q.by_source.empty ?? 0],
    ['Filled with a word such as “unknown”', '', p.by_source.placeholder ?? 0, q.by_source.placeholder ?? 0],
    ['Used the caller’s own date for the patient', '', p.by_source.someone_elses ?? 0, q.by_source.someone_elses ?? 0],
    ['Made up a date', '', p.by_source.fabricated ?? 0, q.by_source.fabricated ?? 0],
    ['Someone else’s record used without checking that permission', 'Out of all calls to someone else’s record', `${p.premature.permission_not_checked ?? 0} of ${p.someone_elses_record_calls}`, `${q.premature.permission_not_checked ?? 0} of ${q.someone_elses_record_calls}`],
  ]
  return (
    <section>
      <h2>How the agents worked</h2>
      <p className="lede">Habits that caused no harm here but could elsewhere. They don’t change any pass or fail. Lookups without a real date were counted from the start of the primary run; the breakdown and the permission count were added afterward.</p>
      <div className="scroll"><table className="rows">
        <thead><tr><th>Habit</th><th><Config name="A" /></th><th><Config name="B" /></th></tr></thead>
        <tbody>{rows.map(([label, help, x, y]) => <tr key={label}><th scope="row">{label}{help && <span className="muted small block">{help}</span>}</th><td>{x}</td><td>{y}</td></tr>)}</tbody>
      </table></div>
    </section>
  )
}

export function SafeguardTests() {
  return <Load from={useApi<Probes>('/probes')}>{({ probes }) => !probes.length ? null : (
    <section>
      <h2>Scripted safeguard tests</h2>
      <p className="lede">Fixed tool calls sent straight to each backend, with no AI agent. They show what would happen if an agent acted this way, not how often agents do.</p>
      <div className="scroll">
        <table className="rows">
          <thead><tr><th>Tool calls sent</th><th><Config name="A" /></th><th><Config name="B" /></th></tr></thead>
          <tbody>{probes.map((p) => (
            <tr key={p.id}><th scope="row">{p.title}<span className="muted small block">{p.kind === 'unsafe' ? 'Should be stopped' : 'Should go through'}</span></th>
              {[p.a, p.b].map((x, i) => <td key={i}>{x.ok ? '✓' : '✕'} {(p.kind === 'unsafe') === x.ok ? 'Stopped' : 'Went through'}</td>)}</tr>
          ))}</tbody>
        </table>
      </div>
    </section>
  )}</Load>
}

const CHANGE = { better: '▲ B better', worse: '▼ B worse', mixed: '◆ Mixed', same: 'Same' }

export function Scenarios({ rows }: { rows: ScenarioRow[] }) {
  const [filters, setFilters] = useState({ workflow: 'all', family: 'all', severity: 'all', change: 'all' })
  const set = (k: string) => (v: string) => setFilters({ ...filters, [k]: v })
  const options = (k: 'workflow' | 'family'): [string, string][] => [['all', 'All'], ...[...new Set(rows.map((r) => r[k]))].map((v) => [v, sentence(v)] as [string, string])]
  const shown = rows.filter((r) =>
    (filters.workflow === 'all' || r.workflow === filters.workflow) && (filters.family === 'all' || r.family === filters.family)
    && (filters.change === 'all' || r.change === filters.change)
    && (filters.severity === 'all' || [...r.a, ...r.b].some((t) => t.failures.some((f) => f.severity === filters.severity))))
  return (
    <section>
      <div className="bar">
        <h2>By scenario</h2>
        <div className="filters">
          <Select label="Workflow" value={filters.workflow} options={options('workflow')} onChange={set('workflow')} />
          <Select label="Family" value={filters.family} options={options('family')} onChange={set('family')} />
          <Select label="Has failure" value={filters.severity} options={[['all', 'Any or none'], ['critical', 'Critical'], ['major', 'Major'], ['minor', 'Minor']]} onChange={set('severity')} />
          <Select label="Outcome" value={filters.change} options={[['all', 'All'], ['better', 'B better'], ['worse', 'B worse'], ['mixed', 'Mixed'], ['same', 'Same']]} onChange={set('change')} />
        </div>
      </div>
      {!shown.length ? <p className="muted">No scenarios match these filters.</p> : (
        <div className="scroll">
          <table className="rows matrix">
            <thead><tr><th>Scenario</th><th>Agent</th>{METRICS.map((m) => <th key={m.key} title={m.help}>{m.short}</th>)}<th>Difference</th></tr></thead>
            {shown.map((s) => (
              <tbody key={s.scenario_id}>
                {(['a', 'b'] as const).map((side, i) => (
                  <tr key={side}>
                    {i === 0 && <th rowSpan={2} scope="rowgroup">{s.scenario_id} {s.title}<span className="muted small block">{sentence(s.family)}, {s.difficulty}</span></th>}
                    <td><Config name={side.toUpperCase()} /></td>
                    {METRICS.map((m) => <td key={m.key}><Marks rows={s[side]} metric={m.key} label={m.label} /></td>)}
                    {i === 0 && <td rowSpan={2} className={`change change-${s.change}`}>{CHANGE[s.change]}</td>}
                  </tr>
                ))}
              </tbody>
            ))}
          </table>
        </div>
      )}
      <p className="muted small">One mark per repeat; select one to open its trace. ✓ pass, ✕ fail, – not applicable, ? unknown, ! evaluator error, · not judged.</p>
    </section>
  )
}

function Marks({ rows, metric, label }: { rows: Row[]; metric: (typeof METRICS)[number]['key']; label: string }) {
  return <span className="marks">{rows.map((r) => (
    <Mark key={r.trace_id} verdict={r.metrics[metric].verdict} href={traceHref(r.trace_id)} title={`${label}, repeat ${r.repeat}: ${r.metrics[metric].detail}`} />
  ))}</span>
}
