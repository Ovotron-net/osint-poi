import { afterEach, describe, expect, it, vi } from "vitest"

import { apiFetch, ApiError, fetchMe } from "@/lib/api"
import { fakeAuth } from "@/test-auth"

function stubFetch(response: Response = Response.json({})) {
  const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => response)
  vi.stubGlobal("fetch", fetchMock)
  return fetchMock
}

function sentHeaders(fetchMock: ReturnType<typeof stubFetch>): Headers {
  return new Headers(fetchMock.mock.calls[0]?.[1]?.headers)
}

describe("apiFetch", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("sends the bearer token when signed in", async () => {
    const fetchMock = stubFetch()

    await apiFetch(
      "http://api.test",
      "/me",
      fakeAuth({ subject: "s", displayName: "S" }, "tok-1")
    )

    expect(fetchMock.mock.calls[0]?.[0]).toBe("http://api.test/me")
    expect(sentHeaders(fetchMock).get("Authorization")).toBe("Bearer tok-1")
  })

  it("keeps headers the caller set", async () => {
    const fetchMock = stubFetch()

    await apiFetch(
      "http://api.test",
      "/orchestration/ping",
      fakeAuth({ subject: "s", displayName: "S" }),
      { method: "POST", headers: { "Content-Type": "application/json" } }
    )

    expect(sentHeaders(fetchMock).get("Content-Type")).toBe("application/json")
    expect(sentHeaders(fetchMock).get("Authorization")).toBe(
      "Bearer test-token"
    )
  })

  it("sends no Authorization header when signed out", async () => {
    const fetchMock = stubFetch()

    await apiFetch("http://api.test", "/health", fakeAuth(null))

    expect(sentHeaders(fetchMock).has("Authorization")).toBe(false)
  })

  it("raises ApiError with the status on a failed call", async () => {
    stubFetch(new Response("", { status: 401 }))

    const call = fetchMe("http://api.test", fakeAuth(null))

    await expect(call).rejects.toBeInstanceOf(ApiError)
    await expect(call).rejects.toMatchObject({ status: 401 })
  })
})
