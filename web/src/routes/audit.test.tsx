import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router"
import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { RuntimeConfig } from "@/config"
import type { AuditEventsPage, Me } from "@/lib/api"
import { createAppRouter } from "@/router"
import { fakeAuth } from "@/test-auth"

const CONFIG: RuntimeConfig = {
  apiBaseUrl: "http://api.test",
  oidc: { authority: "https://idp.test/realms/r", clientId: "web" },
}
const CASE = "7d1f0a52-9c1e-4e7e-9a55-0f7d8d1b2c3e"

const AUDITOR: Me = {
  subject: "auditor-1",
  username: "auditor",
  name: "Audi Tor",
  email: null,
  roles: ["auditor_dpo"],
  permissions: ["audit:read", "case:read-legal-basis"],
}
const ANALYST: Me = {
  ...AUDITOR,
  subject: "analyst-1",
  roles: ["analyst"],
  permissions: ["case:create", "case:execute", "case:read"],
}

const PAGE: AuditEventsPage = {
  events: [
    {
      seq: 12,
      occurred_at: "2026-12-24T09:30:00Z",
      actor_id: "bob",
      action: "system.ping",
      case_id: CASE,
      ip_address: "10.0.0.7",
      details: { workflow_id: "ping-2" },
    },
    {
      seq: 11,
      occurred_at: "2026-12-24T09:00:00Z",
      actor_id: "alice",
      action: "audit.read",
      case_id: null,
      ip_address: null,
      details: {},
    },
  ],
  next_before_seq: 11,
}

function stubApi(me: Me, events: AuditEventsPage | number = PAGE) {
  const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
    const { pathname } = new URL(url)
    if (pathname === "/me") return Response.json(me)
    if (pathname === "/audit/actions") {
      return Response.json(["audit.read", "system.ping"])
    }
    if (pathname === "/audit/events") {
      return typeof events === "number"
        ? new Response(null, { status: events })
        : Response.json(events)
    }
    return Response.json({ status: "ok" })
  })
  vi.stubGlobal("fetch", fetchMock)
  return fetchMock
}

function eventCalls(fetchMock: ReturnType<typeof stubApi>) {
  return fetchMock.mock.calls
    .map(([url]) => new URL(url))
    .filter((url) => url.pathname === "/audit/events")
    .map((url) => url.search)
}

function renderApp(me: Me, path: string) {
  const auth = fakeAuth({ subject: me.subject, displayName: me.name ?? "" })
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  const router = createAppRouter(
    CONFIG,
    queryClient,
    auth,
    createMemoryHistory({ initialEntries: [path] })
  )
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  )
  return router
}

describe("audit page", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("shows the newest events to an Auditor/DPO", async () => {
    const fetchMock = stubApi(AUDITOR)

    renderApp(AUDITOR, "/audit")

    const table = await screen.findByRole("table")
    const rows = within(table).getAllByRole("row")
    expect(rows).toHaveLength(3)
    expect(rows[1]).toHaveTextContent("bob")
    expect(rows[1]).toHaveTextContent("system.ping")
    expect(rows[1]).toHaveTextContent(CASE)
    expect(rows[1]).toHaveTextContent("10.0.0.7")
    expect(rows[1]).toHaveTextContent('"workflow_id": "ping-2"')
    expect(eventCalls(fetchMock)).toEqual(["?limit=50"])
    const [, init] = fetchMock.mock.calls.find(([url]) =>
      url.includes("/audit/events")
    )!
    expect(new Headers(init?.headers).get("Authorization")).toBe(
      "Bearer test-token"
    )
  })

  it("links to the page from the header for those allowed to read it", async () => {
    stubApi(AUDITOR)

    renderApp(AUDITOR, "/")

    expect(
      await screen.findByRole("link", { name: "Audit log" })
    ).toHaveAttribute("href", "/audit")
  })

  it("keeps the page and its link from everyone else, without asking the API", async () => {
    const fetchMock = stubApi(ANALYST)

    renderApp(ANALYST, "/audit")

    expect(
      await screen.findByText("The audit log is for the Auditor/DPO role.")
    ).toBeInTheDocument()
    expect(
      screen.queryByRole("link", { name: "Audit log" })
    ).not.toBeInTheDocument()
    expect(eventCalls(fetchMock)).toEqual([])
  })

  it("applies the filters through the URL and starts from the newest page", async () => {
    const fetchMock = stubApi(AUDITOR)
    const router = renderApp(AUDITOR, "/audit?before_seq=30")
    await screen.findByRole("table")

    await userEvent.type(screen.getByLabelText("Actor"), "bob")
    await userEvent.type(screen.getByLabelText("Case ID"), CASE)
    await userEvent.selectOptions(
      await screen.findByLabelText("Action"),
      "system.ping"
    )
    await userEvent.click(screen.getByRole("button", { name: "Apply" }))

    await vi.waitFor(() =>
      expect(router.state.location.search).toEqual({
        actor_id: "bob",
        case_id: CASE,
        action: "system.ping",
      })
    )
    await vi.waitFor(() =>
      expect(eventCalls(fetchMock).at(-1)).toBe(
        `?actor_id=bob&case_id=${CASE}&action=system.ping&limit=50`
      )
    )
  })

  it("filters by a time range given in local time", async () => {
    stubApi(AUDITOR)
    const router = renderApp(AUDITOR, "/audit")
    await screen.findByRole("table")

    await userEvent.type(screen.getByLabelText("From"), "2026-12-24T09:00")
    await userEvent.click(screen.getByRole("button", { name: "Apply" }))

    await vi.waitFor(() =>
      expect(router.state.location.search).toEqual({
        occurred_from: new Date("2026-12-24T09:00").toISOString(),
      })
    )
  })

  it("pages to older events with the cursor and back to the newest", async () => {
    const fetchMock = stubApi(AUDITOR)
    const router = renderApp(AUDITOR, "/audit?action=system.ping")
    await screen.findByRole("table")

    await userEvent.click(screen.getByRole("button", { name: "Older" }))

    await vi.waitFor(() =>
      expect(eventCalls(fetchMock).at(-1)).toBe(
        "?action=system.ping&before_seq=11&limit=50"
      )
    )
    await userEvent.click(screen.getByRole("button", { name: "Newest" }))
    await vi.waitFor(() =>
      expect(router.state.location.search).toEqual({ action: "system.ping" })
    )
  })

  it("marks the previous rows as stale while new filters load", async () => {
    stubApi(AUDITOR)
    renderApp(AUDITOR, "/audit")
    const table = await screen.findByRole("table")
    let release!: () => void
    vi.mocked(fetch).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          release = () => resolve(Response.json({ ...PAGE, events: [] }))
        })
    )

    await userEvent.type(screen.getByLabelText("Actor"), "carol")
    await userEvent.click(screen.getByRole("button", { name: "Apply" }))

    await vi.waitFor(() =>
      expect(table.closest("[aria-busy]")).toHaveAttribute("aria-busy", "true")
    )
    release()
    expect(await screen.findByText("No events match.")).toBeInTheDocument()
  })

  it("marks cached rows as stale while a page seen before is read again", async () => {
    stubApi(AUDITOR)
    renderApp(AUDITOR, "/audit")
    await screen.findByRole("table")
    const region = () => screen.getByRole("table").closest("[aria-busy]")
    await userEvent.click(screen.getByRole("button", { name: "Older" }))
    await vi.waitFor(() =>
      expect(screen.getByRole("button", { name: "Newest" })).toBeEnabled()
    )
    await vi.waitFor(() =>
      expect(region()).toHaveAttribute("aria-busy", "false")
    )
    let release!: () => void
    vi.mocked(fetch).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          release = () => resolve(Response.json(PAGE))
        })
    )

    await userEvent.click(screen.getByRole("button", { name: "Newest" }))

    await vi.waitFor(() =>
      expect(region()).toHaveAttribute("aria-busy", "true")
    )
    release()
    await vi.waitFor(() =>
      expect(region()).toHaveAttribute("aria-busy", "false")
    )
  })

  it("has no older page after the last one", async () => {
    stubApi(AUDITOR, { ...PAGE, next_before_seq: null })

    renderApp(AUDITOR, "/audit")

    await screen.findByRole("table")
    expect(screen.getByRole("button", { name: "Older" })).toBeDisabled()
    expect(screen.getByRole("button", { name: "Newest" })).toBeDisabled()
  })

  it("filters by an actor or case clicked in the table", async () => {
    stubApi(AUDITOR)
    const router = renderApp(AUDITOR, "/audit")
    await screen.findByRole("table")

    await userEvent.click(screen.getByRole("button", { name: "bob" }))
    await vi.waitFor(() =>
      expect(router.state.location.search).toEqual({ actor_id: "bob" })
    )
    await userEvent.click(await screen.findByRole("button", { name: CASE }))
    await vi.waitFor(() =>
      expect(router.state.location.search).toEqual({
        actor_id: "bob",
        case_id: CASE,
      })
    )
  })

  it("says when the filters are invalid", async () => {
    stubApi(AUDITOR, 422)

    renderApp(AUDITOR, "/audit?case_id=nope")

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The API rejected these filters"
    )
  })

  it("says when the audit log is unavailable", async () => {
    stubApi(AUDITOR, 503)

    renderApp(AUDITOR, "/audit")

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The audit log is unavailable"
    )
  })
})
