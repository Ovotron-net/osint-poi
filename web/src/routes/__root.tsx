import type { QueryClient } from "@tanstack/react-query"
import {
  createRootRouteWithContext,
  Link,
  Outlet,
  useLocation,
} from "@tanstack/react-router"

import { MainNav } from "@/components/main-nav"
import { UserMenu } from "@/components/user-menu"
import type { RuntimeConfig } from "@/config"
import { CALLBACK_PATH, ensureSignedIn, type Auth } from "@/lib/auth"

export type RouterContext = {
  queryClient: QueryClient
  config: RuntimeConfig
  auth: Auth
}

export const Route = createRootRouteWithContext<RouterContext>()({
  // SEC-01: every page needs a signed-in user, except the sign-in callback.
  beforeLoad: async ({ context, location }) => ({
    user: await ensureSignedIn(context.auth, location),
  }),
  component: RootLayout,
})

function RootLayout() {
  const { user } = Route.useRouteContext()
  const { pathname } = useLocation()
  return (
    <div className="flex min-h-svh flex-col">
      <header className="flex items-center gap-4 border-b px-6 py-3">
        <div className="flex flex-1 items-center gap-6">
          <Link to="/" className="font-medium">
            osint-poi
            <span className="font-normal text-muted-foreground">
              {" "}
              · Analyst workspace
            </span>
          </Link>
          {user && <MainNav user={user} />}
        </div>
        {user && <UserMenu user={user} />}
      </header>
      <main className="flex flex-1 flex-col items-center gap-6 p-6">
        {user || pathname === CALLBACK_PATH ? (
          <Outlet />
        ) : (
          // The guard has sent the browser to the identity provider: render
          // no page, so nothing calls the API without a token meanwhile.
          <p className="text-muted-foreground">Signing in…</p>
        )}
      </main>
    </div>
  )
}
