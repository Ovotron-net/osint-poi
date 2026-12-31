import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { ApiStatusCard } from "@/components/api-status-card"
import { fakeAuth } from "@/test-auth"

function renderCard() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <ApiStatusCard
        apiBaseUrl="http://api.test"
        auth={fakeAuth({ subject: "s", displayName: "S" })}
      />
    </QueryClientProvider>
  )
}

describe("ApiStatusCard", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("shows Healthy when GET /health answers ok", async () => {
    const fetchMock = vi.fn(async () => Response.json({ status: "ok" }))
    vi.stubGlobal("fetch", fetchMock)

    renderCard()

    expect(await screen.findByText("Healthy")).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith(
      "http://api.test/health",
      expect.anything()
    )
    expect(screen.getByText("http://api.test")).toBeInTheDocument()
  })

  it("shows Unreachable when the API cannot be reached", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("Failed to fetch")
      })
    )

    renderCard()

    expect(await screen.findByText("Unreachable")).toBeInTheDocument()
  })

  it("announces status changes from one stable live region", async () => {
    let answer!: (response: Response) => void
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>((resolve) => (answer = resolve)))
    )

    renderCard()

    const region = screen.getByRole("status")
    expect(region).toHaveTextContent("Checking…")
    await vi.waitFor(() => expect(answer).toBeDefined())
    answer(Response.json({ status: "ok" }))
    await vi.waitFor(() => expect(region).toHaveTextContent("Healthy"))
  })
})
