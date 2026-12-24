import type { QueryClient } from "@tanstack/react-query"
import { createRouter, type RouterHistory } from "@tanstack/react-router"

import type { RuntimeConfig } from "@/config"
import type { Auth } from "@/lib/auth"
import { routeTree } from "@/routeTree.gen"

export function createAppRouter(
  config: RuntimeConfig,
  queryClient: QueryClient,
  auth: Auth,
  history?: RouterHistory
) {
  return createRouter({
    routeTree,
    context: { config, queryClient, auth },
    history,
  })
}

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createAppRouter>
  }
}
