import { apiBase } from '../hosting';
import type { BookmarkInput, DiscoveryClient, Origin, Point, SearchInput } from "./types"

export function createDiscoveryClient(prefix = apiBase, transport: typeof fetch = fetch): DiscoveryClient {
  async function request<T>(path: string, signal?: AbortSignal, method = "GET", input?: unknown): Promise<T> {
    const response = await transport(prefix + path, {
      method, signal, credentials: "same-origin", cache: "no-store",
      ...(input === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(input) }),
    })
    if (!response.ok) {
      let problem: { message?: string } | undefined
      try { problem = await response.json() } catch { /* Allow the shell to return a non-JSON error. */ }
      throw new Error(problem?.message ?? `Request failed (${response.status}).`)
    }
    return response.status === 204 ? undefined as T : response.json() as Promise<T>
  }

  function query(input: SearchInput) {
    const result = new URLSearchParams()
    for (const [key, value] of Object.entries({ ...input.filters, ...input.availability })) {
      if (Array.isArray(value)) {
        for (const id of value) result.append(key, id)
      } else if (value) result.set(key, value)
    }
    return result
  }

  return {
    search(input, cursor, signal) {
      const params = query(input)
      params.set("limit", "6")
      if (input.bbox) params.set("bbox", input.bbox.join(","))
      if (input.radiusMiles !== undefined) params.set("radiusMiles", String(input.radiusMiles))
      if (input.includeUnlocated === false) params.set("includeUnlocated", "false")
      if (input.origin) {
        params.set("originLatitude", String(input.origin.latitude))
        params.set("originLongitude", String(input.origin.longitude))
      }
      if (cursor) params.set("cursor", cursor)
      return request("/events?" + params, signal)
    },
    event: (id, signal) => request("/events/" + encodeURIComponent(id), signal),
    venue: (id, input, signal) => request("/venues/" + encodeURIComponent(id) + "?" + query(input), signal),
    dataHealth: signal => request("/discovery/data-health", signal),
    searchOrigins: (q, signal) => request("/origins/search?" + new URLSearchParams({ q }), signal),
    resolveZones: (point: Point, signal) => request("/origins/resolve-zone", signal, "POST", point),
    origins: signal => request("/origins", signal),
    saveOrigin: (origin: Origin) => request("/origins", undefined, "POST", origin),
    deleteOrigin: id => request("/origins/" + encodeURIComponent(id), undefined, "DELETE"),
    pins: signal => request("/pins", signal),
    savePin: (pin: BookmarkInput) => request("/pins", undefined, "POST", pin),
    deletePin: id => request("/pins/" + encodeURIComponent(id), undefined, "DELETE"),
    routeGeometry: (input, signal) => request("/routes/geometry", signal, "POST", input),
  }
}
