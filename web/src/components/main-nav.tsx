import { useQuery } from "@tanstack/react-query"
import { Link, useRouteContext } from "@tanstack/react-router"

import { hasPermission, meQuery, Permission } from "@/lib/api"
import type { SignedInUser } from "@/lib/auth"

/** Links to the pages the user's permissions open, as the API reports them. */
export function MainNav({ user }: { user: SignedInUser }) {
  const { auth, config } = useRouteContext({ from: "__root__" })
  const me = useQuery(meQuery(config.apiBaseUrl, auth, user.subject))

  return (
    <nav className="flex items-center gap-4 text-sm">
      {hasPermission(me.data, Permission.AUDIT_READ) && (
        <Link
          to="/audit"
          className="text-muted-foreground hover:text-foreground"
          activeProps={{ className: "text-foreground font-medium" }}
        >
          Audit log
        </Link>
      )}
    </nav>
  )
}
