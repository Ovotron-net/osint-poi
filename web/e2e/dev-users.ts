import { createHmac } from "node:crypto"
import { fileURLToPath } from "node:url"
import { expect, type Page } from "@playwright/test"

/** The dev realm's users (keycloak/osint-poi-realm.json). Dev only. */
export type DevUser = "analyst" | "reviewer" | "auditor" | "admin"

const PASSWORD = "osint-dev"
const STEP_SECONDS = 30

/** Where the sign-in project keeps a user's Keycloak session cookies. */
export function sessionFile(user: DevUser): string {
  return fileURLToPath(new URL(`./.auth/${user}.json`, import.meta.url))
}

/** RFC 6238 TOTP (HMAC-SHA1, 6 digits, 30 s), as the dev realm sets it up. */
function totp(user: DevUser): string {
  const counter = Buffer.alloc(8)
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 1000 / STEP_SECONDS)))
  const digest = createHmac("sha1", `osint-dev-totp-${user}`)
    .update(counter)
    .digest()
  const offset = digest[digest.length - 1]! & 0x0f
  const code = (digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000
  return String(code).padStart(6, "0")
}

/** Keycloak's username and password form. */
export async function submitPassword(page: Page, user: DevUser) {
  await page.locator("#username").fill(user)
  await page.locator("#password").fill(PASSWORD)
  await page.locator("#kc-login").click()
}

export async function submitCode(page: Page, code: string) {
  await page.locator("#otp").fill(code)
  await page.locator("#kc-login").click()
}

/**
 * Sign in on Keycloak's pages with password and one-time code, ending back in
 * the app. Keycloak accepts each code once, so a code already spent (by an
 * earlier run, say) is retried with the next one.
 */
export async function signIn(page: Page, user: DevUser) {
  await submitPassword(page, user)
  await submitCode(page, totp(user))
  const signedIn = page.getByRole("button", { name: "Sign out" })
  const refused = page.getByText("Invalid authenticator code.")
  await expect(signedIn.or(refused)).toBeVisible()
  if (await refused.isVisible()) {
    const intoStep = Date.now() % (STEP_SECONDS * 1000)
    await page.waitForTimeout(STEP_SECONDS * 1000 - intoStep + 1000)
    await submitCode(page, totp(user))
  }
  await expect(signedIn).toBeVisible()
}

/** The bearer token the page sends the API; it is never in web storage. */
export async function bearerToken(page: Page): Promise<string> {
  const me = page.waitForRequest((request) => request.url().endsWith("/me"))
  await page.goto("/")
  const header = await (await me).headerValue("authorization")
  expect(header).toMatch(/^Bearer /)
  return header!
}
