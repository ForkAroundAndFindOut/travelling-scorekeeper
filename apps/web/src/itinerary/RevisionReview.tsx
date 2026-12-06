import {useEffect, useRef, useState} from 'react'
import {editorApi, RequestError, type Assessment, type Draft, type ExportFormat, type Revision} from './api'

export function AssessmentSummary({value, showLedger = true}: {value: Assessment; showLedger?: boolean}) {
  return <div>
    <p>{value.validation?.status ?? value.status ?? 'Pending'} · {value.freshness}
      {value.assessmentTime && <> · <time dateTime={value.assessmentTime}>{value.assessmentTime}</time></>}
    </p>
    {showLedger && value.ledger && <p>{value.ledger.status ?? value.ledger.pricingStatus} · Net{' '}
      {value.ledger.netCents == null ? 'unknown' : usd(value.ledger.netCents)}</p>}
  </div>
}

export function usd(cents: number): string {
  return new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'}).format(cents / 100)
}

export function RevisionReview({api, draft, onClose}: {
  api: ReturnType<typeof editorApi>; draft: Draft; onClose: () => void
}) {
  const box = useRef<HTMLDialogElement>(null)
  const [revisions, setRevisions] = useState<Revision[]>([])
  const [view, setView] = useState<Draft | null>(null)
  const [feedback, setFeedback] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const dialog = box.current
    dialog?.showModal()
    let active = true
    api.revisions(draft).then(response => {
      if (active) setRevisions(response.items)
    }).catch(error => { if (active) setFeedback(error.message) })
    return () => { active = false; dialog?.close() }
  // A background assessment or head edit leaves this chooser open.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, draft.id])

  async function select(version: string) {
    setView(null)
    setFeedback('')
    if (!version) return
    setBusy(true)
    try {
      setView(await api.review(draft.id, Number(version)))
    } catch (error) {
      setFeedback((error as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function download(format: ExportFormat) {
    if (!view) return
    setBusy(true)
    try {
      const result = await api.download(view, format)
      const url = URL.createObjectURL(result)
      const link = document.createElement('a')
      link.href = url
      link.download = `itinerary-r${view.version}.${format}`
      document.body.append(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (error) {
      if (error instanceof RequestError && error.code === 'EXPORT_REVIEW_CHANGED') {
        setView(null)
        setFeedback('The assessment changed. Select and review a revision again.')
        try { setRevisions((await api.revisions(draft)).items) } catch { /* Selection still requires a fresh read. */ }
      } else {
        setFeedback((error as Error).message)
      }
    } finally {
      setBusy(false)
    }
  }

  return <dialog ref={box} className="tsw-dialog" aria-labelledby="tsw-review-title" onCancel={event => {
    event.preventDefault()
    onClose()
  }}>
    <div className="tsw-actions tsw-heading">
      <h2 id="tsw-review-title">Review and export</h2>
      <button type="button" onClick={onClose} autoFocus>Close</button>
    </div>
    <label>Revision
      <select value={view?.version || ''} disabled={busy} onChange={event => void select(event.target.value)}>
        <option value="">Choose a saved revision</option>
        {revisions.map(item => <option key={item.revision} value={item.revision}>
          Revision {item.revision} · {item.updatedAt}
        </option>)}
      </select>
    </label>
    {feedback && <p role="alert">{feedback}</p>}
    {view && <>
      <h3>Approved snapshot and ledger</h3>
      <AssessmentSummary value={view.approved}/>
      {view.approved.ledger && <ul>{view.approved.ledger.lines.map((line, index) =>
        <li key={line.id ?? line.lineId ?? index}>{line.label ?? line.kind} ·{' '}
          {line.amountCents == null ? 'Unknown' : usd(line.amountCents)}</li>)}</ul>}
      <h3>Current assessment</h3>
      <AssessmentSummary value={view.assessment}/>
      {!!view.untimedWorkCount && <p>{view.untimedWorkCount} untimed assignment(s) omitted from the calendar.</p>}
      <div className="tsw-actions">
        <button type="button" onClick={() => void download('csv')} disabled={busy}>Download CSV</button>
        <button type="button" onClick={() => void download('html')} disabled={busy}>Download printable HTML</button>
        <button type="button" onClick={() => void download('ics')} disabled={busy}>Download calendar</button>
      </div>
    </>}
  </dialog>
}
