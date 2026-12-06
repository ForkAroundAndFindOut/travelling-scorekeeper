import { useEffect, useState } from "react"
import { timeLabel } from "./time"
import type { Coverage, DataHealth, DiscoveryClient, RoadCoverage } from "./types"

const describeCount = (value: number | null) => value === null ? "Unknown" : value

export function CoveragePanel({ rows, roads, leagueLabel }: {
  rows: Coverage[]
  roads?: RoadCoverage
  leagueLabel: (id: string) => string
}) {
  return <>
    <ul className="w3-plain w3-coverage">
      {rows.map(row => <li key={[row.leagueId, row.seasonId, row.phase, row.fromDate, row.throughDate, row.asOf].join(":")}>
        <strong>{leagueLabel(row.leagueId)}</strong>
        <p>{row.access} · {row.publication} · {row.freshness}</p>
        <p>{row.seasonId} · {row.phase} · {row.fromDate} through {row.throughDate}</p>
        <dl>
          <div><dt>Published</dt><dd>{describeCount(row.publishedCount)}</dd></div>
          <div><dt>Matched</dt><dd>{describeCount(row.matchedCount)}</dd></div>
          <div><dt>Missing</dt><dd>{describeCount(row.missingCount)}</dd></div>
          <div><dt>Extra</dt><dd>{describeCount(row.extraCount)}</dd></div>
          <div><dt>Venue IDs</dt><dd>{describeCount(row.venueIdCount)}</dd></div>
          <div><dt>Located</dt><dd>{describeCount(row.pointCount)}</dd></div>
          <div><dt>Confirmed starts</dt><dd>{describeCount(row.confirmedStartCount)}</dd></div>
        </dl>
        {row.reference && row.verifiedAt && <p>{row.reference} · verified {timeLabel(row.verifiedAt, "UTC")}</p>}
        {row.lastGoodAt && <p>Last good import · {timeLabel(row.lastGoodAt, "UTC")}</p>}
        {row.verifiedEmptyImport && row.publishedCount === 0 && <p>Verified empty slate for this scope.</p>}
      </li>)}
    </ul>
    {roads && <div className="w3-road-coverage">
      <strong>Routing coverage · {roads.status}</strong>
      <p>{roads.description}{roads.networkVersion ? " · " + roads.networkVersion : ""}</p>
    </div>}
  </>
}

export function DataHealthPanel({ client, leagueLabel, openEvent }: {
  client: DiscoveryClient
  leagueLabel: (id: string) => string
  openEvent: (id: string) => void
}) {
  const [expanded, setExpanded] = useState(false)
  const [data, setData] = useState<DataHealth>()
  const [error, setError] = useState("")
  useEffect(() => {
    if (!expanded) return
    const abort = new AbortController()
    setError("")
    client.dataHealth(abort.signal).then(result => {
      if (!abort.signal.aborted) setData(result)
    }, failure => {
      if (!abort.signal.aborted) setError(failure.message)
    })
    return () => abort.abort()
  }, [expanded, client])

  return <details className="w3-control-panel" onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary>Data health</summary>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p>Loading data health…</p>}
    {data && <>
      <p>Catalog version · {data.catalogVersion}</p>
      <CoveragePanel rows={data.coverage} roads={data.roadCoverage} leagueLabel={leagueLabel} />
      {(["unknownDateEvents", "unresolvedEvents"] as const).map(key => <section key={key}>
        <h3>{key === "unknownDateEvents" ? "Date unknown" : "Location unresolved"}</h3>
        <ul className="w3-plain">{data[key].map(({ event }) =>
          <li key={event.id}><button type="button" onClick={() => openEvent(event.id)}>{event.name}</button></li>,
        )}</ul>
        {data[key].length === 0 && <p>No known records in this group.</p>}
      </section>)}
    </>}
  </details>
}
