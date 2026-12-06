import { useRef } from 'react'
import { referenceKey } from '../itinerary/api'
import type { Origin, PlanLaunch } from '../discovery/types'
import type { RouteBuilderState } from './useRouteBuilder'
import './route-builder.css'

function duration(seconds: number | null) {
  if (seconds === null) return 'Drive time unavailable'
  const minutes = Math.ceil(seconds / 60)
  return minutes >= 60 ? `${Math.floor(minutes / 60)}h ${minutes % 60}m drive` : `${minutes} min drive`
}
function lateness(seconds: number) {
  const minutes = Math.max(1, Math.ceil(seconds / 60))
  if (minutes < 60) return `${minutes} min`
  const days = Math.floor(minutes / 1440), hours = Math.floor((minutes % 1440) / 60), rest = minutes % 60
  return [days ? `${days}d` : '', hours ? `${hours}h` : '', rest ? `${rest}m` : ''].filter(Boolean).join(' ')
}
function time(utc: string, zone: string) {
  try { return new Intl.DateTimeFormat(undefined, { timeZone: zone, month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short' }).format(new Date(utc)) }
  catch { return utc }
}
export function RouteBuilder({ state, launch, origin, onReview }: { state: RouteBuilderState; launch: PlanLaunch | null; origin: Origin | null; onReview: () => void }) {
  const drag = useRef<number | null>(null)
  const { stops, preview, pending, error, manual } = state
  function moveAndFocus(from: number, to: number) {
    const key = referenceKey(stops[from].ref)
    state.move(from, to)
    requestAnimationFrame(() => document.querySelector<HTMLElement>(`[data-stop-key="${CSS.escape(key)}"] button:not(:disabled)`)?.focus())
  }
  const label = (ref: { eventId: string; sessionId?: string | null } | null) => ref
    ? stops.find(stop => referenceKey(stop.ref) === referenceKey(ref))?.label ?? 'A selected game' : 'Starting point'
  return <section id="current-route" tabIndex={-1} aria-label="Current route" className="rb-panel">
    <div className="rb-heading"><div><h2>Current route</h2><p>Your games, in travel order</p></div><span className="rb-count">{stops.length} {stops.length === 1 ? 'game' : 'games'}</span></div>
    {!launch && <p className="rb-status rb-warning" role="status">Choose a starting point and valid availability to calculate your route. Your games will stay here.</p>}
    {launch && !stops.length && <p className="rb-status">Add games to start planning your route.</p>}
    {pending && <p className="rb-status" role="status">Checking route and drive times…</p>}
    {error && <p className="rb-status rb-warning" role="alert">{error} Your games and order are retained. <button onClick={state.retry}>Try again</button></p>}
    {preview && !pending && <div className={`rb-status ${preview.status === 'feasible' ? '' : 'rb-warning'}`} role="status">
      <strong>{preview.status === 'feasible' ? 'Route fits your availability' : preview.status === 'infeasible' ? 'Scheduling conflict · all games kept' : 'Route could not be fully assessed · all games kept'}</strong>
      {preview.driveSeconds !== null && <span>{duration(preview.driveSeconds)}{preview.finishUtc && launch ? ` · finishes ${time(preview.finishUtc, launch.planningTimeZone)}` : ''}</span>}
      {preview.conflicts.map((item, index) => <p key={index}>{item.fromRef ? `${label(item.fromRef)} → ` : ''}{item.ref ? `${label(item.ref)}: ` : ''}{item.message}</p>)}
      {preview.searchedOrder && preview.status === 'feasible' && !preview.optimal && <p>The planner found a feasible order. A shorter drive may be possible.</p>}
    </div>}
    <p className="rb-mode">{manual ? 'Manual order · select Optimize order to let the planner reorder your games.' : 'Automatic order · select Optimize order after a settings change to look for a new order.'}</p>
    {stops.length > 0 && <><p className="rb-origin"><strong>Start · {origin?.name ?? "Starting point"}</strong>{launch && ` · available from ${time(launch.availability.fromUtc, launch.planningTimeZone)}`}</p><ol className="rb-list">
      {stops.map((stop, index) => {
        const key = referenceKey(stop.ref)
        const leg = preview?.stops.find(item => referenceKey(item.ref) === key)
        const related = preview?.conflicts.filter(item => item.ref && referenceKey(item.ref) === key) ?? []
        const conflict = related.length > 0
        const late = related.reduce((max, item) => Math.max(max, item.lateSeconds ?? 0), 0)
        return <li key={key}>
          <div className={`rb-leg ${conflict ? 'rb-leg-conflict' : ''}`}>{leg ? <>{duration(leg.driveSeconds)}{leg.arrivalUtc && launch ? ` · ${preview?.status === "feasible" ? "arrive" : "earliest planned arrival"} ${time(leg.arrivalUtc, launch.planningTimeZone)}` : ''}{late > 0 ? ` · ${lateness(late)} late` : ''}</> : pending ? 'Calculating drive…' : 'Drive not assessed'}</div>
          <div className="rb-stop" draggable data-stop-key={key}
            onDragStart={event => { drag.current = index; event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', key) }}
            onDragOver={event => event.preventDefault()}
            onDrop={event => { event.preventDefault(); if (drag.current !== null) state.move(drag.current, index); drag.current = null }}
            onDragEnd={() => { drag.current = null }}>
            <div className="rb-stop-heading"><span className="rb-number">{index + 1}</span><div className="rb-stop-title"><strong>{stop.label}</strong>{stop.detail && <span>{stop.detail}</span>}</div><span className="rb-drag" aria-hidden="true">Drag</span></div>
            <div className="rb-actions"><button type="button" aria-label={`Move ${stop.label} up`} disabled={index === 0} onClick={() => moveAndFocus(index, index - 1)}>Move up</button>
              <button type="button" aria-label={`Move ${stop.label} down`} disabled={index === stops.length - 1} onClick={() => moveAndFocus(index, index + 1)}>Move down</button>
              <button type="button" aria-label={`Remove ${stop.label}`} onClick={() => state.remove(stop.ref)}>Remove</button></div>
          </div>
        </li>
      })}</ol></>}
    <div className="rb-actions rb-footer"><button type="button" className="w3-primary" disabled={stops.length < 2 || !launch} onClick={state.optimize}>Optimize order</button>
      <button type="button" disabled={!stops.length || !launch || pending} onClick={onReview}>Review &amp; export</button></div>
    <p className="rb-mode">Drag a stop on desktop, or use Move up and Move down on any device.</p>
  </section>
}
