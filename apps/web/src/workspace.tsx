import { apiBase } from './hosting';
import { useQuery } from '@tanstack/react-query';
import { useMemo, useState } from 'react';
import type { StyleSpecification } from 'maplibre-gl';
import type { AssignmentRef, Ledger, OptimizationResult, SelectionSet } from '../../../contracts/v1/types';
import { api, ApiError } from './api';
import { DiscoveryWorkspace } from './discovery/DiscoveryWorkspace';
import { createDiscoveryClient } from './discovery/client';
import { calendarAvailability, intersectAvailability } from './discovery/time';
import type { Availability, FilterOptions, Origin, PlanLaunch, Selection } from './discovery/types';
import { AssignmentStatusSelect, CompensationProfileForm, ExpenseEstimateEditor, FinancePanel } from './finance';
import { createExpenseEstimatePorts } from './finance/expenseApi';
import { editableTarget } from './finance/expenseEstimate';
import type { AssignmentStatus, ExpenseTarget, ProfileTerms } from './finance/models';
import { ItineraryWorkspace } from './itinerary/ItineraryWorkspace';
import type { Plan, ResultSelection } from './itinerary/api';
import type { SelectedRoute } from './map/routeOverlay';
import { CompareRoutes } from './optimization/CompareRoutes';
import { createOptimizationClient, type OptimizationResponse, type SubmitRequest } from './optimization/api';
import type { BuilderStop } from './route-builder/useRouteBuilder';

export type View = 'discovery' | 'itinerary' | 'comparison' | 'finance';
type Options = FilterOptions & { initialOrigin: Origin | null; initialAvailability: Availability | null };
type Profile = ProfileTerms & { version: number };
const discovery = createDiscoveryClient();
const optimizer = createOptimizationClient();
const defaultLeagueIds = new Set(['ncaa-mbb', 'ncaa-football', 'ncaa-fbs', 'ncaa-fcs', 'nfl', 'nba', 'pga']);
const referenceKey = (ref: AssignmentRef) => JSON.stringify([ref.eventId, ref.sessionId ?? null]);

const emptyProfile: ProfileTerms = {
  work: { hourlyUsd: null, fixedFeeCents: null, minimumBillableSeconds: 0, eligible: ['setup', 'game', 'teardown'] },
  travelHourlyUsd: '0', mileageUsdPerMile: '0', vehicleUsdPerMile: '0', perDiemCents: 0,
  paidTravel: ['drive'], extraCommitted: [], flagMissingWorkPay: true,
};

function Compensation() {
  const profile = useQuery({ queryKey: ['profile'], queryFn: async () => {
    try {
      return await api<Profile>('/finance/profiles/default');
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  } });
  if (profile.isPending) return <p role="status">Loading compensation…</p>;
  if (profile.error) return <p role="alert">{profile.error.message}</p>;
  return <section className="sk-account">
    <h1>Compensation</h1>
    <CompensationProfileForm initial={profile.data ?? emptyProfile} version={profile.data?.version ?? 0}
      save={async (expectedVersion, terms) => {
        await api('/finance/profiles/default', { method: 'PUT', body: JSON.stringify({ expectedVersion, terms }) });
        await profile.refetch();
      }} />
  </section>;
}

function AssignmentStatusEditor({ refValue, label }: { refValue: AssignmentRef; label: string }) {
  const params = new URLSearchParams({ eventId: refValue.eventId });
  if (refValue.sessionId) params.set('sessionId', refValue.sessionId);
  const url = `/finance/assignments?${params}`;
  const [errorMessage, setErrorMessage] = useState('');
  const setting = useQuery({ queryKey: ['assignment-setting', url], queryFn: async () => {
    try {
      return await api<{ version: number; value: { status: AssignmentStatus; workOverride?: unknown } }>(url);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  } });
  return <section aria-label={`Work status for ${label}`}>
    <h3>{label}</h3>
    <AssignmentStatusSelect value={setting.data?.value.status ?? 'unassessed'} disabled={setting.isFetching}
      onChange={next => {
        setErrorMessage('');
        void api(url, { method: 'PUT', body: JSON.stringify({
          expectedVersion: setting.data?.version ?? 0,
          terms: { status: next, workOverride: setting.data?.value.workOverride ?? null },
        }) }).then(() => setting.refetch()).catch(error => setErrorMessage(error.message));
      }} />
    {(setting.error || errorMessage) && <p role="alert">{setting.error?.message ?? errorMessage}</p>}
  </section>;
}

function selectionSet(picks: Record<string, { ref: AssignmentRef; kind: Selection }>): SelectionSet {
  const entries = Object.values(picks);
  return {
    required: entries.filter(item => item.kind === 'required' || item.kind === 'final').map(item => item.ref),
    preferred: entries.filter(item => item.kind === 'preferred').map(item => item.ref),
    excluded: entries.filter(item => item.kind === 'excluded').map(item => item.ref),
    finalRef: entries.find(item => item.kind === 'final')?.ref ?? null,
  };
}

function planningFilters(launch: PlanLaunch): SubmitRequest['input']['filters'] {
  const { sportId, leagueId, leagueIds, teamId, localDateFrom, localDateThrough } = launch.filters;
  const leagues = [...new Set([...(leagueIds ?? []), ...(leagueId ? [leagueId] : [])])].sort();
  const dates = calendarAvailability(localDateFrom, localDateThrough, launch.planningTimeZone);
  const searchWindow = dates && intersectAvailability(launch.availability, dates);
  return {
    localDateFrom, localDateThrough, ...(sportId ? { sportIds: [sportId] } : {}),
    ...(leagues.length ? { leagueIds: leagues } : {}), ...(teamId ? { teamIds: [teamId] } : {}),
    ...searchWindow,
  };
}

function selectedRoute(result: OptimizationResult, networkVersion: string, labels: Record<string, string>,
                       destinationPoints: Record<string, { latitude: number; longitude: number } | null>): SelectedRoute {
  return {
    resultId: result.id, networkVersion,
    origin: result.validation.legEstimates[0]?.pair.origin.point,
    stops: result.orderedRefs.map((ref, index) => ({
      ref, name: labels[ref.eventId] ?? ref.eventId,
      point: destinationPoints[ref.eventId] ?? result.validation.legEstimates[index]?.pair.destination.point ?? null,
      final: index === result.orderedRefs.length - 1,
    })),
    legs: result.validation.legEstimates.map((estimate, index) => ({ name: `Road leg ${index + 1}`, estimate })),
  };
}

export function Workspace({ view, setView, fixture }: { view: View; setView: (view: View) => void; fixture: boolean }) {
  const options = useQuery({ queryKey: ['workspace-options'], queryFn: () => api<Options>('/workspace/options') });
  const [picks, setPicks] = useState<Record<string, { ref: AssignmentRef; kind: Selection }>>({});
  const [builderPlan, setBuilderPlan] = useState<Partial<Plan>>();
  const [builderLabels, setBuilderLabels] = useState<Record<string, string>>({});
  const [assignment, setAssignment] = useState<{ ref: AssignmentRef; label: string }>();
  const [request, setRequest] = useState<SubmitRequest>();
  const [jobId, setJobId] = useState<string>();
  const [activeResult, setActiveResult] = useState<string>();
  const [suggestion, setSuggestion] = useState<ResultSelection>();
  const [details, setDetails] = useState<OptimizationResult>();
  const [expense, setExpense] = useState<ExpenseTarget>();
  const [problem, setProblem] = useState('');
  const job = useQuery({
    queryKey: ['optimization-job', jobId], enabled: Boolean(jobId),
    queryFn: ({ signal }) => optimizer.get(jobId!, signal),
    refetchInterval: query => ['queued', 'running'].includes(query.state.data?.status ?? 'queued') ? 700 : false,
  });
  const refs = useMemo(() => [...new Set(job.data?.results.flatMap(
    result => result.orderedRefs.map(ref => ref.eventId),
  ) ?? [])], [job.data]);
  const resultEvents = useQuery({
    queryKey: ['comparison-events', refs], enabled: refs.length > 0,
    queryFn: async ({ signal }) => Object.fromEntries((await Promise.allSettled(
      refs.map(id => discovery.event(id, signal)),
    )).flatMap(item => item.status === 'fulfilled' ? [[item.value.event.id, item.value]] : [])),
  });
  const style = useQuery({
    queryKey: ['national-basemap'],
    enabled: !fixture && import.meta.env.VITE_SCOREKEEPER_BASEMAP === 'openfreemap',
    queryFn: async ({ signal }): Promise<StyleSpecification> => {
      const response = await fetch('https://tiles.openfreemap.org/styles/liberty', {
        signal, credentials: 'omit', referrerPolicy: 'no-referrer',
      });
      if (!response.ok) throw new Error('The basemap is currently unavailable');
      return response.json();
    },
    staleTime: Infinity,
  });

  const labels = Object.fromEntries(Object.entries(resultEvents.data ?? {}).map(([id, row]) => [id, row.event.name]));
  const points = Object.fromEntries(Object.entries(resultEvents.data ?? {}).map(([id, row]) => [id, row.venue?.point ?? null]));
  const selected = job.data?.results.find(result => result.id === activeResult);
  const overlay = useMemo(() => selected && job.data
    ? selectedRoute(selected, job.data.snapshot.networkVersion, labels, points) : undefined,
  // Existing route geometry is re-read only when its frozen result or venue display facts change.
  [selected, job.data?.snapshot.networkVersion, resultEvents.data]);
  const selection = selectionSet(picks);
  const discoverySelections = useMemo(() => Object.fromEntries(
    Object.values(picks).map(item => [item.ref.eventId, item.kind]),
  ), [picks]);
  const assignments = [...selection.required.filter(ref => referenceKey(ref) !== referenceKey(selection.finalRef ?? { eventId: '' })),
    ...selection.preferred, ...(selection.finalRef ? [selection.finalRef] : [])];

  async function submit(next: SubmitRequest) {
    setProblem('');
    setView('comparison');
    try {
      const result = await optimizer.submit(next);
      setRequest(next);
      setJobId(result.id);
      setActiveResult(undefined);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'The search could not start.');
    }
  }

  function searchInput(launch: PlanLaunch, stops: BuilderStop[]): SubmitRequest['input'] {
    const selectedRefs = stops.map(stop => stop.ref).filter(ref => picks[referenceKey(ref)]?.kind !== 'excluded');
    const orderedRefs = [...new Map([...selectedRefs, ...assignments].map(ref => [referenceKey(ref), ref])).values()];
    const required = [...selection.required, ...selectedRefs.filter(ref => !picks[referenceKey(ref)])];
    return { ...launch, filters: planningFilters(launch), searchScope: {}, profileId: 'default', orderedRefs,
      fixedCommitments: [], selections: { ...selection, required }, action: 'generate' };
  }

  function explore(launch: PlanLaunch, stops: BuilderStop[]) {
    void submit({
      input: searchInput(launch, stops),
      objective: 'compare', requestedCount: 3, idempotencyKey: crypto.randomUUID(),
    });
  }

  function rerun(launch?: PlanLaunch, stops: BuilderStop[] = []) {
    if (request) void submit({ ...request, input: launch ? searchInput(launch, stops) : request.input,
      idempotencyKey: crypto.randomUUID() });
  }

  if (options.isPending) return <p className="sk-account" role="status">Loading the workspace…</p>;
  if (options.error) return <section className="sk-account">
    <h1>Planning workspace</h1><p role="alert">{options.error.message}</p>
    <button onClick={() => void options.refetch()}>Try again</button>
  </section>;

  return <>
    {view === 'finance' && <Compensation />}
    <div hidden={view === 'finance'}>
      <DiscoveryWorkspace client={discovery} filterOptions={options.data!}
        initialOrigin={options.data?.initialOrigin ?? undefined}
        initialAvailability={options.data?.initialAvailability ?? undefined}
        initialFilters={{ leagueIds: options.data?.leagues.filter(league => defaultLeagueIds.has(league.id)).map(league => league.id) }}
        mode={view === 'comparison' ? 'compare' : view === 'itinerary' ? 'my-routes' : 'discovery'}
        mapStyle={style.data}
        mapAttribution={style.data ? { title: '© OpenMapTiles · © OpenStreetMap contributors',
          url: 'https://www.openstreetmap.org/copyright' } : undefined}
        selections={discoverySelections}
        selectedRoute={overlay}
        onSelection={(ref, kind) => setPicks(prior => {
          const retained = Object.fromEntries(Object.entries(prior).filter(([, item]) => kind !== 'final' || item.kind !== 'final'));
          return { ...retained, [referenceKey(ref)]: { ref, kind } };
        })}
        onReviewBuilder={(launch, stops) => {
          const orderedRefs = stops.map(stop => stop.ref);
          setBuilderLabels(Object.fromEntries(stops.map(stop => [referenceKey(stop.ref), stop.label])));
          setBuilderPlan({ ...launch, filters: planningFilters(launch), orderedRefs, fixedCommitments: [], selections: selection });
          setAssignment(undefined);
          setSuggestion(undefined);
          setView('itinerary');
        }}
        onWorkStatus={(ref, label) => setAssignment({ ref, label })}
        onParkingEstimate={ref => {
          const id = `parking:${referenceKey(ref)}`;
          setExpense({ lineId: id, expenseId: id, expenseKind: 'parking',
            assignmentRef: ref, reason: 'A parking forecast can be included in your route estimate.' });
        }}
        onExploreRoutes={explore}
        renderPlanning={({ launchInput, stops, focusMap }) => {
          if (view === 'itinerary') {
            const initialPlan: Partial<Plan> = builderPlan ?? { ...launchInput, filters: launchInput ? planningFilters(launchInput) : {},
              orderedRefs: stops.length ? stops.map(stop => stop.ref) : assignments, selections: selection };
            return <><ItineraryWorkspace initialPlan={initialPlan} initialLabels={builderLabels} focusOnMount={Boolean(builderPlan)} suggestion={suggestion}
              onSuggestionApplied={() => setSuggestion(undefined)}
              onSearch={response => {
                const result = response as OptimizationResponse;
                setRequest(undefined);
                setJobId(result.id);
                setActiveResult(undefined);
                setView('comparison');
              }} />
            </>;
          }
          if (view !== 'comparison') return null;
          const previousSearch = Boolean(request && (!launchInput ||
            JSON.stringify(request.input) !== JSON.stringify(searchInput(launchInput, stops))));
          return <>
            {problem && <p role="alert">{problem}</p>}
            {job.error && <p role="alert">{job.error.message}</p>}
            {job.data ? <CompareRoutes job={job.data} selectedResultId={activeResult}
              previousSearch={previousSearch} retryDisabled={Boolean(request && !launchInput)}
              assignmentLabel={ref => labels[ref.eventId] ?? ref.eventId}
              onShowOnMap={route => { setActiveResult(route.resultId); focusMap(); }}
              onViewDetails={route => setDetails(job.data?.results.find(result => result.id === route.resultId))}
              onUseRoute={route => {
                setAssignment(undefined);
                setBuilderPlan(undefined);
                setSuggestion({ jobId: route.jobId, resultId: route.resultId,
                  targetDraftId: route.originatingDraft?.draftId });
                setView('itinerary');
              }}
              onAddEstimate={(_route, line) => setExpense(editableTarget(line) ?? undefined)}
              onRetry={() => {
                if (request && launchInput) rerun(launchInput, stops);
                else if (!request) setView('itinerary');
              }} onNarrowSearch={() => setView('discovery')} />
              : !problem && <p role="status">{jobId ? 'Loading the comparison…' : 'Start a route search from Discover.'}</p>}
          </>;
        }} />
    </div>
    {assignment && <div className="sk-detail" role="dialog" aria-label="Edit work status">
      <button onClick={() => setAssignment(undefined)}>Close work status</button>
      <AssignmentStatusEditor refValue={assignment.ref} label={assignment.label} />
    </div>}
    {details && <div className="sk-detail" role="dialog" aria-modal="false" aria-label="Route details">
      <button onClick={() => setDetails(undefined)}>Close details</button>
      <h2>Route details</h2>
      <FinancePanel ledger={details.ledger as Ledger} validationStatus={details.validation.status} />
      <ol>{details.validation.timeline.map((interval, index) => <li key={index}>
        {interval.kind} · {interval.startUtc} to {interval.endUtc}
      </li>)}</ol>
    </div>}
    {expense && <div className="sk-detail" role="dialog" aria-modal="false" aria-label="Expense estimate">
      <button onClick={() => setExpense(undefined)}>Close estimate</button>
      <ExpenseEstimateEditor target={expense} assignmentLabel={labels[expense.assignmentRef.eventId]}
        ports={createExpenseEstimatePorts(apiBase, () => { setExpense(undefined); rerun(); })} />
    </div>}
  </>;
}
