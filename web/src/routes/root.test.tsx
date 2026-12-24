import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { RuntimeConfig } from "@/config"
import { createAppRouter } from "@/router"
import { fakeAuth } from "@/test-auth"

const CONFIG: RuntimeConfig = {
  apiBaseUrl: "http://api.test",
  oidc: { authority: "https://idp.test/realms/r", clientId: "web" },
}

function renderApp(auth: ReturnType<typeof fakeAuth>, path = "/") {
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

function stubApi(me: object) {
  const fetchMock = vi.fn(async (url: string, _init?: RequestInit) =>
    url.endsWith("/me") ? Response.json(me) : Response.json({ status: "ok" })
  )
  vi.stubGlobal("fetch", fetchMock)
  return fetchMock
}

describe("app shell", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("sends a signed-out visitor to sign in and renders no page", async () => {
    const fetchMock = stubApi({})
    const auth = fakeAuth(null)

    renderApp(auth, "/?tab=x")

    expect(await screen.findByText("Signing in…")).toBeInTheDocument()
    expect(auth.signIn).toHaveBeenCalledWith("/?tab=x")
    expect(screen.queryByText("API status")).not.toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("shows the signed-in user with their role from the API", async () => {
    const fetchMock = stubApi({
      subject: "sub-1",
      username: "analyst",
      name: "Ana Lyst",
      email: null,
      roles: ["analyst"],
      permissions: ["case:read"],
    })

    renderApp(fakeAuth({ subject: "sub-1", displayName: "Ana Lyst" }, "tok-9"))

    expect(await screen.findByText("Analyst")).toBeInTheDocument()
    expect(screen.getByText("Ana Lyst")).toBeInTheDocument()
    expect(screen.getByText("API status")).toBeInTheDocument()
    const meCall = fetchMock.mock.calls.find(([url]) => url.endsWith("/me"))
    expect(new Headers(meCall?.[1]?.headers).get("Authorization")).toBe(
      "Bearer tok-9"
    )
  })

  it("says so when the user has no recognised role", async () => {
    stubApi({ subject: "s", name: "N", roles: [], permissions: [] })

    renderApp(fakeAuth({ subject: "s", displayName: "N" }))

    expect(await screen.findByText("No role")).toBeInTheDocument()
  })

  it("signs out at the identity provider", async () => {
    stubApi({ subject: "s", name: "N", roles: ["admin"], permissions: [] })
    const auth = fakeAuth({ subject: "s", displayName: "N" })
    renderApp(auth)

    await userEvent.click(
      await screen.findByRole("button", { name: "Sign out" })
    )

    expect(auth.signOut).toHaveBeenCalledOnce()
  })

  it("finishes sign-in on the callback route and returns to the saved page", async () => {
    stubApi({ subject: "s", name: "N", roles: [], permissions: [] })
    const auth = fakeAuth({ subject: "s", displayName: "N" })
    auth.completeSignIn.mockResolvedValue("/?from=callback")

    const router = renderApp(auth, "/auth/callback?code=c&state=s")

    expect(await screen.findByText("API status")).toBeInTheDocument()
    expect(auth.completeSignIn).toHaveBeenCalledOnce()
    expect(router.state.location.href).toBe("/?from=callback")
  })

  it("stays put on the callback when it is answering a silent renewal", async () => {
    stubApi({})
    const auth = fakeAuth(null)
    auth.completeSignIn.mockResolvedValue(null)

    const router = renderApp(auth, "/auth/callback?code=c&state=s")

    await vi.waitFor(() => expect(auth.completeSignIn).toHaveBeenCalledOnce())
    expect(router.state.location.pathname).toBe("/auth/callback")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(auth.signIn).not.toHaveBeenCalled()
  })

  it("explains a failed callback and offers to try again", async () => {
    stubApi({})
    const auth = fakeAuth(null)
    auth.completeSignIn.mockRejectedValue(new Error("No matching state"))

    renderApp(auth, "/auth/callback?code=c&state=bad")

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "No matching state"
    )
    await userEvent.click(screen.getByRole("button", { name: "Try again" }))
    expect(auth.signIn).toHaveBeenCalledWith("/")
  })
})
