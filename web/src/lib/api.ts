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

export async function fetchHealth(
  apiBaseUrl: string,
  auth: Pick<Auth, "accessToken">,
  signal?: AbortSignal
): Promise<Health> {
  const response = await apiFetch(apiBaseUrl, "/health", auth, { signal })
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
