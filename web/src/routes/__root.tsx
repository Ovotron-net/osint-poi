import type { QueryClient } from "@tanstack/react-query"
import { createRootRouteWithContext, Outlet } from "@tanstack/react-router"

import type { RuntimeConfig } from "@/config"

export type RouterContext = {
  queryClient: QueryClient
  config: RuntimeConfig
}

export const Route = createRootRouteWithContext<RouterContext>()({
  component: RootLayout,
})

function RootLayout() {
  return (
    <div className="flex min-h-svh flex-col">
      <header className="border-b px-6 py-3">
        <span className="font-medium">osint-poi</span>
        <span className="text-muted-foreground"> · Analyst workspace</span>
      </header>
      <main className="flex flex-1 flex-col items-center gap-6 p-6">
        <Outlet />
      </main>
    </div>
  )
}
