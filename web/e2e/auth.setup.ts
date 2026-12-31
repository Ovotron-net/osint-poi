import { test } from "@playwright/test"

import { sessionFile, signIn, type DevUser } from "./dev-users.ts"

// One real sign-in per user and run. The app keeps tokens in memory only, so
// what is saved is Keycloak's session cookie: each test then signs in again
// through it without a prompt, as a page reload does.
const users: DevUser[] = ["analyst", "auditor", "admin"]

for (const user of users) {
  test(`sign in as ${user}`, async ({ page }) => {
    await page.goto("/")
    await signIn(page, user)
    await page.context().storageState({ path: sessionFile(user) })
  })
}
