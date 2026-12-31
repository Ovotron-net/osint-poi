/**
 * Runtime configuration (ADR-0005).
 *
 * One build artifact serves every environment: settings are read at startup
 * from /config.json, which each deployment replaces. Nothing here is baked in
 * at build time.
 */

export type OidcConfig = {
  /** Issuer URL of the identity provider (ADR-0007), without a trailing slash. */
  authority: string
  /** The SPA's public client ID at the identity provider. */
  clientId: string
}

export type RuntimeConfig = {
  /** Origin of the FastAPI backend, without a trailing slash. */
  apiBaseUrl: string
  oidc: OidcConfig
}

export class RuntimeConfigError extends Error {
  override name = "RuntimeConfigError"
}

function httpUrl(value: unknown, field: string): string {
  if (typeof value !== "string") {
    throw new RuntimeConfigError(`config.json: ${field} must be a string`)
  }
  let url: URL
  try {
    url = new URL(value)
  } catch {
    // The value is not echoed: it may hold credentials.
    throw new RuntimeConfigError(`config.json: ${field} is not a URL`)
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new RuntimeConfigError(`config.json: ${field} must use http or https`)
  }
  return value.replace(/\/+$/, "")
}

/** An http(s) origin: paths are appended to it, so it may hold nothing else. */
function httpOrigin(value: unknown, field: string): string {
  const url = new URL(httpUrl(value, field))
  if (
    url.username !== "" ||
    url.password !== "" ||
    url.pathname !== "/" ||
    url.search !== "" ||
    url.hash !== ""
  ) {
    // The value is not echoed: it may hold credentials.
    throw new RuntimeConfigError(
      `config.json: ${field} must be an origin such as https://api.example.com, without credentials, path, query or fragment`
    )
  }
  return url.origin
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

export function parseRuntimeConfig(raw: unknown): RuntimeConfig {
  if (!isObject(raw)) {
    throw new RuntimeConfigError("config.json must contain a JSON object")
  }
  const apiBaseUrl = httpOrigin(raw.apiBaseUrl, "apiBaseUrl")
  if (!isObject(raw.oidc)) {
    throw new RuntimeConfigError("config.json: oidc must be an object")
  }
  const authority = httpUrl(raw.oidc.authority, "oidc.authority")
  const { clientId } = raw.oidc
  if (typeof clientId !== "string" || clientId.trim() === "") {
    throw new RuntimeConfigError(
      "config.json: oidc.clientId must be a non-empty string"
    )
  }
  return { apiBaseUrl, oidc: { authority, clientId } }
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
