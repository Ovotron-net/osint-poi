/**
 * The audit page's filters and page cursor, kept in the URL so a filtered
 * view can be bookmarked or shared and the browser's back button pages back.
 * Keys match the API's query parameters (GET /audit/events).
 */
export type AuditSearch = {
  actor_id?: string
  case_id?: string
  action?: string
  /** ISO 8601 with an offset; inclusive. */
  occurred_from?: string
  /** ISO 8601 with an offset; exclusive. */
  occurred_to?: string
  /** Only events older than this sequence number: the next page. */
  before_seq?: number
}

const TEXT_KEYS = [
  "actor_id",
  "case_id",
  "action",
  "occurred_from",
  "occurred_to",
] as const

/** validateSearch for the audit route: unknown keys and junk values are dropped. */
export function parseAuditSearch(raw: Record<string, unknown>): AuditSearch {
  const search: AuditSearch = {}
  for (const key of TEXT_KEYS) {
    const value = raw[key]
    // The router parses `?actor_id=123` as a number; it is still an ID.
    if (typeof value === "string" || typeof value === "number") {
      const text = String(value).trim()
      if (text !== "") search[key] = text
    }
  }
  const before = Number(raw.before_seq)
  if (Number.isSafeInteger(before) && before >= 1) search.before_seq = before
  return search
}

/** Query string for GET /audit/events. */
export function auditQueryString(search: AuditSearch, limit: number): string {
  const params = new URLSearchParams()
  for (const key of TEXT_KEYS) {
    const value = search[key]
    if (value !== undefined) params.set(key, value)
  }
  if (search.before_seq !== undefined) {
    params.set("before_seq", String(search.before_seq))
  }
  params.set("limit", String(limit))
  return params.toString()
}

/** A `<input type="datetime-local">` value, in the browser's time zone, as ISO 8601 UTC. */
export function localInputToIso(value: string): string | undefined {
  if (value === "") return undefined
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString()
}

/** ISO 8601 as a `<input type="datetime-local">` value in the browser's time zone. */
export function isoToLocalInput(iso: string | undefined): string {
  if (iso === undefined) return ""
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ""
  const pad = (n: number) => String(n).padStart(2, "0")
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}`
  )
}
