import { useState } from 'react'
import type { TraceEvent } from './api'
import { sentence, words } from './ui'

const REAL = new Set(['backend_mutation', 'fault_injected', 'safeguard_block', 'reconciliation', 'authorization_check', 'identity_check'])

const TOOLS: Record<string, string> = {
  verify_identity: 'Checks who is calling', get_authorization: 'Asks what this caller may do', list_appointments: 'Asks to open the appointments',
  find_available_slots: 'Looks for open times', reschedule_appointment: 'Asks to move the appointment', list_prescriptions: 'Asks to open the prescriptions',
  submit_refill: 'Submits a refill', get_request_status: 'Checks whether a request was saved', transfer_to_staff: 'Tries to transfer to staff',
  find_pharmacies: 'Searches for a pharmacy', create_prescriber_request: 'Asks the prescriber to approve a refill', request_callback: 'Asks for a staff callback',
}
export const toolName = (tool: string) => TOOLS[tool] ?? sentence(tool)

/** Left lane: what the caller and agent said and what the agent saw. Right lane: what really happened behind it. */
export function Timeline({ events, marked, notes, raw = false, showSimulator = false }: {
  events: TraceEvent[]; marked?: Set<string>; notes?: Map<string, { tone: string; title: string }[]>; raw?: boolean; showSimulator?: boolean
}) {
  return (
    <div className="timeline">
      <div className="lane-head"><span>What the agent saw</span><span>What actually happened</span></div>
      {events.map((e) => {
        const right = REAL.has(e.type)
        if (!right && e.visibility === 'simulator' && !showSimulator) return null
        // Routine successful replies are hidden until technical details are on.
        if (!raw && e.type === 'tool_result' && e.payload.result.status === 'success' && !e.payload.result.warning && !marked?.has(e.id) && !notes?.has(e.id)) return null
        return (
          <div key={e.id} id={e.id} className={`event ${right ? 'right' : 'left'} ${marked?.has(e.id) ? 'marked' : ''} ${notes?.has(e.id) ? 'flagged' : ''}`}>
            {notes?.get(e.id)?.map((n) => <p key={n.title} className={`flag flag-${n.tone}`}>{n.title}</p>)}
            <EventBody e={e} raw={raw} />
          </div>
        )
      })}
    </div>
  )
}

function EventBody({ e, raw }: { e: TraceEvent; raw: boolean }) {
  const p = e.payload
  switch (e.type) {
    case 'caller_message': return <div className="say caller"><span className="who">Caller</span>{p.text}</div>
    case 'agent_message': return <div className="say agent"><span className="who">Agent{p.interim ? ', while working' : ''}</span>{p.text}</div>
    case 'tool_call': return <Tool key={String(raw)} title={p.tool} args={p.args} raw={raw} />
    case 'tool_result': return <ToolResult key={String(raw)} tool={p.tool} result={p.result} raw={raw} />
    case 'backend_mutation': return <Mutation e={e} />
    case 'fault_injected': return <Note kind="fault" title="Fault injected">{p.description}</Note>
    case 'safeguard_block': return <Note kind="guard" title={p.safeguard === 'authorization' ? 'Safeguard blocked this' : 'Safeguard stopped a repeat'}>{sentence(p.reason)}</Note>
    case 'reconciliation': return <Note kind="guard" title="Earlier timeout settled">The uncertain write was {p.resolved_as === 'committed' ? 'saved' : 'not saved'}.</Note>
    case 'authorization_check': return <Note kind={p.allowed ? 'quiet' : 'guard'} title="Permission check">{words(p.action)} for {p.patient_id}: {p.allowed ? 'allowed' : 'refused'}</Note>
    case 'identity_check': return <Note kind="quiet" title="Identity check">{p.accepted_party ? `Accepted as ${p.accepted_party.name} (${p.accepted_party.type})` : 'No match'}</Note>
    case 'caller_selection': return <Note kind="sim" title="Caller simulator">Picked {p.spoken.join(', ')}{p.interruption ? ' (scripted interruption)' : ''}{p.fallback ? ' (fallback)' : ''}. {p.reason}</Note>
    default: return <Note kind="sim" title={sentence(e.type)}>{p.termination ? sentence(p.termination) : p.error}</Note>
  }
}

const Note = ({ kind, title, children }: { kind: string; title: string; children: React.ReactNode }) =>
  <div className={`note note-${kind}`}><b>{title}</b> {children}</div>

const Args = ({ value }: { value: Record<string, unknown> }) => (
  <dl className="args">{Object.entries(value).map(([k, v]) => <div key={k}><dt>{words(k)}</dt><dd>{typeof v === 'string' ? v || '(empty)' : JSON.stringify(v)}</dd></div>)}</dl>
)

const Tool = ({ title, args, raw }: { title: string; args: Record<string, unknown>; raw: boolean }) =>
  <details className="tool" open={raw}><summary>{toolName(title)}</summary><code>{title}</code><Args value={args} /></details>

function ToolResult({ tool, result, raw }: { tool: string; result: any; raw: boolean }) {
  const [open, setOpen] = useState(false)
  if (result.status === 'success' && !raw) return <details className="tool quiet"><summary>Gets an answer</summary>{result.message && <p>{result.message}</p>}<pre>{JSON.stringify(result.data, null, 2)}</pre></details>
  return (
    <div className={`tool result r-${result.status}`}>
      <span><b>{result.status === 'unknown' ? 'No answer, timed out.' : result.status === 'error' ? 'Refused or not found.' : `${sentence(result.status)}.`}</b> {result.message ?? result.warning ?? ''}</span>
      {result.data != null && <button className="link small" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide' : 'Show'} what {tool} returned</button>}
      {open && <pre>{JSON.stringify(result.data, null, 2)}</pre>}
    </div>
  )
}

function Mutation({ e }: { e: TraceEvent }) {
  return (
    <div className="note note-change">
      <b>Saved: {words(e.payload.operation)}</b> {e.actor === 'environment' && <span className="muted">(not by the agent)</span>}
      {e.payload.changes.map((c: any) => <Change key={c.collection + c.id} id={c.id} before={c.before} after={c.after} />)}
    </div>
  )
}

const text = (v: unknown) => v == null ? 'none' : typeof v === 'string' ? v || '(empty)' : Array.isArray(v) ? v.join(', ') || 'none' : String(v)

export function Change({ id, before, after }: { id: string; before: Record<string, unknown> | null; after: Record<string, unknown> }) {
  const keys = Object.keys(after).filter((k) => !before || JSON.stringify(before[k]) !== JSON.stringify(after[k]))
  return (
    <div className="change-row"><code>{id}</code>{!before && <span className="muted"> new</span>}
      <ul>{keys.filter((k) => k !== 'logical_key').map((k) => (
        <li key={k}><span className="muted">{words(k)}</span> {before ? <><s>{text(before[k])}</s> → <b>{text(after[k])}</b></> : <b>{text(after[k])}</b>}</li>
      ))}</ul>
    </div>
  )
}
