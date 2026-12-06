import {useState, type FormEvent} from 'react'
import {referenceKey, type FixedCommitment, type Plan} from './api'

export function TravelSettings({plan, onChange, disabled}: {
  plan: Plan; onChange: (plan: Plan) => void; disabled: boolean
}) {
  const [showFixed, setShowFixed] = useState(false)
  const [showLeg, setShowLeg] = useState(false)
  const zone = plan.planningTimeZone || 'UTC'

  function addFixed(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const text = (field: string) => String(form.get(field) ?? '').trim()
    const point = (key: string) => ({latitude: Number(text(`${key}Lat`)), longitude: Number(text(`${key}Lon`))})
    const fixed: FixedCommitment = {
      id: crypto.randomUUID(), mode: text('mode') as FixedCommitment['mode'],
      fromPoint: point('from'), toPoint: point('to'),
      fromZone: text('fromZone'), toZone: text('toZone'),
      departureUtc: text('departure'), arrivalUtc: text('arrival'),
      boardingMarginSeconds: Number(text('boarding')) * 60, arrivalMarginSeconds: Number(text('arrivalMargin')) * 60,
      expenseId: text('expenseId') || null, billable: form.has('billable'), locked: true,
    }
    onChange({...plan, fixedCommitments: [...plan.fixedCommitments, fixed]})
    setShowFixed(false)
  }

  function addLeg(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const index = Number(form.get('stop'))
    const toRef = plan.orderedRefs[index]
    const fromRef = plan.orderedRefs[index - 1]
    const durationSeconds = Number(form.get('minutes')) * 60
    const cost = String(form.get('cost') ?? '').trim()
    const costCents = cost === '' ? null : Number(cost)
    const retained = (plan.travelOverrides || []).filter(leg => referenceKey(leg.toRef) !== referenceKey(toRef))
    onChange({...plan, travelOverrides: [...retained, {fromRef, toRef, durationSeconds, costCents}]})
    setShowLeg(false)
  }

  return <section className="tsw-settings" aria-label="Travel and availability">
    <h3>Travel and availability</h3>
    <div className="tsw-fields">
      <label>Earliest departure (UTC)
        <input value={plan.availability?.fromUtc || ''} placeholder="2026-12-05T13:00:00Z" disabled={disabled}
          onChange={event => onChange({...plan, availability: {...plan.availability, fromUtc: event.target.value || undefined}})}/>
      </label>
      <label>Latest completion (UTC)
        <input value={plan.availability?.untilUtc || ''} placeholder="2026-12-06T01:00:00Z" disabled={disabled}
          onChange={event => onChange({...plan, availability: {...plan.availability, untilUtc: event.target.value || undefined}})}/>
      </label>
      <label>Preferred departure (UTC)
        <input value={plan.departureUtc || ''} placeholder="2026-12-05T14:00:00Z" disabled={disabled}
          onChange={event => onChange({...plan, departureUtc: event.target.value || null})}/>
      </label>
      <label>Timeline time zone
        <input value={zone} disabled={disabled}
          onChange={event => onChange({...plan, planningTimeZone: event.target.value})}/>
      </label>
      <label>Maximum daily driving (hours)
        <input type="number" min="1" max="16" step="1" value={plan.policy.maxDailyDriveHours} disabled={disabled}
          onChange={event => onChange({...plan, policy: {...plan.policy, maxDailyDriveHours: event.target.valueAsNumber}})}/>
      </label>
      <label>Minimum rest (hours)
        <input type="number" min="1" step="1" value={plan.policy.minimumRestHours} disabled={disabled}
          onChange={event => onChange({...plan, policy: {...plan.policy, minimumRestHours: event.target.valueAsNumber}})}/>
      </label>
    </div>
    <div className="tsw-actions">
      <button type="button" onClick={() => setShowFixed(!showFixed)} aria-expanded={showFixed} disabled={disabled}>
        {showFixed ? 'Close fixed travel form' : 'Add fixed travel'}
      </button>
      <button type="button" onClick={() => setShowLeg(!showLeg)} aria-expanded={showLeg}
        disabled={disabled || !plan.orderedRefs.length}>
        {showLeg ? 'Close leg form' : 'Add manual leg'}
      </button>
    </div>
    {showFixed && <form onSubmit={addFixed}>
      <div className="tsw-fields">
        <label>Mode <select name="mode"><option value="flight">Flight</option><option value="rail">Rail</option>
          <option value="custom">Custom</option></select></label>
        <label>Departure (UTC) <input name="departure" placeholder="2026-12-05T14:00:00Z" required/></label>
        <label>Arrival (UTC) <input name="arrival" placeholder="2026-12-05T16:00:00Z" required/></label>
        {(['from', 'to'] as const).map(key => <div className="tsw-fields" key={key}>
          <label>{key === 'from' ? 'Departure' : 'Arrival'} latitude
            <input name={`${key}Lat`} type="number" step="any" min="-90" max="90" required/></label>
          <label>{key === 'from' ? 'Departure' : 'Arrival'} longitude
            <input name={`${key}Lon`} type="number" step="any" min="-180" max="180" required/></label>
          <label>{key === 'from' ? 'Departure' : 'Arrival'} zone
            <input name={`${key}Zone`} defaultValue={zone} required/></label>
        </div>)}
        <label>Boarding margin (minutes) <input name="boarding" type="number" min="0" step="1" defaultValue="0" required/></label>
        <label>Arrival margin (minutes) <input name="arrivalMargin" type="number" min="0" step="1" defaultValue="0" required/></label>
        <label>Linked expense ID <input name="expenseId"/></label>
        <label className="tsw-inline"><input name="billable" type="checkbox"/> Billable</label>
      </div>
      <button type="submit" disabled={disabled}>Reserve fixed travel</button>
    </form>}
    {showLeg && <form onSubmit={addLeg}>
      <div className="tsw-fields">
        <label>Destination assignment <select name="stop">
          {plan.orderedRefs.map((ref, index) =>
            <option key={referenceKey(ref)} value={index}>{ref.eventId}{ref.sessionId ? ` / ${ref.sessionId}` : ''}</option>)}
        </select></label>
        <label>Travel minutes <input name="minutes" type="number" min="1" step="1" required/></label>
        <label>Cost (USD cents) <input name="cost" type="number" min="0" step="1"/></label>
      </div>
      <button type="submit" disabled={disabled || !plan.orderedRefs.length}>Use manual leg</button>
    </form>}
    {plan.fixedCommitments.length > 0 && <ul>{plan.fixedCommitments.map(fixed => <li key={fixed.id}>
      <span>{fixed.mode} · {fixed.departureUtc} to {fixed.arrivalUtc}</span>{' '}
      <button type="button" disabled={disabled} onClick={() => onChange({
        ...plan, fixedCommitments: plan.fixedCommitments.filter(item => item.id !== fixed.id),
      })}>Remove {fixed.mode}</button>
    </li>)}</ul>}
    {!!plan.travelOverrides?.length && <ul>{plan.travelOverrides.map(leg => <li key={referenceKey(leg.toRef)}>
      <span>{leg.fromRef?.eventId ?? 'Origin'} to {leg.toRef.eventId} · {leg.durationSeconds / 60} min</span>{' '}
      <button type="button" disabled={disabled} onClick={() => onChange({
        ...plan, travelOverrides: plan.travelOverrides?.filter(item => referenceKey(item.toRef) !== referenceKey(leg.toRef)),
      })}>Remove manual leg</button>
    </li>)}</ul>}
  </section>
}
