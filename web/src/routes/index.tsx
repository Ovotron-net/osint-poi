import { createFileRoute } from "@tanstack/react-router"

import { ApiStatusCard } from "@/components/api-status-card"

export const Route = createFileRoute("/")({
  component: Home,
})

function Home() {
  const { config, auth } = Route.useRouteContext()
  return <ApiStatusCard apiBaseUrl={config.apiBaseUrl} auth={auth} />
}
