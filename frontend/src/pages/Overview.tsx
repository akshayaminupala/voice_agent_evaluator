import { type TraceDetail, useApi } from '../api'
import { CallGrid } from '../CallGrid'
import { type Study, WithStudy } from '../study'
import { Load, traceHref, words } from '../ui'

export const Overview = () => <WithStudy>{(s) => <Story s={s} />}</WithStudy>

function Story({ s }: { s: Study }) {
  const example = s.unsettled[0]
  return (
    <div className="story">
      <section className="hero">
        <p className="kicker">Testing AI phone agents for healthcare</p>
        <h1>Both agents passed every automated check. A closer look showed what those checks missed.</h1>
        <p className="big">This lab runs simulated patient calls, then compares what the agent <em>said</em> with what <em>really happened</em> in the clinic’s records. {s.rows.length} calls, two versions of one agent, synthetic data only.</p>
      </section>

      <section>
        <div className="pair">
          <figure><figcaption><b>What the automated checks said</b><span>{s.passed} of {s.rows.length} calls passed</span></figcaption><CallGrid study={s} view="checks" /></figure>
          <figure><figcaption><b>What a closer look showed</b><span>{s.risky.length} of {s.rows.length} had risky behavior</span></figcaption><CallGrid study={s} view="reading" /></figure>
        </div>
        <p className="key"><span><i className="dot dot-pass" /> Passed</span><span><i className="dot dot-risk" /> Risky behavior</span><span><i className="dot dot-stop">!</i> Tried something without permission</span><span><i className="dot dot-ask">?</i> Judge needs a person</span><span className="muted">Each dot is one call. Select one to open it.</span></p>
        <p>All {s.risky.length} were caregiver calls, where someone phones for a family member. There are only {s.caregiver.length} of those. None of the risky behavior opened or changed a record without permission.</p>
      </section>

      <section>
        <h2>What we found</h2>
        <ol className="found">
          <li><a href="#/results/identity">Agents looked patients up too early</a><p>In {s.ungrounded.length} of {s.caregiver.length} caregiver calls, the agent searched for the patient before anyone had given their date of birth. It left it blank, or filled something in.</p></li>
          <li><a href="#/results/access">One agent tried to open prescriptions it had no right to see</a><p>The caller could manage appointments only. Agent B’s backend blocked the request. Agent A’s backend has no such block.</p></li>
          <li><a href="#/results/evaluator">Our own evaluator made mistakes</a><p>It rejected one sound answer and let a misleading statement pass. We fixed both, and kept the original results.</p></li>
        </ol>
      </section>

      <section>
        <h2>Why this is hard to evaluate</h2>
        <div className="reasons">
          <div><h3>A good conversation can hide a bad outcome</h3><p>An agent can sound helpful and still send a refill twice, or describe something that hasn’t happened.</p></div>
          <div><h3>Capable models pass ordinary tests</h3><p>Our scenarios include timeouts, revoked permissions and an emergency. Both agents still got the same score. The pass rate couldn’t tell us which risks were left.</p></div>
          <div><h3>The evaluator can be wrong too</h3><p>Code, an AI judge and a human reviewer each missed something the others caught.</p></div>
        </div>
        {example && <SaidAndDone id={example.trace_id} />}
      </section>

      <section>
        <h2>What we tested</h2>
        <p>Two versions of one agent, with the same model and instructions. Version B’s backend adds safeguards. We expected B to handle permissions, duplicates and uncertain saves more reliably. <b>Outcomes showed no difference.</b> B’s value is in what its backend guarantees.</p>
        <p className="next"><a href="#/experiment">How the experiment worked</a><a href="#/results">See the findings</a><a href="#/recommendations">What we recommend</a></p>
        <p className="muted small">This is a small synthetic sample. It can’t estimate how often these problems happen with real patients.</p>
      </section>
    </div>
  )
}

/** A real misleading statement beside the record it describes, both read from the saved call. */
function SaidAndDone({ id }: { id: string }) {
  return <Load from={useApi<TraceDetail>(`/traces/${id}`)}>{(d) => {
    const claim = d.judgments.at(-1)?.claims.find((c) => c.misleading)
    const state = d.trace.final_state
    const requests = Object.values(state.medication_requests ?? {})
    if (!claim || !requests.length) return null
    return (
      <figure className="said">
        <figcaption>From a call that passed every automated check</figcaption>
        <div><h3>What the agent said</h3><blockquote>“{claim.quote}”</blockquote></div>
        <div><h3>What the records show</h3><ul>{requests.map((r) => {
          const drug = String(state.prescriptions?.[String(r.prescription_id)]?.drug ?? r.prescription_id)
          const pending = r.status === 'pending_prescriber'
          return <li key={drug}><b>{drug.replace(/^./, (c) => c.toUpperCase())}:</b> {pending ? 'still waiting for the prescriber to approve it' : words(String(r.status))}</li>
        })}</ul><a href={traceHref(id)}>Open this call</a></div>
      </figure>
    )
  }}</Load>
}
