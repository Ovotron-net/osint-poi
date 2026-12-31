import { afterEach, describe, expect, it, vi } from "vitest"

import {
  apiFetch,
  ApiError,
  fetchHealth,
  fetchMe,
  HEALTH_TIMEOUT_MS,
} from "@/lib/api"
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

describe("fetchHealth", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  /** An API that accepts the request and never answers, but honours aborts. */
  function stubStalledFetch() {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init?: RequestInit) =>
          new Promise((_resolve, reject) => {
            const signal = init?.signal
            signal?.addEventListener("abort", () => reject(signal.reason))
          })
      )
    )
  }

  it("gives up on an API that stalls", async () => {
    stubStalledFetch()
    const deadline = new AbortController()
    const timeout = vi
      .spyOn(AbortSignal, "timeout")
      .mockReturnValue(deadline.signal)

    const call = fetchHealth(
      "http://api.test",
      fakeAuth(null),
      new AbortController().signal
    )
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled())
    deadline.abort(new DOMException("timed out", "TimeoutError"))

    await expect(call).rejects.toMatchObject({ name: "TimeoutError" })
    expect(timeout).toHaveBeenCalledWith(HEALTH_TIMEOUT_MS)
  })

  it("still stops when the caller cancels", async () => {
    stubStalledFetch()
    const caller = new AbortController()

    const call = fetchHealth("http://api.test", fakeAuth(null), caller.signal)
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled())
    caller.abort()

    await expect(call).rejects.toMatchObject({ name: "AbortError" })
  })
})
