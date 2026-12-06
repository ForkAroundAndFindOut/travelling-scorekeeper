import { useEffect, useRef, useState } from "react"
import type { DiscoveryClient, DiscoveryResult, SearchInput } from "./types"

export function useDiscovery(client: DiscoveryClient, input: SearchInput, active: boolean) {
  const [result, setResult] = useState<DiscoveryResult>()
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState("")
  const [retry, setRetry] = useState(0)
  const current = useRef<{ client: DiscoveryClient; input: SearchInput; abort: AbortController } | null>(null)
  const resultInput = useRef<SearchInput | null>(null)
  const more = useRef<AbortController | null>(null)

  useEffect(() => {
    if (!active) {
      setLoading(false)
      return
    }
    const ticket = { client, input, abort: new AbortController() }
    current.current = ticket
    setError("")
    setLoading(true)
    const timer = window.setTimeout(async () => {
      try {
        const response = await client.search(input, null, ticket.abort.signal)
        if (current.current === ticket) {
          resultInput.current = input
          setResult(response)
        }
      } catch (failure) {
        if (current.current === ticket) setError(String((failure as Error).message))
      } finally {
        if (current.current === ticket) setLoading(false)
      }
    }, 180)
    return () => {
      window.clearTimeout(timer)
      current.current = null
      ticket.abort.abort()
      more.current?.abort()
      more.current = null
    }
  }, [client, input, active, retry])

  async function loadMore() {
    const ticket = current.current
    if (!ticket || loading || !result?.nextCursor || resultInput.current !== ticket.input || more.current) return
    const controller = new AbortController()
    more.current = controller
    setLoading(true)
    setError("")
    try {
      const page = await ticket.client.search(ticket.input, result.nextCursor, controller.signal)
      if (current.current === ticket) {
        setResult({ ...page, events: [...result.events, ...page.events], unlocated: [...result.unlocated, ...page.unlocated] })
      }
    } catch (failure) {
      if (current.current === ticket) setError(String((failure as Error).message))
    } finally {
      if (current.current === ticket) {
        setLoading(false)
        more.current = null
      }
    }
  }

  return { result: resultInput.current === input ? result : undefined, loading, error, loadMore,
    refresh: () => setRetry(value => value + 1) }
}
