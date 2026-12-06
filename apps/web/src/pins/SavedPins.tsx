import { useEffect, useState } from "react"
import type { Bookmark, BookmarkInput, DiscoveryClient } from "../discovery/types"

export function usePins(client: DiscoveryClient) {
  const [pins, setPins] = useState<Bookmark[]>([])
  const [error, setError] = useState("")
  const [ready, setReady] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    setReady(false)
    setPins([])
    setError("")
    client.pins(controller.signal).then(items => {
      if (!controller.signal.aborted) {
        setPins(items)
        setReady(true)
      }
    }, failure => {
      if (!controller.signal.aborted) setError(failure.message)
    })
    return () => controller.abort()
  }, [client])

  async function toggle(input: BookmarkInput) {
    if (busy || !ready) return
    setBusy(true)
    setError("")
    try {
      const saved = pins.find(pin => input.eventId
        ? pin.eventId === input.eventId : !pin.eventId && pin.venueId === input.venueId)
      if (saved) {
        await client.deletePin(saved.id)
        setPins(items => items.filter(pin => pin.id !== saved.id))
      } else {
        const added = await client.savePin(input)
        setPins(items => [added, ...items.filter(pin => pin.id !== added.id)])
      }
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return { pins, toggle, error, disabled: busy || !ready }
}

export function SavedPins({ pins, open, disabled, error }: {
  pins: Bookmark[]
  open: (target: { kind: "venue" | "event"; id: string }) => void
  disabled: boolean
  error: string
}) {
  return <details className="w3-control-panel">
    <summary>Saved pins · {pins.length}</summary>
    {error && <p role="alert">{error}</p>}
    {pins.length === 0 && !error ? <p>{disabled ? "Loading saved pins…" : "No saved pins."}</p> :
      <ul className="w3-plain">{pins.map(pin => <li key={pin.id}>
        <button type="button" onClick={() => open(pin.eventId ? { kind: "event", id: pin.eventId } :
          { kind: "venue", id: pin.venueId })}>
          {pin.eventId ? "Open saved event" : "Open saved venue"} · {pin.notes || (pin.eventId ?? pin.venueId)}
        </button>
      </li>)}</ul>}
  </details>
}
