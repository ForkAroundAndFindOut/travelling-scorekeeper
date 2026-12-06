import { useId } from "react"
import { AvailabilityEditor } from "./AvailabilityEditor"
import { timeLabel } from "./time"
import type { Availability, FilterOptions, Filters, LookupOption, TravelPolicy } from "./types"

type Props = {
  filterOptions: FilterOptions
  filters: Filters
  onFilters: (changes: Partial<Filters>) => void
  zone: string
  datesValid: boolean
  availability: Availability | null
  dateWindow: Availability | null
  windowValid: boolean
  windowReset: number
  onWindow: (window: Availability | null) => void
  onResetWindow: () => void
  policy: TravelPolicy
  onPolicy: (changes: Partial<TravelPolicy>) => void
}

function FilterSelect({ label, options, value, onChange }: {
  label: string
  options: LookupOption[]
  value: string | undefined
  onChange: (value: string | undefined) => void
}) {
  const id = useId()
  return <div className="w3-filter-select">
    <label htmlFor={id}>{label}</label>
    <select id={id} value={value ?? ""} onChange={event => onChange(event.target.value || undefined)}>
      <option value="">All</option>
      {options.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
    </select>
  </div>
}

export function DiscoverySettings({
  filterOptions, filters, onFilters, zone, datesValid, availability, dateWindow, windowValid,
  windowReset, onWindow, onResetWindow, policy, onPolicy,
}: Props) {
  const leagues = new Set([...(filters.leagueIds ?? []), ...(filters.leagueId ? [filters.leagueId] : [])])

  function toggleLeague(id: string, checked: boolean) {
    if (checked) leagues.add(id)
    else leagues.delete(id)
    onFilters({ leagueId: undefined, leagueIds: leagues.size ? [...leagues].sort() : undefined })
  }

  return <>
    {filterOptions.leagues.length > 0 && <fieldset className="w3-leagues">
      <legend>Leagues</legend>
      <div className="w3-league-options">
        {filterOptions.leagues.map(league => <label key={league.id}>
          <input type="checkbox" checked={leagues.has(league.id)}
            onChange={event => toggleLeague(league.id, event.target.checked)} />
          {league.label}
        </label>)}
      </div>
      {leagues.size > 0 ? <button type="button"
        onClick={() => onFilters({ leagueId: undefined, leagueIds: undefined })}>Clear leagues</button>
        : <p className="w3-muted">All leagues included</p>}
    </fieldset>}
    <fieldset>
      <legend>Game dates</legend>
      <div className="w3-form-grid">
        <label>First game date<input type="date" value={filters.localDateFrom ?? ""}
          onChange={event => onFilters({ localDateFrom: event.target.value || undefined })} /></label>
        <label>Last game date<input type="date" value={filters.localDateThrough ?? ""}
          onChange={event => onFilters({ localDateThrough: event.target.value || undefined })} /></label>
      </div>
      {!datesValid && <p role="alert">Choose both game dates in chronological order.</p>}
    </fieldset>
    <details className="w3-control-panel">
      <summary>More filters</summary>
      <div className="w3-form-grid">
        <FilterSelect label="Sport" options={filterOptions.sports} value={filters.sportId}
          onChange={value => onFilters({ sportId: value })} />
        <FilterSelect label="Team" options={filterOptions.teams} value={filters.teamId}
          onChange={value => onFilters({ teamId: value })} />
      </div>
    </details>
    <details className="w3-control-panel">
      <summary>Trip settings</summary>
      <AvailabilityEditor key={zone + windowReset} zone={zone} value={availability ?? dateWindow} onChange={onWindow} />
      {(!windowValid || availability) && <button type="button" onClick={onResetWindow}>Use full game dates</button>}
      {availability && windowValid && <p className="w3-muted">
        Exact availability from {timeLabel(availability.fromUtc, zone)} to {timeLabel(availability.untilUtc, zone)}
      </p>}
      {!windowValid && <p role="status">Enter both valid times to check your route.</p>}
      <details className="w3-travel-rules">
        <summary>Travel rules</summary>
        <div className="w3-form-grid">
          {([
            ["maxDailyDriveHours", "Maximum daily driving (hours)", 1, 16],
            ["minimumRestHours", "Minimum overnight rest (hours)", 1, undefined],
            ["contingencyMinutes", "Driving contingency floor (minutes)", 0, undefined],
          ] as const).map(([key, label, min, max]) => <label key={key}>{label}
            <input type="number" min={min} max={max} step={1} value={policy[key]} onChange={event => {
              const number = event.target.valueAsNumber
              if (Number.isInteger(number) && number >= min && (max === undefined || number <= max)) {
                onPolicy({ [key]: number })
              }
            }} /></label>)}
        </div>
        <p>Elapsed duty over 16 hours carries a separate advisory.</p>
      </details>
    </details>
  </>
}
