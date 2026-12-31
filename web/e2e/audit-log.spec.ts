import { expect, test, type Browser } from "@playwright/test"

import { bearerToken, sessionFile } from "./dev-users.ts"

test.use({ storageState: sessionFile("auditor") })

/** Run a ping as admin: API, Temporal and worker, audited on the way (SEC-05). */
async function pingAsAdmin(browser: Browser, message: string): Promise<string> {
  const context = await browser.newContext({
    storageState: sessionFile("admin"),
  })
  try {
    const authorization = await bearerToken(await context.newPage())
    const response = await context.request.post(
      "http://127.0.0.1:8000/orchestration/ping",
      { headers: { authorization }, data: { message } }
    )
    expect(response.status(), await response.text()).toBe(200)
    const body = (await response.json()) as {
      workflow_id: string
      result: string
    }
    expect(body.result).toBe(`pong: ${message}`)
    return body.workflow_id
  } finally {
    await context.close()
  }
}

test("an admin's ping shows up for the auditor, who can narrow the log to it", async ({
  page,
  browser,
}) => {
  const workflowId = await pingAsAdmin(browser, "e2e")

  await page.goto("/")
  await page.getByRole("link", { name: "Audit log" }).click()
  await expect(page.getByRole("heading", { name: "Audit log" })).toBeVisible()
  await page.getByLabel("Action").selectOption("system.ping")
  await page.getByRole("button", { name: "Apply" }).click()

  await expect(page).toHaveURL(/\/audit\?action=system\.ping$/)
  const row = page.getByRole("row").filter({ hasText: workflowId })
  await expect(row).toContainText("system.ping")
  await expect(row).toContainText("127.0.0.1")
  await expect(
    page.getByRole("cell", { name: "audit.read", exact: true })
  ).toHaveCount(0)

  // The actor in the row is a filter, and the filter is in the URL.
  await row.getByTitle("Show only these events").click()
  await expect(page).toHaveURL(/actor_id=/)
  await expect(row).toBeVisible()
})

test("reading the log is itself logged", async ({ page }) => {
  // An actor only this test asks for, so other reads can't be mistaken for it.
  const actor = `e2e-${crypto.randomUUID()}`
  const read = page.waitForResponse(
    (response) =>
      response.url().includes(`/audit/events?actor_id=${actor}`) &&
      response.request().method() === "GET"
  )
  await page.goto(`/audit?actor_id=${actor}`)
  expect((await read).status()).toBe(200)

  await page.goto("/audit?action=audit.read")
  const row = page.getByRole("row").filter({ hasText: actor })
  await expect(row).toContainText("audit.read")
})

test("explains filters the API refuses", async ({ page }) => {
  await page.goto("/audit?case_id=not-a-uuid")

  await expect(page.getByRole("alert")).toContainText(
    "The API rejected these filters"
  )
})
