import { describe, expect, it } from "vitest"

import {
  auditQueryString,
  isoToLocalInput,
  localInputToIso,
  parseAuditSearch,
} from "@/lib/audit-search"

describe("parseAuditSearch", () => {
  it("keeps the known filters and the cursor", () => {
    expect(
      parseAuditSearch({
        actor_id: " bob ",
        case_id: "7d1f0a52-9c1e-4e7e-9a55-0f7d8d1b2c3e",
        action: "system.ping",
        occurred_from: "2026-12-01T00:00:00.000Z",
        occurred_to: "2026-12-02T00:00:00.000Z",
        before_seq: 40,
      })
    ).toEqual({
      actor_id: "bob",
      case_id: "7d1f0a52-9c1e-4e7e-9a55-0f7d8d1b2c3e",
      action: "system.ping",
      occurred_from: "2026-12-01T00:00:00.000Z",
      occurred_to: "2026-12-02T00:00:00.000Z",
      before_seq: 40,
    })
  })

  it("treats a numeric-looking ID as text", () => {
    expect(parseAuditSearch({ actor_id: 123 })).toEqual({ actor_id: "123" })
  })

  it.each([
    [{ before_seq: 0 }],
    [{ before_seq: -3 }],
    [{ before_seq: 1.5 }],
    [{ before_seq: "x" }],
    [{ actor_id: "" }],
    [{ actor_id: { nested: 1 } }],
    [{ unknown: "y" }],
  ])("drops junk: %j", (raw) => {
    expect(parseAuditSearch(raw)).toEqual({})
  })
})

describe("auditQueryString", () => {
  it("sends only the filters that are set, plus the page size", () => {
    expect(auditQueryString({ actor_id: "bob", before_seq: 9 }, 50)).toBe(
      "actor_id=bob&before_seq=9&limit=50"
    )
  })

  it("encodes offsets in times", () => {
    expect(
      auditQueryString({ occurred_from: "2026-12-01T00:00:00+02:00" }, 10)
    ).toBe("occurred_from=2026-12-01T00%3A00%3A00%2B02%3A00&limit=10")
  })
})

describe("local time inputs", () => {
  it("round-trips through ISO 8601", () => {
    const iso = localInputToIso("2026-12-24T09:30")
    expect(iso).toMatch(/Z$/)
    expect(isoToLocalInput(iso)).toBe("2026-12-24T09:30")
  })

  it("treats empty and invalid values as no filter", () => {
    expect(localInputToIso("")).toBeUndefined()
    expect(localInputToIso("nonsense")).toBeUndefined()
    expect(isoToLocalInput(undefined)).toBe("")
    expect(isoToLocalInput("nonsense")).toBe("")
  })
})
