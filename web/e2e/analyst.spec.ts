import { expect, test } from "@playwright/test"

import { bearerToken, sessionFile } from "./dev-users.ts"

test.use({ storageState: sessionFile("analyst") })

test("sees a healthy API and their role", async ({ page }) => {
  await page.goto("/")

  await expect(page.getByText("API status")).toBeVisible()
  await expect(page.getByText("Healthy")).toBeVisible()
  await expect(page.getByText("Ana Lyst")).toBeVisible()
  await expect(page.getByText("Analyst", { exact: true })).toBeVisible()
})

test("a reload signs in again without a prompt and stores no token", async ({
  page,
}) => {
  const token = (await bearerToken(page)).replace("Bearer ", "")
  await expect(page.getByText("Ana Lyst")).toBeVisible()

  const stored = await page.evaluate(() =>
    JSON.stringify([{ ...localStorage }, { ...sessionStorage }])
  )
  expect(stored).not.toContain(token)
  expect(stored).not.toContain("refresh_token")

  await page.reload()
  await expect(page.getByText("Ana Lyst")).toBeVisible()
})

test("cannot read the audit log or run diagnostics, in the page or the API", async ({
  page,
  request,
}) => {
  const authorization = await bearerToken(page)
  await expect(page.getByText("Analyst", { exact: true })).toBeVisible()
  await expect(page.getByRole("link", { name: "Audit log" })).toBeHidden()

  await page.goto("/audit")
  await expect(
    page.getByText("The audit log is for the Auditor/DPO role.")
  ).toBeVisible()

  // The server decides, whatever the page shows (SEC-01).
  const api = "http://127.0.0.1:8000"
  const headers = { authorization }
  const events = await request.get(`${api}/audit/events`, { headers })
  expect(events.status()).toBe(403)
  const ping = await request.post(`${api}/orchestration/ping`, {
    headers,
    data: { message: "no" },
  })
  expect(ping.status()).toBe(403)
  expect((await request.get(`${api}/audit/events`)).status()).toBe(401)
})
