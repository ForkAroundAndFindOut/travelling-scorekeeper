import type { Availability } from "./types"

const formatters = new Map<string, Intl.DateTimeFormat>()

function dateTimeInZone(ms: number, zone: string): string {
  let formatter = formatters.get(zone)
  if (!formatter) {
    formatter = new Intl.DateTimeFormat("en-CA", {
      year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit",
      hourCycle: "h23", timeZone: zone,
    })
    formatters.set(zone, formatter)
  }
  const fields = Object.fromEntries(formatter.formatToParts(ms).map(({ type, value }) => [type, value]))
  return `${fields.year.padStart(4, "0")}-${fields.month}-${fields.day}T${fields.hour}:${fields.minute}:${fields.second}`
}

export function displayLocalMinute(iso: string, zone: string): string {
  return dateTimeInZone(Date.parse(iso), zone).slice(0, 16)
}

export function matchingInstants(local: string, zone: string): string[] {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(local)) return []
  const wall = Date.parse(local + ":00Z")
  if (!Number.isFinite(wall) || new Date(wall).toISOString().slice(0, 16) !== local) return []
  const offsets = new Set<number>()
  // Both offsets around a clock transition can produce the same wall time.
  for (let hours = -36; hours <= 36; hours += 6) {
    const sample = wall + hours * 3600_000
    const localSample = Date.parse(dateTimeInZone(sample, zone) + "Z")
    offsets.add(localSample - sample)
  }
  return [...offsets]
    .map(offset => wall - offset)
    .filter(candidate => dateTimeInZone(candidate, zone) === local + ":00")
    .sort((left, right) => left - right)
    .map(candidate => new Date(candidate).toISOString())
}

export function offsetLabel(instant: string, zone: string): string {
  return new Intl.DateTimeFormat("en", { timeZone: zone, timeZoneName: "longOffset" })
    .formatToParts(new Date(instant)).find(part => part.type === "timeZoneName")?.value ?? instant
}

export function validAvailability(from: string | undefined, until: string | undefined): Availability | null {
  return from && until && Date.parse(from) < Date.parse(until) ? { fromUtc: from, untilUtc: until } : null
}

export function intersectAvailability(left: Availability, right: Availability): Availability | null {
  const start = Date.parse(left.fromUtc) > Date.parse(right.fromUtc) ? left.fromUtc : right.fromUtc
  const end = Date.parse(left.untilUtc) < Date.parse(right.untilUtc) ? left.untilUtc : right.untilUtc
  return validAvailability(start, end)
}

export function calendarAvailability(first: string | undefined, through: string | undefined, zone: string): Availability | null {
  if (!first || !through || first > through) return null
  const last = Date.parse(through + "T00:00:00Z")
  if (!Number.isFinite(last)) return null
  const after = new Date(last + 86_400_000).toISOString().slice(0, 10)
  const midnight = (date: string) => {
    const exact = matchingInstants(date + "T00:00", zone)[0]
    if (exact) return exact
    // Some zones advance their clocks at midnight. Start at the first valid local minute.
    for (let minutes = 1; minutes < 1440; minutes++) {
      const hour = String(Math.floor(minutes / 60)).padStart(2, "0")
      const minute = String(minutes % 60).padStart(2, "0")
      const instant = matchingInstants(`${date}T${hour}:${minute}`, zone)[0]
      if (instant) return instant
    }
  }
  return validAvailability(midnight(first), midnight(after))
}

export function timeLabel(iso: string, zone: string): string {
  return new Intl.DateTimeFormat("en-US", {
    dateStyle: "medium", timeStyle: "short", timeZone: zone,
  }).format(new Date(iso)) + " · " + zone
}
