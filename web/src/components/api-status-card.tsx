import { useQuery } from "@tanstack/react-query"

import { Badge } from "@/components/ui/badge"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { fetchHealth } from "@/lib/api"
import type { Auth } from "@/lib/auth"

export function ApiStatusCard({
  apiBaseUrl,
  auth,
}: {
  apiBaseUrl: string
  auth: Pick<Auth, "accessToken">
}) {
  // `auth` only supplies a token; see UserMenu.
  // eslint-disable-next-line @tanstack/query/exhaustive-deps
  const health = useQuery({
    queryKey: ["health", apiBaseUrl],
    queryFn: ({ signal }) => fetchHealth(apiBaseUrl, auth, signal),
    refetchInterval: 10_000,
  })

  return (
    <Card className="w-full max-w-md">
      <CardHeader>
        <CardTitle>API status</CardTitle>
        <CardDescription className="font-mono text-xs">
          {apiBaseUrl}
        </CardDescription>
      </CardHeader>
      {/* A live region, so screen readers hear the status change. */}
      <CardContent role="status">
        {health.isPending ? (
          <Badge variant="secondary">Checking…</Badge>
        ) : health.isError ? (
          <Badge variant="destructive">Unreachable</Badge>
        ) : (
          <Badge>Healthy</Badge>
        )}
      </CardContent>
    </Card>
  )
}
