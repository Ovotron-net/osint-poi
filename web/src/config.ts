/**
 * Runtime configuration (ADR-0005).
 *
 * One build artifact serves every environment: settings are read at startup
 * from /config.json, which each deployment replaces. Nothing here is baked in
 * at build time. OIDC settings join this file with the identity epic.
 */

export type RuntimeConfig = {
  /** Origin of the FastAPI backend, without a trailing slash. */
  apiBaseUrl: string
}

export class RuntimeConfigError extends Error {
  override name = "RuntimeConfigError"
}

export function parseRuntimeConfig(raw: unknown): RuntimeConfig {
  if (typeof raw !== "object" || raw === null) {
    throw new RuntimeConfigError("config.json must contain a JSON object")
  }
  const { apiBaseUrl } = raw as Record<string, unknown>
  if (typeof apiBaseUrl !== "string") {
    throw new RuntimeConfigError("config.json: apiBaseUrl must be a string")
  }
  let url: URL
  try {
    url = new URL(apiBaseUrl)
  } catch {
    throw new RuntimeConfigError(
      `config.json: apiBaseUrl is not a URL: ${apiBaseUrl}`
    )
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new RuntimeConfigError(
      "config.json: apiBaseUrl must use http or https"
    )
  }
  return { apiBaseUrl: apiBaseUrl.replace(/\/+$/, "") }
}

export async function loadRuntimeConfig(
  fetchFn: typeof fetch = fetch,
  path = "/config.json"
): Promise<RuntimeConfig> {
  // no-store: a redeployed config.json must take effect without a rebuild.
  const response = await fetchFn(path, { cache: "no-store" })
  if (!response.ok) {
    throw new RuntimeConfigError(
      `Could not load ${path}: HTTP ${response.status}`
    )
  }
  return parseRuntimeConfig(await response.json())
}
