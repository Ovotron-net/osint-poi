import { queryOptions } from "@tanstack/react-query"

import { auditQueryString, type AuditSearch } from "@/lib/audit-search"
import type { Auth } from "@/lib/auth"

export type Health = { status: "ok" }

export type Me = {
  subject: string
  username: string | null
  name: string | null
  email: string | null
  roles: string[]
  permissions: string[]
}

export type AuditEvent = {
  seq: number
  occurred_at: string
  actor_id: string
  action: string
  case_id: string | null
  ip_address: string | null
  details: Record<string, unknown>
}

export type AuditEventsPage = {
  events: AuditEvent[]
  /** Pass as before_seq for the next, older page; null on the last page. */
  next_before_seq: number | null
}

/** SEC-01 permission names, as GET /me reports them. */
export const Permission = {
  AUDIT_READ: "audit:read",
} as const

export function hasPermission(me: Me | undefined, permission: string): boolean {
  return me?.permissions.includes(permission) ?? false
}

export class ApiError extends Error {
  override name = "ApiError"
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/**
 * Every call to the API goes through here, so every call carries the bearer
 * token when the user is signed in (SEC-01).
 */
export async function apiFetch(
  apiBaseUrl: string,
  path: string,
  auth: Pick<Auth, "accessToken">,
  init: RequestInit = {}
): Promise<Response> {
  const headers = new Headers(init.headers)
  const token = await auth.accessToken()
  if (token !== null) {
    headers.set("Authorization", `Bearer ${token}`)
  }
  const response = await fetch(`${apiBaseUrl}${path}`, { ...init, headers })
  if (!response.ok) {
    throw new ApiError(
      response.status,
      `${init.method ?? "GET"} ${path} failed: HTTP ${response.status}`
    )
  }
  return response
}

/** After this long without a complete answer, the API counts as unreachable. */
export const HEALTH_TIMEOUT_MS = 5_000

export async function fetchHealth(
  apiBaseUrl: string,
  auth: Pick<Auth, "accessToken">,
  signal?: AbortSignal
): Promise<Health> {
  // The signal also covers reading the body.
  const timeout = AbortSignal.timeout(HEALTH_TIMEOUT_MS)
  const response = await apiFetch(apiBaseUrl, "/health", auth, {
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
  })
  return (await response.json()) as Health
}

export async function fetchMe(
  apiBaseUrl: string,
  auth: Pick<Auth, "accessToken">,
  signal?: AbortSignal
): Promise<Me> {
  const response = await apiFetch(apiBaseUrl, "/me", auth, { signal })
  return (await response.json()) as Me
}

/**
 * GET /me as a shared query, so every component that needs the caller's roles
 * or permissions reads one cached answer. `auth` only supplies the token, so
 * it is not part of the key.
 */
export function meQuery(
  apiBaseUrl: string,
  auth: Pick<Auth, "accessToken">,
  subject: string
) {
  // eslint-disable-next-line @tanstack/query/exhaustive-deps
  return queryOptions({
    queryKey: ["me", apiBaseUrl, subject],
    queryFn: ({ signal }) => fetchMe(apiBaseUrl, auth, signal),
  })
}

/** One page of the audit log (SEC-05). The server audits every call. */
export async function fetchAuditEvents(
  apiBaseUrl: string,
  auth: Pick<Auth, "accessToken">,
  search: AuditSearch,
  limit: number,
  signal?: AbortSignal
): Promise<AuditEventsPage> {
  const path = `/audit/events?${auditQueryString(search, limit)}`
  const response = await apiFetch(apiBaseUrl, path, auth, { signal })
  return (await response.json()) as AuditEventsPage
}

/** Every audited action name, for the action filter. */
export async function fetchAuditActions(
  apiBaseUrl: string,
  auth: Pick<Auth, "accessToken">,
  signal?: AbortSignal
): Promise<string[]> {
  const response = await apiFetch(apiBaseUrl, "/audit/actions", auth, {
    signal,
  })
  return (await response.json()) as string[]
}
