import type {AssignmentRef, FixedCommitment, PlanInput, Policy} from '../../../../contracts/v1/types'

export type {AssignmentRef, FixedCommitment}
export type SelectionKind = 'required' | 'preferred' | 'excluded'
export type OptimizeAction = 'improve' | 'find_more' | 'explore'
export type ExportFormat = 'csv' | 'html' | 'ics'
export type Plan = Partial<Omit<PlanInput, 'orderedRefs' | 'selections' | 'policy' | 'fixedCommitments' | 'availability'>> & {
  orderedRefs: AssignmentRef[]
  selections: Record<SelectionKind, AssignmentRef[]> & {finalRef: AssignmentRef | null}
  policy: Policy & {maxDailyDriveHours: number; minimumRestHours: number}
  fixedCommitments: FixedCommitment[]
  planningTimeZone?: string
  availability?: {fromUtc?: string; untilUtc?: string}
  departureUtc?: string | null
  travelOverrides?: {fromRef?: AssignmentRef; toRef: AssignmentRef; durationSeconds: number; costCents: number | null}[]
}
export type Moment = {
  kind: string; startUtc: string; endUtc: string; displayZone?: string; provenance?: string; ref?: AssignmentRef
}
export type Validation = {
  status: 'feasible' | 'infeasible' | 'indeterminate'
  minimumSlackSeconds?: number | null
  timeline?: Moment[]
  violations?: {code: string; message: string; refs?: AssignmentRef[]}[]
  warnings?: {code: string; message: string; refs?: AssignmentRef[]}[]
}
export type MoneyLine = {
  id?: string; lineId?: string; label?: string; kind?: string; amountCents: number | null
  unit?: string; valuation?: string; status?: string; reason?: string
}
export type Cost = {
  expenseLineId?: string; lineId?: string; kind?: string; expenseKind?: string; reason: string
  ref?: AssignmentRef; assignmentRef?: AssignmentRef
}
export type Ledger = {
  status?: string; pricingStatus?: string; netCents?: number | null; lines: MoneyLine[]
  totals?: MoneyLine[]; missingLines?: Cost[]; assumptions?: string[]
}
export type Assessment = {
  status?: string; freshness: string; assessmentTime: string | null
  validation?: Validation | null; ledger?: Ledger | null; previous?: Assessment | null
  snapshot?: {stops?: {assignmentRef: AssignmentRef; label: string; status?: string; location?: string}[]}
}
export type Draft = {
  id: string; title: string; version: number; updatedAt: string; plan: Plan
  approved: Assessment; assessment: Assessment; reviewToken: string; reviewRequired?: boolean; untimedWorkCount?: number
  adoptedFrom?: ResultSelection | null
}
export type DraftSummary = Pick<Draft, 'id' | 'title' | 'version' | 'updatedAt'>
export type Revision = {revision: number; title: string; updatedAt: string; assessmentStatus: string}
export type ResultSelection = {jobId: string; resultId: string; targetDraftId?: string | null}
export type Preview = ResultSelection & {
  currentDraftVersion: number | null; previewFingerprint: string; originatingDraftVersion?: number | null
  changes: {field: string; from: unknown; to: unknown}[]; blockers: {field: string; reason: string}[]
  orderedRefs: AssignmentRef[]
}

export class RequestError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: {preview?: Preview; currentVersion?: number},
  ) {
    super(message)
  }
}

export function referenceKey(ref: AssignmentRef): string {
  return JSON.stringify([ref.eventId, ref.sessionId ?? null])
}

export function sameRef(left: AssignmentRef | null, right: AssignmentRef | null): boolean {
  return left === null || right === null ? left === right : referenceKey(left) === referenceKey(right)
}

export function blankPlan(): Plan {
  return {
    orderedRefs: [], selections: {required: [], preferred: [], excluded: [], finalRef: null},
    policy: {maxDailyDriveHours: 12, minimumRestHours: 8}, fixedCommitments: [],
  }
}

export function editorApi(apiBase: string, fetcher: typeof fetch) {
  const url = (suffix = '') => `${apiBase.replace(/\/$/, '')}/itineraries${suffix}`
  const path = (id: string) => `/${encodeURIComponent(id)}`

  async function request<T>(suffix: string, options?: RequestInit): Promise<T> {
    const response = await fetcher(url(suffix), {credentials: 'same-origin', ...options})
    if (!response.ok) {
      const problem = await response.json().catch(() => ({}))
      throw new RequestError(response.status, problem.code, problem.message || 'Unable to load the itinerary.',
                             problem.details)
    }
    return response.json() as Promise<T>
  }

  function mutate<T>(suffix: string, payload: object, method = 'POST', key: string = crypto.randomUUID()) {
    return request<T>(suffix, {
      method, headers: {'Content-Type': 'application/json', 'Idempotency-Key': key}, body: JSON.stringify(payload),
    })
  }

  return {
    list: (cursor?: string) => request<{items: DraftSummary[]; nextCursor: string | null}>(
      cursor ? `?cursor=${encodeURIComponent(cursor)}` : '',
    ),
    get: (id: string) => request<Draft>(path(id)),
    create: (title: string, plan: Plan, key?: string) => mutate<Draft>('', {title, plan}, 'POST', key),
    save: (draft: Draft, title: string, plan: Plan, key?: string) =>
      mutate<Draft>(path(draft.id), {expectedDraftVersion: draft.version, title, plan}, 'PATCH', key),
    validate: (draft: Draft) => mutate(`${path(draft.id)}/validate`, {expectedDraftVersion: draft.version}),
    improve: (draft: Draft, action: OptimizeAction) =>
      mutate(`${path(draft.id)}/improve`, {expectedDraftVersion: draft.version, action}),
    expense: (draft: Draft, expense: object) =>
      mutate<Draft>(`${path(draft.id)}/expenses`, {expectedDraftVersion: draft.version, expense}),
    revisions: (draft: Draft) => request<{items: Revision[]}>(`${path(draft.id)}/revisions`),
    review: (id: string, revision: number) => request<Draft>(`${path(id)}/revisions/${revision}`),
    approve: (draft: Draft) => mutate<Draft>(`${path(draft.id)}/approve`, {
      expectedDraftVersion: draft.version, reviewToken: draft.reviewToken,
    }),
    preview: (selection: ResultSelection) => mutate<Preview>('/adopt/preview', selection),
    adopt: (preview: Preview, key: string) => mutate<Draft>('/adopt', {
      jobId: preview.jobId, resultId: preview.resultId, targetDraftId: preview.targetDraftId ?? null,
      expectedDraftVersion: preview.currentDraftVersion, previewFingerprint: preview.previewFingerprint,
      idempotencyKey: key,
    }, 'POST', key),
    async download(draft: Draft, format: ExportFormat) {
      const query = new URLSearchParams({format, revision: String(draft.version), reviewToken: draft.reviewToken})
      const response = await fetcher(url(`${path(draft.id)}/export?${query}`), {credentials: 'same-origin'})
      if (!response.ok) {
        const problem = await response.json().catch(() => ({}))
        throw new RequestError(response.status, problem.code, problem.message || 'Unable to download the revision.')
      }
      return response.blob()
    },
  }
}
