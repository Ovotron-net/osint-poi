export type Health = { status: "ok" }

export async function fetchHealth(
  apiBaseUrl: string,
  signal?: AbortSignal
): Promise<Health> {
  const response = await fetch(`${apiBaseUrl}/health`, { signal })
  if (!response.ok) {
    throw new Error(`GET /health failed: HTTP ${response.status}`)
  }
  return (await response.json()) as Health
}
