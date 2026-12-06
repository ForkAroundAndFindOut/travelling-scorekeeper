import { apiBase as defaultApiBase } from '../hosting';
import {useEffect, useMemo, useRef, useState, type FormEvent} from 'react'
import {
  blankPlan, editorApi, referenceKey, RequestError, sameRef, type AssignmentRef, type Cost, type Draft,
  type DraftSummary, type OptimizeAction, type Plan, type Preview, type ResultSelection, type SelectionKind,
} from './api'
import {AssessmentSummary, RevisionReview, usd} from './RevisionReview'
import {TravelSettings} from './TravelSettings'
import './itinerary.css'

export type ItineraryWorkspaceProps = {
  apiBase?: string
  fetcher?: typeof fetch
  activeDraftId?: string
  initialPlan?: Partial<Plan>
  focusOnMount?: boolean
  initialLabels?: Record<string, string>
  assignment?: {ref: AssignmentRef; label: string; selection?: SelectionKind}
  suggestion?: ResultSelection
  expense?: Cost
  onOpenDraft?: (id: string) => void
  onSuggestionApplied?: (draft: Draft) => void
  onSearch?: (response: unknown, action: OptimizeAction) => void
}

const selections = ['required', 'preferred', 'excluded'] as const

function relabel(plan: Plan, ref: AssignmentRef, kind: SelectionKind | 'optional' | 'remove' | 'final'): Plan {
  const next = {...plan.selections}
  for (const group of selections) next[group] = next[group].filter(value => !sameRef(value, ref))
  let orderedRefs = [...plan.orderedRefs]
  if (kind === 'remove' || kind === 'excluded') orderedRefs = orderedRefs.filter(value => !sameRef(value, ref))
  else if (!orderedRefs.some(value => sameRef(value, ref))) orderedRefs.push(ref)
  if (kind === 'final') {
    next.finalRef = ref
    next.required.push(ref)
  } else if (kind !== 'remove' && kind !== 'optional') {
    next[kind].push(ref)
  }
  if (kind !== 'final' && kind !== 'required' && sameRef(next.finalRef, ref)) next.finalRef = null
  if (next.finalRef) orderedRefs = [...orderedRefs.filter(value => !sameRef(value, next.finalRef)), next.finalRef]
  return withOrder({...plan, selections: next}, orderedRefs)
}

function withOrder(plan: Plan, orderedRefs: AssignmentRef[]): Plan {
  const overrides = plan.travelOverrides?.filter(leg => {
    const index = orderedRefs.findIndex(ref => sameRef(ref, leg.toRef))
    return index >= 0 && sameRef(orderedRefs[index - 1] ?? null, leg.fromRef ?? null)
  })
  return {...plan, orderedRefs, travelOverrides: overrides}
}

function allStops(plan: Plan): AssignmentRef[] {
  return [...new Map([
    ...plan.orderedRefs, ...plan.selections.required, ...plan.selections.preferred, ...plan.selections.excluded,
  ].map(ref => [referenceKey(ref), ref])).values()]
}

function selectedKind(plan: Plan, ref: AssignmentRef): SelectionKind | 'optional' | 'final' {
  if (sameRef(plan.selections.finalRef, ref)) return 'final'
  return selections.find(kind => plan.selections[kind].some(value => sameRef(value, ref))) ?? 'optional'
}

export function ItineraryWorkspace({
  apiBase = defaultApiBase, fetcher = fetch, activeDraftId, initialPlan, focusOnMount, initialLabels, assignment, suggestion, expense,
  onOpenDraft, onSuggestionApplied, onSearch,
}: ItineraryWorkspaceProps) {
  const api = useMemo(() => editorApi(apiBase, fetcher), [apiBase, fetcher])
  const [library, setLibrary] = useState<DraftSummary[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [plan, setPlan] = useState<Plan>(() => ({...blankPlan(), ...initialPlan}))
  const [title, setTitle] = useState('Untitled route')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [problem, setProblem] = useState('')
  const [reviewOpen, setReviewOpen] = useState(false)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [cost, setCost] = useState<Cost | null>(null)
  const [conflict, setConflict] = useState(false)
  const [replacing, setReplacing] = useState<AssignmentRef | null>(null)
  const adoptionKey = useRef('')
  const initialEditor = useRef<HTMLHeadingElement>(null)
  const reviewTrigger = useRef<HTMLButtonElement>(null)
  const active = useRef<string | undefined>(undefined)
  const expenseInput = useRef<HTMLInputElement>(null)
  const eventInput = useRef<HTMLInputElement>(null)
  const lastAssignment = useRef<typeof assignment>(undefined)
  const saveRetry = useRef<{body: string; key: string} | null>(null)
  const changed = !draft || JSON.stringify(plan) !== JSON.stringify(draft.plan) || title !== draft.title

  useEffect(() => { if (focusOnMount) initialEditor.current?.focus() }, [focusOnMount])

  function install(value: Draft, focus = false) {
    active.current = value.id
    setDraft(value)
    setPlan(value.plan)
    setTitle(value.title)
    setConflict(false)
    setReplacing(null)
    if (focus) {
      onOpenDraft?.(value.id)
      window.requestAnimationFrame(() => initialEditor.current?.focus())
    }
  }

  useEffect(() => {
    let current = true
    api.list().then(result => {
      if (current) { setLibrary(result.items); setCursor(result.nextCursor) }
    }).catch(error => { if (current) setProblem(error.message) })
    return () => { current = false }
  }, [api])

  useEffect(() => {
    if (!activeDraftId || active.current === activeDraftId) return
    let current = true
    api.get(activeDraftId).then(value => { if (current) install(value) })
      .catch(error => { if (current) setProblem(error.message) })
    return () => { current = false }
  // A shell route change can open a draft directly.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, activeDraftId])

  useEffect(() => {
    if (!draft) return
    const id = draft.id
    const version = draft.version
    let current = true
    const timer = window.setInterval(() => {
      api.get(id).then(value => {
        if (current && active.current === id) {
          if (value.version === version) setDraft(value)
          if (value.version > version) setConflict(true)
        }
      }).catch(error => {
        if (current && error instanceof RequestError && (error.status === 401 || error.status === 404)) {
          active.current = undefined
          setDraft(null)
          setPlan(blankPlan())
          setTitle('Untitled route')
          setReviewOpen(false)
          setProblem(error.message)
        }
      })
    }, 1800)
    return () => { current = false; window.clearInterval(timer) }
  }, [api, draft?.id, draft?.version])

  useEffect(() => {
    if (!assignment || lastAssignment.current === assignment || (activeDraftId && draft?.id !== activeDraftId)) return
    lastAssignment.current = assignment
    setPlan(previous => relabel(previous, assignment.ref, assignment.selection ?? 'optional'))
  }, [activeDraftId, assignment, draft?.id])

  useEffect(() => {
    if (!expense) return
    setCost(expense)
    window.requestAnimationFrame(() => expenseInput.current?.focus())
  }, [expense])

  useEffect(() => {
    if (!suggestion) return
    let current = true
    api.preview(suggestion).then(value => {
      if (current) { adoptionKey.current = crypto.randomUUID(); setPreview(value) }
    }).catch(error => { if (current) setProblem(error.message) })
    return () => { current = false }
  }, [api, suggestion])

  function label(ref: AssignmentRef) {
    if (assignment && sameRef(ref, assignment.ref)) return assignment.label
    const snapshot = draft?.assessment.snapshot ?? draft?.assessment.previous?.snapshot ?? draft?.approved.snapshot
    return snapshot?.stops?.find(stop => sameRef(stop.assignmentRef, ref))?.label ?? initialLabels?.[referenceKey(ref)] ??
      (ref.sessionId ? `${ref.eventId} / ${ref.sessionId}` : ref.eventId)
  }

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setProblem('')
    setMessage('')
    try {
      await action()
    } catch (error) {
      setProblem((error as Error).message)
      if (error instanceof RequestError && error.code === 'ITINERARY_VERSION_CONFLICT') setConflict(true)
    } finally {
      setBusy(false)
    }
  }

  async function refreshLibrary() {
    try {
      const result = await api.list()
      setLibrary(result.items)
      setCursor(result.nextCursor)
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  function newDraft() {
    active.current = undefined
    setDraft(null)
    setPlan({...blankPlan(), ...initialPlan})
    setTitle('Untitled route')
    setMessage('')
    setProblem('')
    setConflict(false)
    setCost(null)
    setReplacing(null)
    window.requestAnimationFrame(() => initialEditor.current?.focus())
  }

  async function save() {
    const body = JSON.stringify([draft?.id, draft?.version, title, plan])
    if (saveRetry.current?.body !== body) saveRetry.current = {body, key: crypto.randomUUID()}
    const key = saveRetry.current.key
    const value = await (draft ? api.save(draft, title, plan, key) : api.create(title, plan, key))
    saveRetry.current = null
    install(value)
    onOpenDraft?.(value.id)
    setMessage(`Revision ${value.version} saved. Assessment pending.`)
    await refreshLibrary()
  }

  function editRef(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const eventId = String(fields.get('eventId')).trim()
    const sessionId = String(fields.get('sessionId')).trim()
    if (!eventId) return
    const ref = {eventId, ...(sessionId ? {sessionId} : {})}
    if (replacing) {
      if (allStops(plan).some(existing => sameRef(existing, ref) && !sameRef(existing, replacing))) {
        setProblem('That assignment is already on this draft.')
        return
      }
      const swap = (item: AssignmentRef) => sameRef(item, replacing) ? ref : item
      const previous = plan.selections
      setPlan(withOrder({...plan, selections: {
        required: previous.required.map(swap), preferred: previous.preferred.map(swap),
        excluded: previous.excluded.map(swap), finalRef: previous.finalRef && swap(previous.finalRef),
      }}, plan.orderedRefs.map(swap)))
      setReplacing(null)
      setProblem('')
    } else {
      setPlan(relabel(plan, ref, 'optional'))
    }
    event.currentTarget.reset()
  }

  function reorder(ref: AssignmentRef, delta: number) {
    const items = [...plan.orderedRefs]
    const index = items.findIndex(value => sameRef(value, ref))
    const destination = index + delta
    if (index < 0 || destination < 0 || destination >= items.length ||
      sameRef(plan.selections.finalRef, ref) || sameRef(plan.selections.finalRef, items[destination])) return
    const [item] = items.splice(index, 1)
    items.splice(destination, 0, item)
    setPlan(withOrder(plan, items))
  }

  function saveExpense(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!draft || !cost) return
    const form = new FormData(event.currentTarget)
    const lineId = cost.expenseLineId ?? cost.lineId
    const assignmentRef = cost.ref ?? cost.assignmentRef
    void run(async () => {
      const value = await api.expense(draft, {
        lineId, assignmentRef, kind: cost.kind ?? cost.expenseKind,
        status: form.get('status'), amountCents: Number(form.get('amount')),
      })
      install(value)
      setCost(null)
      setMessage('Expense saved. Repricing pending.')
      await refreshLibrary()
    })
  }

  async function adopt() {
    if (!preview) return
    try {
      const value = await api.adopt(preview, adoptionKey.current)
      install(value, true)
      setPreview(null)
      onSuggestionApplied?.(value)
      setMessage('Suggestion saved to My routes.')
      await refreshLibrary()
    } catch (error) {
      if (error instanceof RequestError && error.details?.preview) {
        adoptionKey.current = crypto.randomUUID()
        setPreview(error.details.preview)
      }
      throw error
    }
  }

  const validation = draft?.assessment.validation ?? draft?.assessment.previous?.validation
  const timeline = validation?.timeline ?? []
  const ledger = draft?.assessment.ledger ?? draft?.assessment.previous?.ledger

  return <div className="tsw">
    <aside className="tsw-library" aria-label="My routes">
      <div className="tsw-actions tsw-heading"><h2>My routes</h2>
        <button type="button" onClick={newDraft} disabled={busy}>New route</button>
      </div>
      {!library.length && <p>Save a route to find it here.</p>}
      <ul>{library.map(item => <li key={item.id}>
        <button type="button" aria-current={draft?.id === item.id ? 'page' : undefined} disabled={busy}
          onClick={() => void run(async () => install(await api.get(item.id), true))}>
          {item.title} <small>Revision {item.version}</small>
        </button>
      </li>)}</ul>
      {cursor && <button type="button" disabled={busy} onClick={() => void run(async () => {
        const result = await api.list(cursor)
        setLibrary(items => [...items, ...result.items])
        setCursor(result.nextCursor)
      })}>More routes</button>}
    </aside>
    <div className="tsw-editor">
      <header>
        <h2 ref={initialEditor} tabIndex={-1}>{draft ? 'Edit route' : 'New itinerary'}</h2>
        <label>Route name <input value={title} maxLength={160} onChange={event => setTitle(event.target.value)}/></label>
        <div className="tsw-actions">
          <button type="button" className="tsw-primary" disabled={busy || !changed || !title.trim() || conflict}
            onClick={() => void run(save)}>Save route</button>
          <button type="button" disabled={busy || !draft || conflict} onClick={() => void run(async () => {
            if (!draft) return
            if (changed) { await save(); return }
            await api.validate(draft)
            setDraft(await api.get(draft.id))
            setMessage('Assessment requested.')
          })}>Recalculate</button>
          {draft && <button type="button" ref={reviewTrigger} onClick={() => setReviewOpen(true)}>Review and export</button>}
        </div>
        {message && <p role="status">{message}</p>}
        {problem && <p role="alert">{problem}</p>}
        {conflict && draft && <p role="status">A newer revision is available.{' '}
          <button type="button" disabled={busy} onClick={() => void run(async () => install(await api.get(draft.id)))}>
            Reload saved revision
          </button>
        </p>}
      </header>
      {preview && <section aria-label="Review suggested route">
        <h3>Review suggested route</h3>
        <ol>{preview.orderedRefs.map(ref => <li key={referenceKey(ref)}>{label(ref)}</li>)}</ol>
        {!!preview.changes.length && <ul>{preview.changes.map((change, index) =>
          <li key={index}><strong>{change.field}</strong> changed</li>)}</ul>}
        {preview.blockers.map(blocker => <p role="alert" key={blocker.field}>
          Locked input changed: {blocker.field.replace('selections.', '')}
        </p>)}
        <div className="tsw-actions">
          <button type="button" disabled={busy || !!preview.blockers.length}
            onClick={() => void run(adopt)}>Adopt suggestion</button>
          <button type="button" onClick={() => setPreview(null)}>Close suggestion</button>
        </div>
      </section>}
      <div className="tsw-columns">
        <div>
          <section aria-label="Assignments">
            <h3>Assignments</h3>
            <form className="tsw-fields" onSubmit={editRef}>
              <label>Event ID <input name="eventId" ref={eventInput} required/></label>
              <label>Session ID <input name="sessionId"/></label>
              <button type="submit" disabled={busy}>{replacing ? 'Replace assignment' : 'Add assignment'}</button>
              {replacing && <button type="button" onClick={() => setReplacing(null)}>Cancel replacement</button>}
            </form>
            {replacing && <p role="status">Replacing {label(replacing)}.</p>}
            <ol className="tsw-stops">{allStops(plan).map(ref => {
              const index = plan.orderedRefs.findIndex(value => sameRef(value, ref))
              return <li key={referenceKey(ref)}>
                <strong>{label(ref)}</strong>
                <label className="tsw-inline">Selection
                  <select aria-label={`Selection for ${label(ref)}`} value={selectedKind(plan, ref)}
                    onChange={event => setPlan(relabel(plan, ref, event.target.value as SelectionKind | 'optional' | 'final'))}>
                    <option value="optional">Optional</option><option value="required">Required</option>
                    <option value="preferred">Preferred</option><option value="excluded">Excluded</option>
                    <option value="final">Required and final</option>
                  </select>
                </label>
                <div className="tsw-actions">
                  <button type="button" aria-label={`Move ${label(ref)} up`} disabled={index <= 0 || sameRef(ref, plan.selections.finalRef)}
                    onClick={() => reorder(ref, -1)}>Move up</button>
                  <button type="button" aria-label={`Move ${label(ref)} down`}
                    disabled={index < 0 || index >= plan.orderedRefs.length - 1 ||
                      sameRef(plan.orderedRefs[index + 1], plan.selections.finalRef)}
                    onClick={() => reorder(ref, 1)}>Move down</button>
                  <button type="button" onClick={() => setPlan(relabel(plan, ref, 'remove'))}>
                    Remove<span className="tsw-visually-hidden"> {label(ref)}</span>
                  </button>
                  <button type="button" onClick={() => { setReplacing(ref); eventInput.current?.focus() }}>
                    Replace<span className="tsw-visually-hidden"> {label(ref)}</span>
                  </button>
                </div>
              </li>
            })}</ol>
          </section>
          <TravelSettings plan={plan} onChange={setPlan} disabled={busy}/>
        </div>
        <div>
          <section aria-label="Timeline and feasibility">
            <h3>Timeline and feasibility</h3>
            {draft ? <AssessmentSummary value={draft.assessment} showLedger={false}/> : <p>Save the route to assess it.</p>}
            {(draft?.assessment.freshness === 'stale' || draft?.reviewRequired) && <p role="status">
              Schedule or travel facts changed. The approved snapshot and selections are retained.
            </p>}
            {draft?.assessment.status === 'complete' && draft.assessment.validation &&
              draft.assessment.freshness === 'current' && draft.reviewRequired &&
              <button type="button" disabled={busy || changed || conflict} onClick={() => void run(async () => {
                install(await api.approve(draft))
                setMessage('Current assessment approved as a new revision.')
                await refreshLibrary()
              })}>Approve current assessment</button>}
            {validation?.minimumSlackSeconds != null && <p>Minimum slack {Math.floor(validation.minimumSlackSeconds / 60)} min</p>}
            {[...validation?.violations ?? [], ...validation?.warnings ?? []].map((reason, index) =>
              <p key={index}>{reason.message}{reason.refs?.length ? ` Â· ${reason.refs.map(label).join(', ')}` : ''}</p>)}
            {!!timeline.length && <ol>{timeline.map((item, index) => <li key={index}>
              <strong>{item.kind}{item.ref ? ` Â· ${label(item.ref)}` : ''}</strong>{' '}
              <time dateTime={item.startUtc}>{displayTime(item.startUtc, item.displayZone || plan.planningTimeZone)}</time>
              {' â€“ '}<time dateTime={item.endUtc}>{displayTime(item.endUtc, item.displayZone || plan.planningTimeZone)}</time>
            </li>)}</ol>}
          </section>
          {ledger && <section aria-label="Itinerary costs">
            <h3>Itinerary costs</h3>
            <p>Net {ledger.netCents == null ? 'unknown' : usd(ledger.netCents)}</p>
            <ul>{ledger.lines.map((line, index) => <li key={line.id ?? line.lineId ?? index}>
              {line.label ?? line.kind} Â· {line.amountCents == null ? 'Unknown' : usd(line.amountCents)}
              {' Â· '}{line.valuation ?? line.status}
            </li>)}</ul>
            {ledger.missingLines?.map((line, index) => <p key={line.expenseLineId ?? line.lineId ?? index}>
              {line.reason}{' '}<button type="button" onClick={() => {
                setCost(line)
                window.requestAnimationFrame(() => expenseInput.current?.focus())
              }}>Add estimate</button>
            </p>)}
          </section>}
          {cost && <section aria-label="Edit expense">
            <h3>Edit expense</h3>
            <p>{cost.reason}</p>
            <form onSubmit={saveExpense} className="tsw-fields">
              <label>Amount (USD cents) <input ref={expenseInput} name="amount" type="number" min="0" step="1" required/></label>
              <label>Basis <select name="status"><option value="forecast">Forecast</option><option value="actual">Actual</option></select></label>
              <button type="submit" disabled={busy || !draft || changed || conflict}>Save expense</button>
            </form>
          </section>}
          {draft && onSearch && <section aria-label="Optimization actions" className="tsw-actions">
            {([['improve', 'Improve'], ['find_more', 'Find more'], ['explore', 'Explore alternatives']] as const).map(([action, name]) =>
              (action !== 'explore' || draft.adoptedFrom) &&
                <button key={action} type="button" disabled={changed || busy || conflict}
                  onClick={() => void run(async () => onSearch(await api.improve(draft, action), action))}>{name}</button>)}
          </section>}
        </div>
      </div>
    </div>
    {reviewOpen && draft && <RevisionReview api={api} draft={draft} onClose={() => {
      setReviewOpen(false)
      window.requestAnimationFrame(() => reviewTrigger.current?.focus())
    }}/>}
  </div>
}

function displayTime(value: string, zone = 'UTC') {
  try {
    return new Intl.DateTimeFormat(undefined, {
      timeZone: zone, month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
    }).format(new Date(value))
  } catch {
    return value
  }
}
