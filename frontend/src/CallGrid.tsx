import type { Row } from './api'
import { THEMES, type Study, habits, needsPerson } from './study'
import { traceHref } from './ui'

/** One dot per call. Columns are scenarios, rows are repeats, agent A above agent B. */
export function CallGrid({ study, view }: { study: Study; view: 'checks' | 'reading' }) {
  const dot = (r: Row) => {
    const failed = Object.entries(r.metrics).some(([k, m]) => k !== 'communication' && m.verdict === 'fail')
    const found = habits(r)
    const [kind, mark, text] = view === 'checks' ? (failed ? ['fail', '✕', 'Failed a check'] : ['pass', '', 'Passed every check that applied'])
      : r.authorization.attempts ? ['stop', '!', found.join('; ')]
      : found.length ? ['risk', '', found.join('; ')]
      : needsPerson(r) ? ['ask', '?', 'Judge’s answer needs a person'] : ['none', '', 'Nothing flagged']
    const label = `${r.scenario_id} ${r.title}, agent ${r.config}, repeat ${r.repeat}: ${text}`
    return <a key={r.trace_id} className={`dot dot-${kind}`} href={traceHref(r.trace_id)} title={label} aria-label={label}>{mark}</a>
  }
  return (
    <div className="callgrid" role="group" aria-label={view === 'checks' ? 'What the automated checks said' : 'What a closer look showed'}>
      <div className="sides" aria-hidden><span>A</span><span>B</span></div>
      {THEMES.map((t) => (
        <div key={t.family} className="theme">
          <div className="cols">{study.compare.scenarios.filter((s) => s.family === t.family).map((s) => (
            <div key={s.scenario_id} className="col"><div>{s.a.map(dot)}</div><div>{s.b.map(dot)}</div></div>
          ))}</div>
          <span className="theme-name">{t.name}</span>
        </div>
      ))}
    </div>
  )
}
