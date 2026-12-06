import { useState } from "react"
import type { Availability } from "./types"
import { displayLocalMinute, matchingInstants, offsetLabel, validAvailability } from "./time"

type Member = { local: string; instant: string | undefined }
type Draft = { zone: string; from: Member; until: Member }
type Props = {
  zone: string
  value: Availability | null
  onChange: (value: Availability | null) => void
}

function show(instant: string | undefined, zone: string): Member {
  return { local: instant ? displayLocalMinute(instant, zone) : "", instant }
}

export function AvailabilityEditor({ zone, value, onChange }: Props) {
  const [draft, setDraft] = useState<Draft>()
  const current = draft?.zone === zone ? draft : {
    zone, from: show(value?.fromUtc, zone), until: show(value?.untilUtc, zone),
  }

  function update(field: "from" | "until", member: Member) {
    const next = { ...current, [field]: member }
    setDraft(next)
    onChange(validAvailability(next.from.instant, next.until.instant))
  }

  function clock(field: "from" | "until", label: string) {
    const member = current[field]
    const matches = matchingInstants(member.local, zone)
    return <div className="w3-clock">
      <label>{label}
        <input type="datetime-local" value={member.local} onChange={event => {
          const local = event.target.value
          const options = matchingInstants(local, zone)
          update(field, { local, instant: options.length === 1 ? options[0] : undefined })
        }} />
      </label>
      {matches.length > 1 && <label>{label} offset
        <select value={member.instant ?? ""} onChange={event =>
          update(field, { local: member.local, instant: event.target.value || undefined })}>
          <option value="">Choose offset</option>
          {matches.map(instant => <option key={instant} value={instant}>{offsetLabel(instant, zone)}</option>)}
        </select>
      </label>}
      {member.local && matches.length === 0 &&
        <p role="alert">This local time does not exist in {zone}. Choose a different time.</p>}
    </div>
  }

  return <fieldset>
    <legend>Availability · {zone}</legend>
    <div className="w3-form-grid">
      {clock("from", "Earliest departure")}
      {clock("until", "Latest completion")}
    </div>
    {current.from.instant && current.until.instant && !validAvailability(current.from.instant, current.until.instant) &&
      <p role="alert">Latest completion must follow earliest departure.</p>}
  </fieldset>
}
