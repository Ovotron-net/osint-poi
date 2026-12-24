import { describe, expect, it, vi } from "vitest"

import {
  loadRuntimeConfig,
  parseRuntimeConfig,
  RuntimeConfigError,
} from "@/config"

const OIDC = {
  authority: "https://idp.example.test/realms/osint-poi",
  clientId: "osint-poi-web",
}

describe("parseRuntimeConfig", () => {
  it("accepts http(s) URLs and drops trailing slashes", () => {
    expect(
      parseRuntimeConfig({
        apiBaseUrl: "https://api.example.test/",
        oidc: { ...OIDC, authority: `${OIDC.authority}/` },
      })
    ).toEqual({ apiBaseUrl: "https://api.example.test", oidc: OIDC })
  })

  it.each([
    ["not an object", "nope"],
    ["missing apiBaseUrl", { oidc: OIDC }],
    ["non-string apiBaseUrl", { apiBaseUrl: 42, oidc: OIDC }],
    ["not a URL", { apiBaseUrl: "api", oidc: OIDC }],
    ["non-http scheme", { apiBaseUrl: "javascript:alert(1)", oidc: OIDC }],
    ["missing oidc", { apiBaseUrl: "https://api.test" }],
    ["oidc not an object", { apiBaseUrl: "https://api.test", oidc: "x" }],
    [
      "missing authority",
      { apiBaseUrl: "https://api.test", oidc: { clientId: "c" } },
    ],
    [
      "authority not http(s)",
      {
        apiBaseUrl: "https://api.test",
        oidc: { ...OIDC, authority: "ftp://idp.test" },
      },
    ],
    [
      "missing clientId",
      { apiBaseUrl: "https://api.test", oidc: { authority: OIDC.authority } },
    ],
    [
      "blank clientId",
      { apiBaseUrl: "https://api.test", oidc: { ...OIDC, clientId: " " } },
    ],
  ])("rejects %s", (_label, raw) => {
    expect(() => parseRuntimeConfig(raw)).toThrow(RuntimeConfigError)
  })
})

describe("loadRuntimeConfig", () => {
  it("fetches /config.json bypassing the cache, so redeploys take effect", async () => {
    const fetchFn = vi.fn(async () =>
      Response.json({ apiBaseUrl: "http://127.0.0.1:8000", oidc: OIDC })
    )

    const config = await loadRuntimeConfig(fetchFn)

    expect(config.apiBaseUrl).toBe("http://127.0.0.1:8000")
    expect(config.oidc).toEqual(OIDC)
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
