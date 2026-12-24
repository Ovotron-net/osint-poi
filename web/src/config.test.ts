import { describe, expect, it, vi } from "vitest"

import {
  loadRuntimeConfig,
  parseRuntimeConfig,
  RuntimeConfigError,
} from "@/config"

describe("parseRuntimeConfig", () => {
  it("accepts an http(s) apiBaseUrl and drops a trailing slash", () => {
    expect(
      parseRuntimeConfig({ apiBaseUrl: "https://api.example.test/" })
    ).toEqual({
      apiBaseUrl: "https://api.example.test",
    })
  })

  it.each([
    ["not an object", "nope"],
    ["missing apiBaseUrl", {}],
    ["non-string apiBaseUrl", { apiBaseUrl: 42 }],
    ["not a URL", { apiBaseUrl: "api" }],
    ["non-http scheme", { apiBaseUrl: "javascript:alert(1)" }],
  ])("rejects %s", (_label, raw) => {
    expect(() => parseRuntimeConfig(raw)).toThrow(RuntimeConfigError)
  })
})

describe("loadRuntimeConfig", () => {
  it("fetches /config.json bypassing the cache, so redeploys take effect", async () => {
    const fetchFn = vi.fn(async () =>
      Response.json({ apiBaseUrl: "http://127.0.0.1:8000" })
    )

    const config = await loadRuntimeConfig(fetchFn)

    expect(config.apiBaseUrl).toBe("http://127.0.0.1:8000")
    expect(fetchFn).toHaveBeenCalledWith("/config.json", { cache: "no-store" })
  })

  it("fails clearly when config.json is missing", async () => {
    const fetchFn = vi.fn(
      async () => new Response("not found", { status: 404 })
    )

    await expect(loadRuntimeConfig(fetchFn)).rejects.toThrow(
      /config\.json.*404/
    )
  })
})
