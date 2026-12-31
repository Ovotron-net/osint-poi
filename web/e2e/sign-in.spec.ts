import { expect, test } from "@playwright/test"

import { signIn, submitCode, submitPassword } from "./dev-users.ts"

// SEC-01. These tests start signed out; `reviewer` is theirs alone, because
// signing out ends that user's session everywhere.
test("signs in with a second factor, returns to the page asked for, and signs out", async ({
  page,
}) => {
  await page.goto("/audit?action=system.ping")
  await expect(page).toHaveURL(/\/realms\/osint-poi\//)

  await signIn(page, "reviewer")

  await expect(page).toHaveURL("/audit?action=system.ping")
  await expect(page.getByText("Reviewer/Lead")).toBeVisible()

  await page.getByRole("button", { name: "Sign out" }).click()
  // Keycloak ends its session too, so the app asks for the password again.
  await expect(page.locator("#username")).toBeVisible()
  await page.goto("/")
  await expect(page.locator("#username")).toBeVisible()
})

test("a password without a valid one-time code does not sign in", async ({
  page,
}) => {
  await page.goto("/")
  await submitPassword(page, "reviewer")
  await submitCode(page, "not-a-code")

  await expect(page.getByText("Invalid authenticator code.")).toBeVisible()
  await page.goto("/")
  await expect(page.getByRole("button", { name: "Sign out" })).toBeHidden()
  await expect(page).toHaveURL(/\/realms\/osint-poi\//)
})
