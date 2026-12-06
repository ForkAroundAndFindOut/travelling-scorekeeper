import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import type { AssignmentRef, PlanLaunch } from '../discovery/types'
import { referenceKey } from '../itinerary/api'

export type RoutePreview = {
  orderedRefs: AssignmentRef[]
  status: 'feasible' | 'infeasible' | 'indeterminate'
  optimal: boolean
  driveSeconds: number | null
  finishUtc: string | null
  stops: { ref: AssignmentRef; driveSeconds: number | null; arrivalUtc: string | null }[]
  conflicts: { ref: AssignmentRef | null; fromRef: AssignmentRef | null; code: string; message: string; lateSeconds: number | null }[]
}
export type BuilderStop = { ref: AssignmentRef; label: string; detail?: string }

export function useRouteBuilder(launch: PlanLaunch | null) {
  const [stops, setStops] = useState<BuilderStop[]>([])
  const [manual, setManual] = useState(false)
  const [revision, setRevision] = useState(0)
  const [preview, setPreview] = useState<RoutePreview | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const generation = useRef(0)
  const input = useMemo(() => launch ? (({ filters: _filters, ...rest }) => rest)(launch) : null,
    // A date filter changes discovery, not route planning.
    [JSON.stringify(launch && { ...launch, filters: undefined })])
  const refsKey = JSON.stringify(stops.map(stop => stop.ref))
  const inputKey = JSON.stringify(input)

  function invalidate() { generation.current += 1; setPreview(null); setError('') }
  function add(ref: AssignmentRef, label: string, detail?: string) {
    if (stops.some(stop => referenceKey(stop.ref) === referenceKey(ref))) return
    invalidate(); setStops(current => current.some(stop => referenceKey(stop.ref) === referenceKey(ref)) ? current : [...current, { ref, label, detail }])
  }
  function remove(ref: AssignmentRef) {
    invalidate(); setStops(current => current.filter(stop => referenceKey(stop.ref) !== referenceKey(ref)))
  }
  function move(from: number, to: number) {
    if (from < 0 || to < 0 || from >= stops.length || to >= stops.length || from === to) return
    invalidate(); setManual(true)
    setStops(current => { const next = [...current]; next.splice(to, 0, next.splice(from, 1)[0]); return next })
  }
  function optimize() { invalidate(); setManual(false); setRevision(value => value + 1) }
  function retry() { invalidate(); setRevision(value => value + 1) }

  useEffect(() => {
    const current = ++generation.current
    if (!input || !stops.length) { setPending(false); setPreview(null); return }
    const controller = new AbortController()
    setPending(true); setError(''); setPreview(null)
    void api<RoutePreview>('/route-builder/preview', {
      method: 'POST', signal: controller.signal,
      body: JSON.stringify({ input: { ...input, orderedRefs: stops.map(stop => stop.ref), profileId: 'default' }, optimize: !manual }),
    }).then(value => {
      if (generation.current !== current || controller.signal.aborted) return
      setPreview(value)
      if (!manual && value.orderedRefs.length === stops.length) {
        const byKey = new Map(stops.map(stop => [referenceKey(stop.ref), stop]))
        const ordered = value.orderedRefs.map(ref => byKey.get(referenceKey(ref)))
        if (ordered.every((stop): stop is BuilderStop => Boolean(stop)) &&
          JSON.stringify(ordered.map(stop => stop.ref)) !== refsKey) setStops(ordered)
      }
    }).catch(cause => {
      if (generation.current === current && !controller.signal.aborted) setError(cause instanceof Error ? cause.message : 'Unable to calculate this route.')
    }).finally(() => { if (generation.current === current && !controller.signal.aborted) setPending(false) })
    return () => { controller.abort(); generation.current += 1 }
  }, [inputKey, refsKey, manual, revision])

  return { stops, manual, preview, pending, error, add, remove, move, optimize, retry }
}
export type RouteBuilderState = ReturnType<typeof useRouteBuilder>
