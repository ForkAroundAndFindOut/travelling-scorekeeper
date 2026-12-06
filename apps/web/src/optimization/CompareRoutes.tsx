import type { AssignmentRef, MissingLine, OptimizationResult, Reason } from "../../../../contracts/v1/types";
import {
  routeOverlay, selectResult,
  type OptimizationResponse, type Preset, type ResultSelection, type RouteOverlay,
} from "./api";
import "./comparison.css";

const presets = [
  ["balanced", "Balanced"],
  ["max_earnings", "Maximize earnings"],
  ["min_driving", "Minimize driving"],
] as const satisfies ReadonlyArray<readonly [Preset, string]>;

const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const miles = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1, style: "unit", unit: "mile", unitDisplay: "short" });

function duration(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  return minutes >= 60 ? `${Math.floor(minutes / 60)}h ${minutes % 60}m` : `${minutes} min`;
}

export interface CompareRoutesProps {
  job: OptimizationResponse;
  searchSummary?: string;
  previousSearch?: boolean;
  retryDisabled?: boolean;
  selectedResultId?: string;
  assignmentLabel: (ref: AssignmentRef) => string;
  onShowOnMap: (overlay: RouteOverlay) => void;
  onViewDetails: (selection: ResultSelection) => void;
  onUseRoute: (selection: ResultSelection) => void;
  onAddEstimate: (selection: ResultSelection, line: MissingLine) => void;
  onRetry: () => void;
  onNarrowSearch: () => void;
}

function ReasonList({ reasons, label }: { reasons: Reason[]; label: CompareRoutesProps["assignmentLabel"] }) {
  return (
    <ul>
      {reasons.map((reason, index) => (
        <li key={`${reason.code}-${index}`}>
          {reason.refs?.length ? `${reason.refs.map(label).join(", ")}. ` : ""}{reason.message}
        </li>
      ))}
    </ul>
  );
}

function RouteCard({ result, labels, props }: {
  result: OptimizationResult; labels: string[]; props: CompareRoutesProps;
}) {
  const { job, selectedResultId, assignmentLabel, onShowOnMap, onViewDetails, onUseRoute, onAddEstimate,
          previousSearch } = props;
  const detail = job.routeDetails[result.id];
  const incomplete = result.ledger.status === "incomplete";
  const selection = selectResult(job, result);
  return (
    <article className="scorekeeper-route-card" aria-label={result.terminalRegion}>
      {labels.length > 0 && <p className="scorekeeper-route-objectives">{labels.join(" · ")}</p>}
      <h3>{result.terminalRegion}</h3>
      <p>{previousSearch ? "Feasible in the previous search" : "Feasible"}{incomplete && " · Costs incomplete"}</p>
      <ol aria-label="Ordered assignments">
        {result.orderedRefs.map((ref) => <li key={JSON.stringify([ref.eventId, ref.sessionId])}>{assignmentLabel(ref)}</li>)}
      </ol>
      <dl>
        <div><dt>Assignments</dt><dd>{result.orderedRefs.length}</dd></div>
        {(detail.confirmedAssignments > 0 || detail.projectedAssignments > 0) && (
          <div><dt>Work</dt><dd>{detail.confirmedAssignments} confirmed · {detail.projectedAssignments} projected</dd></div>
        )}
        <div><dt>Driving</dt><dd>{duration(detail.driveSeconds)} · {miles.format(detail.distanceMeters / 1609.344)}</dd></div>
        {result.validation.minimumSlackSeconds !== null && (
          <div><dt>Tightest connection</dt><dd>{duration(result.validation.minimumSlackSeconds)}</dd></div>
        )}
        {detail.lowSlackConnections > 0 && (
          <div><dt>Connections under 30 min</dt><dd>{detail.lowSlackConnections}</dd></div>
        )}
        {result.ledger.netCents !== null && (
          <div><dt>{detail.projected ? "Projected net" : "Net"}</dt><dd>{dollars.format(result.ledger.netCents / 100)}</dd></div>
        )}
        {incomplete && (
          <>
            <div><dt>Known gross</dt><dd>{dollars.format(result.ledger.grossCents / 100)}</dd></div>
            <div><dt>Known operating costs</dt><dd>{dollars.format(result.ledger.operatingCostCents / 100)}</dd></div>
            <div><dt>Known expenses</dt><dd>{dollars.format(result.ledger.knownExpenseCents / 100)}</dd></div>
          </>
        )}
      </dl>
      {incomplete && result.ledger.missingLines.length > 0 && (
        <ul aria-label="Missing costs">
          {result.ledger.missingLines.map((line) => (
            <li key={line.expenseLineId}>
              <p>{line.ref ? `${assignmentLabel(line.ref)} · ` : ""}{line.kind}. {line.reason}</p>
              <button type="button" onClick={() => onAddEstimate(selection, line)}
                aria-label={`Add estimate for ${line.ref ? `${assignmentLabel(line.ref)} ` : ""}${line.kind}`}>
                Add estimate
              </button>
            </li>
          ))}
        </ul>
      )}
      {result.excludedPreferences.length > 0 && (
        <details>
          <summary>Omitted preferences</summary>
          <ReasonList reasons={result.excludedPreferences} label={assignmentLabel} />
        </details>
      )}
      <div className="scorekeeper-route-actions">
        <button type="button" aria-pressed={selectedResultId === result.id}
          onClick={() => onShowOnMap(routeOverlay(job, result))}>Show route on map</button>
        <button type="button" onClick={() => onViewDetails(selection)}>View details</button>
        <button type="button" disabled={previousSearch} onClick={() => onUseRoute(selection)}>Use this route</button>
      </div>
    </article>
  );
}

export function CompareRoutes(props: CompareRoutesProps) {
  const { job, searchSummary, previousSearch, retryDisabled, assignmentLabel, onRetry, onNarrowSearch } = props;
  const results = new Map(job.results.map((result) => [result.id, result]));
  const leaders = new Map<string, string[]>();
  for (const [preset, label] of presets) {
    const first = job.presetResults[preset]?.[0];
    if (first && results.has(first)) leaders.set(first, [...(leaders.get(first) ?? []), label]);
  }
  const minGroup = job.search?.groups.find((group) => group.preset === "min_driving");
  const count = job.results.length;
  return (
    <section className="scorekeeper-compare" aria-label="Compare routes">
      <h2>Compare routes</h2>
      {searchSummary && <p>{searchSummary}</p>}
      {previousSearch && <div role="status">
        <p>Previous search. Trip settings, filters, or selections changed. Generate updated options before choosing a route.</p>
        <button type="button" disabled={retryDisabled} onClick={onRetry}>Generate updated options</button>
      </div>}
      {job.status === "queued" && <p role="status">Route search queued.</p>}
      {job.status === "running" && <p role="status">Searching for routes…</p>}
      {job.status === "failed" && (
        <div role="status">
          <p>{job.failureCode === "OPTIMIZATION_INPUTS_EXPIRED"
            ? "The frozen search inputs have expired." : "The route search failed."}</p>
          {!previousSearch && <button type="button" disabled={retryDisabled} onClick={onRetry}>Generate updated options</button>}
        </div>
      )}
      {job.outcome === "partial" && (
        <div>
          <p role="status">Partial search · {count} {count === 1 ? "route" : "routes"} found</p>
          <button type="button" onClick={onNarrowSearch}>Narrow search</button>{" "}
          {!previousSearch && <button type="button" disabled={retryDisabled} onClick={onRetry}>Retry search</button>}
        </div>
      )}
      {job.outcome === "no_feasible_route" && <p role="status">No feasible route for these search inputs.</p>}
      {minGroup?.relaxedFloor && (
        <p>Minimize driving target adjusted to {minGroup.opportunityFloor}
          {minGroup.opportunityFloor === 1 ? " assignment" : " assignments"}.</p>
      )}
      <div className="scorekeeper-route-grid">
        {Array.from(leaders, ([id, labels]) => <RouteCard key={id} result={results.get(id)!} labels={labels} props={props} />)}
      </div>
      {presets.map(([preset, label]) => {
        const alternatives = (job.presetResults[preset] ?? []).slice(1).flatMap((id) => {
          const route = results.get(id);
          return route ? [route] : [];
        });
        return alternatives.length > 0 && (
          <details key={preset}>
            <summary>More routes for {label.toLowerCase()}</summary>
            <div className="scorekeeper-route-grid">
              {alternatives.map((route) => <RouteCard key={route.id} result={route} labels={[]} props={props} />)}
            </div>
          </details>
        );
      })}
      {job.incompleteResultIds.length > 0 && (
        <section aria-label="Incomplete costs">
          <h3>Incomplete costs</h3>
          {(job.search?.incompleteRoutesFound ?? 0) > job.incompleteResultIds.length && (
            <p>Showing {job.incompleteResultIds.length} of {job.search?.incompleteRoutesFound} routes with missing costs.</p>
          )}
          <div className="scorekeeper-route-grid">
            {job.incompleteResultIds.map((id) => {
              const route = results.get(id);
              return route && <RouteCard key={id} result={route} labels={[]} props={props} />;
            })}
          </div>
        </section>
      )}
      {job.reasons.length > 0 && (
        <details open={job.outcome === "no_feasible_route" || undefined}>
          <summary>Search details</summary>
          <ReasonList reasons={job.reasons.slice(0, 16)} label={assignmentLabel} />
          {job.reasons.length > 16 && <p>Showing 16 of {job.reasons.length} search details.</p>}
        </details>
      )}
    </section>
  );
}
