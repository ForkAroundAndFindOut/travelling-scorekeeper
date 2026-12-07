import { useState } from "react";
import type { Ledger, TimelineInterval } from "../../../../contracts/v1/types";
import { FinancePanel } from "../finance/FinancePanel";
import { DiscoveryMap } from "../map/DiscoveryMap";
import type { AssignmentRef, RouteOverlay } from "../discovery/types";
import { timeLabel } from "../discovery/time";
import "./built-route.css";

export type BuiltRouteReport = {
  map: Omit<RouteOverlay, "legs"> & { legs: (RouteOverlay["legs"][number] & { stopIndex: number })[] };
  stops: {
    ref: AssignmentRef;
    game: string;
    venue: string | null;
    timeZone: string;
    arrivalUtc: string | null;
    gameStartUtc: string | null;
    departureUtc: string | null;
    reportUtc?: string | null;
    releaseUtc?: string | null;
    driveSeconds: number | null;
    distanceMeters: number | null;
  }[];
  timeline: TimelineInterval[];
  ledger: Ledger;
  distanceMeters: number;
  planningTimeZone: string;
  startName: string;
  restSeconds: number;
};

type View = "itinerary" | "expenses";

const referenceKey = (ref: AssignmentRef) => JSON.stringify([ref.eventId, ref.sessionId ?? null]);

function duration(seconds: number | null) {
  if (seconds === null || !Number.isFinite(seconds)) return "Unavailable";
  const minutes = Math.round(seconds / 60);
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return hours ? `${hours}h ${rest}m` : `${minutes}m`;
}

function miles(meters: number | null) {
  return meters === null || !Number.isFinite(meters)
    ? "Unavailable"
    : `${(meters / 1609.344).toFixed(1)} mi`;
}

function instant(value: string | null, zone: string) {
  return value ? timeLabel(value, zone) : "Not provided";
}

function isDifferentInstant(left: string | null | undefined, right: string | null) {
  return Boolean(left) && (!right || Date.parse(left!) !== Date.parse(right));
}

function intervalName(interval: TimelineInterval, restSeconds: number) {
  const { kind, startUtc, endUtc, displayZone } = interval;
  if (kind === "break") return "Break";
  const start = new Date(startUtc);
  const end = new Date(endUtc);
  const day = new Intl.DateTimeFormat(undefined, { timeZone: displayZone, dateStyle: "short" });
  const overnight = day.format(start) !== day.format(new Date(end.getTime() - 1000));
  if (kind === "rest") return overnight ? "Overnight rest" : "Rest";
  if (overnight && end.getTime() - start.getTime() >= restSeconds * 1000) return "Overnight layover · assumed rest";
  return "Waiting";
}

export function BuiltRoute({ report, mapStyle, mapAttribution }: {
  report: BuiltRouteReport;
  mapStyle?: import("maplibre-gl").StyleSpecification;
  mapAttribution?: { title: string; url: string };
}) {
  const [view, setView] = useState<View>("itinerary");
  const stopNames = new Map(report.stops.map(stop => [referenceKey(stop.ref), stop]));
  const verifiedLegs = report.map.legs.filter(leg => leg.geometry && leg.networkVersion === report.map.networkVersion);
  const timeline = report.timeline
    .filter(interval => interval.kind === "rest" || interval.kind === "break" || interval.kind === "wait")
    .slice()
    .sort((left, right) => Date.parse(left.startUtc) - Date.parse(right.startUtc));

  function assignmentLabel(ref: AssignmentRef) {
    const stop = stopNames.get(referenceKey(ref));
    if (stop) return `${stop.game}${stop.venue ? ` · ${stop.venue}` : ""}`;
    return ref.sessionId ? `${ref.eventId} · ${ref.sessionId}` : ref.eventId;
  }

  return <section className="br-report" aria-label="Built route report">
    <div className="br-header">
      <div>
        <h2>Built route</h2>
        <p className="br-start">Starting at <strong>{report.startName}</strong></p>
      </div>
      <nav className="br-views" aria-label="Built route report views">
        <button type="button" aria-pressed={view === "itinerary"}
          onClick={() => setView("itinerary")}>Itinerary</button>
        <button type="button" aria-pressed={view === "expenses"}
          onClick={() => setView("expenses")}>Expense report</button>
      </nav>
    </div>

    {view === "itinerary" ? <div className="br-itinerary">
      <DiscoveryMap home={report.map.origin ? {
        name: report.startName,
        point: report.map.origin,
        timeZone: report.planningTimeZone,
        source: "manual",
      } : null}
        venues={[]} marks={{}} route={report.map} fitRouteOnLoad groupRouteStops ariaLabel="Built route map"
        onViewport={() => undefined} onVenue={() => undefined}
        {...(mapStyle ? { style: mapStyle } : {})}
        {...(mapAttribution ? { attribution: mapAttribution } : {})} />

      <div className="br-stop-list">
        <h3>Itinerary</h3>
        <ol>
          {report.stops.map((stop, index) => <li className="br-stop" key={referenceKey(stop.ref)}>
            <span className="br-stop-number" aria-hidden="true">{index + 1}</span>
            <div className="br-stop-content">
              <h4>{stop.venue ?? "Venue location unavailable"}</h4>
              <p className="br-game">{stop.game}</p>
              <dl className="br-times">
                <dt>Arrive</dt><dd>{instant(stop.arrivalUtc, stop.timeZone)}</dd>
                {isDifferentInstant(stop.reportUtc, stop.arrivalUtc) && <>
                  <dt>Required report</dt><dd>{instant(stop.reportUtc ?? null, stop.timeZone)}</dd>
                </>}
                <dt>Game starts</dt><dd>{instant(stop.gameStartUtc, stop.timeZone)}</dd>
                <dt>Depart</dt><dd>{instant(stop.departureUtc, stop.timeZone)}</dd>
                {isDifferentInstant(stop.releaseUtc, stop.departureUtc) && <>
                  <dt>Work release</dt><dd>{instant(stop.releaseUtc ?? null, stop.timeZone)}</dd>
                </>}
                <dt>Drive to venue</dt><dd>{stop.driveSeconds === 0 ? "No drive needed" : `${duration(stop.driveSeconds)} · ${miles(stop.distanceMeters)}`}</dd>
              </dl>
            </div>
          </li>)}
        </ol>
      </div>

      <section className="br-directions" aria-labelledby="br-directions-title">
        <h3 id="br-directions-title">Verified route directions</h3>
        {verifiedLegs.length ? <ol>
          {verifiedLegs.map(leg => {
            const destination = report.stops[leg.stopIndex];
            return <li key={leg.stopIndex}><strong>{leg.name}</strong>
              <span>{duration(destination.driveSeconds)} · {miles(destination.distanceMeters)}</span>
            </li>;
          })}
        </ol> : <p>{report.distanceMeters === 0 ? "This itinerary requires no driving." : "Road geometry is unavailable for this route."}</p>}
      </section>

      <section className="br-timeline" aria-labelledby="br-timeline-title">
        <h3 id="br-timeline-title">Rest, breaks and waiting</h3>
        {timeline.length ? <ol>
          {timeline.map((interval, index) => <li key={`${interval.kind}-${interval.startUtc}-${index}`}>
            <strong>{intervalName(interval, report.restSeconds)}</strong>
            <span>{timeLabel(interval.startUtc, interval.displayZone)} – {timeLabel(interval.endUtc, interval.displayZone)}</span>
          </li>)}
        </ol> : <p>No rest, break or waiting intervals are scheduled.</p>}
      </section>
    </div> : <div className="br-expenses">
      <h3>Expense report</h3>
      <dl className="br-expense-summary">
        <dt>Starting point</dt><dd>{report.startName}</dd>
        <dt>Route mileage</dt><dd>{miles(report.distanceMeters)}</dd>
        <dt>Planning time zone</dt><dd>{report.planningTimeZone}</dd>
      </dl>
      <FinancePanel ledger={report.ledger} validationStatus="feasible" assignmentLabel={assignmentLabel} />
    </div>}
  </section>;
}
