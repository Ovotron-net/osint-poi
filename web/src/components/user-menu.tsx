import { useQuery } from "@tanstack/react-query"
import { useRouteContext } from "@tanstack/react-router"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { fetchMe } from "@/lib/api"
import type { SignedInUser } from "@/lib/auth"
import { roleLabel } from "@/lib/roles"

/** The signed-in user, their roles as the API sees them, and sign-out. */
export function UserMenu({ user }: { user: SignedInUser }) {
  const { auth, config } = useRouteContext({ from: "__root__" })
  // Roles come from the API, which maps the token's groups (ADR-0007), so the
  // page shows exactly what the server will enforce.
  // `auth` is one long-lived object for the whole app; it only supplies the
  // token, so it does not belong in the cache key.
  // eslint-disable-next-line @tanstack/query/exhaustive-deps
  const me = useQuery({
    queryKey: ["me", config.apiBaseUrl, user.subject],
    queryFn: ({ signal }) => fetchMe(config.apiBaseUrl, auth, signal),
  })

  return (
    <div className="flex items-center gap-3 text-sm">
      <span>{me.data?.name ?? user.displayName}</span>
      {me.isError ? (
        <Badge variant="destructive">User details unavailable</Badge>
      ) : me.data === undefined ? null : me.data.roles.length === 0 ? (
        <Badge variant="outline">No role</Badge>
      ) : (
        me.data.roles.map((role) => (
          <Badge key={role} variant="secondary">
            {roleLabel(role)}
          </Badge>
        ))
      )}
      <Button variant="outline" size="sm" onClick={() => void auth.signOut()}>
        Sign out
      </Button>
    </div>
  )
}
