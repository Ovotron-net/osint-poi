import { fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ThemeProvider } from "@/components/theme-provider"

const root = document.documentElement

function renderApp() {
  render(
    <ThemeProvider defaultTheme="light">
      <p>workspace</p>
    </ThemeProvider>
  )
}

describe("ThemeProvider", () => {
  beforeEach(() => {
    // jsdom has no matchMedia.
    vi.stubGlobal("matchMedia", () => ({
      matches: false,
      addEventListener: () => {},
      removeEventListener: () => {},
    }))
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    localStorage.clear()
    root.className = ""
  })

  it("renders with the default theme when storage is denied", () => {
    vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
      throw new DOMException("denied", "SecurityError")
    })

    renderApp()

    expect(screen.getByText("workspace")).toBeInTheDocument()
    expect(root).toHaveClass("light")
    fireEvent.keyDown(document.body, {
      code: "KeyD",
      altKey: true,
      shiftKey: true,
    })
    expect(root).toHaveClass("dark")
  })

  it("toggles and remembers the theme on Alt+Shift+D", () => {
    renderApp()

    // Option+Shift+D on a Mac types this character.
    fireEvent.keyDown(document.body, {
      key: "Î",
      code: "KeyD",
      altKey: true,
      shiftKey: true,
    })

    expect(root).toHaveClass("dark")
    expect(localStorage.getItem("theme")).toBe("dark")
  })

  it("ignores a bare d, which speech input can type by accident", () => {
    renderApp()

    fireEvent.keyDown(document.body, { key: "d", code: "KeyD" })
    expect(root).toHaveClass("light")

    fireEvent.keyDown(document.body, {
      key: "D",
      code: "KeyD",
      shiftKey: true,
    })

    expect(root).toHaveClass("light")
  })
})
