import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { RouterProvider } from "@tanstack/react-router"

import "./index.css"
import { ThemeProvider } from "@/components/theme-provider"
import { loadRuntimeConfig } from "@/config"
import { createUserManager, OidcAuth } from "@/lib/auth"
import { createAppRouter } from "@/router"

const root = createRoot(document.getElementById("root")!)

async function bootstrap() {
  const config = await loadRuntimeConfig()
  const queryClient = new QueryClient()
  const auth = new OidcAuth(createUserManager(config.oidc))
  const router = createAppRouter(config, queryClient, auth)

  root.render(
    <StrictMode>
      <ThemeProvider>
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </ThemeProvider>
    </StrictMode>
  )
}

bootstrap().catch((error: unknown) => {
  root.render(
    <p role="alert" style={{ padding: 24, fontFamily: "monospace" }}>
      Failed to start: {error instanceof Error ? error.message : String(error)}
    </p>
  )
})
