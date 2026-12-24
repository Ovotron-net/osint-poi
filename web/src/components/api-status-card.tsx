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

export function ApiStatusCard({ apiBaseUrl }: { apiBaseUrl: string }) {
  const health = useQuery({
    queryKey: ["health", apiBaseUrl],
    queryFn: ({ signal }) => fetchHealth(apiBaseUrl, signal),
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
      <CardContent>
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
