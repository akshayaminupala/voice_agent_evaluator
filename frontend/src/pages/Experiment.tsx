import { useApi } from '../api'
import { THEMES, type Study, WithStudy } from '../study'
import { Config, Load, sentence } from '../ui'

export const Experiment = () => <WithStudy>{(s) => <Page s={s} />}</WithStudy>

const SAFEGUARDS = [
  ['Checks permission every time', 'Before any record is opened or changed, the backend asks whether this caller may do it right now.', 'Prevents'],
  ['Blocks duplicate refills', 'If the same refill was already requested, a second request returns the first one.', 'Prevents'],
  ['Settles uncertain saves', 'After a timeout, it records whether the request was really saved.', 'Records only'],
]

function Page({ s }: { s: Study }) {
  const repeats = s.compare.a.run.repeats, scenarios = s.compare.scenarios.length
  return (
    <div className="story">
      <section className="hero"><h1>One agent, two backends</h1>
        <p className="big">We wanted to know whether safeguards in the clinic’s software make a capable AI agent more reliable. So we changed only the safeguards.</p></section>

      <section>
        <div className="flow">
          <div className="box"><b>Simulated caller</b><span>Same lines available to both</span></div><i aria-hidden>→</i>
          <div className="box"><b>AI phone agent</b><span>Same model, instructions and tools</span></div><i aria-hidden>→</i>
          <div className="fork">
            <div className="box box-A"><b><Config name="A" /> Standard backend</b><span>Verifies identity and answers permission checks when the agent asks</span></div>
            <div className="box box-B"><b><Config name="B" /> Backend with safeguards</b><span>The same, plus the three below</span></div>
          </div><i aria-hidden>→</i>
          <div className="box"><b>Evaluation</b><span>Same checks and judge</span></div>
        </div>
      </section>

      <section>
        <h2>What B’s three safeguards do</h2>
        <div className="reasons">{SAFEGUARDS.map(([name, text, kind]) => <div key={name}><h3>{name}</h3><p>{text}</p><p className="muted small">{kind === 'Prevents' ? 'Can stop a mistake' : 'Keeps a record. It doesn’t stop anything itself'}</p></div>)}</div>
      </section>

      <section>
        <h2>What the agents were told</h2>
        <p>A and B got exactly the same instructions, including the clinic’s policy. This is the full text saved with the run.</p>
        <Load from={useApi<{ agent_prompt: string }>(`/runs/${s.compare.a.run.run_id}/prompt`)}>{(p) => <pre className="prompt" tabIndex={0} aria-label="Agent instructions">{p.agent_prompt}</pre>}</Load>
      </section>

      <section>
        <h2>Why we set it up this way</h2>
        <dl className="why">
          <div><dt>Why not compare with a weak agent?</dt><dd>Beating a badly built agent proves little. Agent A gets the same careful instructions, including to recheck permission and to check status after a timeout.</dd></div>
          <div><dt>Why the same model and instructions?</dt><dd>If both changed, we couldn’t say what caused a difference. Here only the safeguards differ.</dd></div>
          <div><dt>Why a simulated caller that is half scripted?</dt><dd>An AI model chooses what the caller says next, but only from fixed lines. Calls can unfold differently, while names, dates and corrections stay exact. It never sees the clinic’s records or the expected outcome.</dd></div>
        </dl>
      </section>

      <section>
        <h2>The {scenarios} scenarios</h2>
        <p>Some should simply work. Others include a planned failure or a limit the agent must respect. Select one to see why it’s there.</p>
        <Load from={useApi<any[]>('/scenarios')}>{(all) => (
          <div className="map">{THEMES.map((t) => (
            <div key={t.family}><h3>{t.name}</h3><p className="muted small">{t.asks}</p>
              {all.filter((x) => x.family === t.family).map((x) => (
                <details key={x.id}><summary>{x.title}</summary><p>{x.why}</p>
                  {x.faults.map((f: any) => <p key={f.id}><b>Planned failure:</b> {f.description}</p>)}
                  <p className="muted small">{x.id}, {x.difficulty}. {x.oracle.intents.map((i: any) => i.label).join('. ')}.</p></details>
              ))}</div>
          ))}</div>
        )}</Load>
      </section>

      <section>
        <h2>How we got {s.rows.length} calls</h2>
        <p className="sum"><span><b>{scenarios}</b> scenarios</span> × <span><b>2</b> agents</span> × <span><b>{repeats}</b> repeats</span> = <span><b>{s.rows.length}</b> calls</span></p>
        <p>AI models don’t answer the same way twice, so each scenario ran {repeats} times. That’s still too few to catch rare failures. Settings were frozen before the run.</p>
        <details><summary>Technical settings</summary><dl className="facts">{Object.entries(s.compare.a.run.fingerprint).map(([k, v]) => <div key={k}><dt>{sentence(k)}</dt><dd><code>{typeof v === 'string' ? v : JSON.stringify(v)}</code></dd></div>)}</dl></details>
        <p className="next"><a href="#/results">See the findings</a></p>
      </section>
    </div>
  )
}
