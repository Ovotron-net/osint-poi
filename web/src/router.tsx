import type { QueryClient } from "@tanstack/react-query"
import { createRouter } from "@tanstack/react-router"

import type { RuntimeConfig } from "@/config"
import { routeTree } from "@/routeTree.gen"

export function createAppRouter(
  config: RuntimeConfig,
  queryClient: QueryClient
) {
  return createRouter({ routeTree, context: { config, queryClient } })
}

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createAppRouter>
  }
}
