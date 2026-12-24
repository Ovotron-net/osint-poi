import { User } from "oidc-client-ts"
import { afterEach, describe, expect, it, vi } from "vitest"

import {
  CALLBACK_PATH,
  createUserManager,
  ensureSignedIn,
  OidcAuth,
  safeReturnTo,
} from "@/lib/auth"
import { fakeAuth } from "@/test-auth"

const OIDC = { authority: "https://idp.test/realms/r", clientId: "web" }
const ANA = { subject: "sub-1", displayName: "Ana Lyst" }

describe("safeReturnTo", () => {
  it.each([
    ["/cases/1?tab=graph#n2", "/cases/1?tab=graph#n2"],
    ["/", "/"],
    ["https://evil.test/", "/"],
    ["//evil.test/", "/"],
    ["/\\evil.test", "/"],
    ["javascript:alert(1)", "/"],
    [`${CALLBACK_PATH}?code=x`, "/"],
    [undefined, "/"],
    [42, "/"],
  ])("%s -> %s", (input, expected) => {
    expect(safeReturnTo(input)).toBe(expected)
  })
})

describe("ensureSignedIn (route guard)", () => {
  it("lets a signed-in user through without leaving the app", async () => {
    const auth = fakeAuth(ANA)

    const user = await ensureSignedIn(auth, { pathname: "/", href: "/" })

    expect(user).toEqual(ANA)
    expect(auth.signIn).not.toHaveBeenCalled()
  })

  it("sends a signed-out user to sign in, remembering the page asked for", async () => {
    const auth = fakeAuth(null)

    const user = await ensureSignedIn(auth, {
      pathname: "/cases/7",
      href: "/cases/7?tab=graph",
    })

    expect(user).toBeNull()
    expect(auth.signIn).toHaveBeenCalledWith("/cases/7?tab=graph")
  })

  it("never guards the callback page, which is finishing sign-in", async () => {
    const auth = fakeAuth(null)

    await ensureSignedIn(auth, {
      pathname: CALLBACK_PATH,
      href: `${CALLBACK_PATH}?code=c&state=s`,
    })

    expect(auth.currentUser).not.toHaveBeenCalled()
    expect(auth.signIn).not.toHaveBeenCalled()
  })
})

function storedUser(
  overrides: Partial<ConstructorParameters<typeof User>[0]> = {}
) {
  return new User({
    access_token: "access-1",
    id_token: "id-1",
    refresh_token: "refresh-1",
    token_type: "Bearer",
    profile: {
      sub: "sub-1",
      iss: OIDC.authority,
      aud: OIDC.clientId,
      exp: 0,
      iat: 0,
      name: "Ana Lyst",
    },
    expires_at: Math.floor(Date.now() / 1000) + 300,
    ...overrides,
  })
}

describe("OidcAuth", () => {
  afterEach(() => {
    localStorage.clear()
    sessionStorage.clear()
  })

  it("keeps tokens in memory only, never in web storage", async () => {
    const manager = createUserManager(OIDC, "http://app.test")
    await manager.storeUser(storedUser())
    const auth = new OidcAuth(manager)

    expect(await auth.accessToken()).toBe("access-1")
    expect(await auth.currentUser()).toEqual(ANA)
    const persisted = JSON.stringify({ ...localStorage, ...sessionStorage })
    expect(persisted).not.toContain("access-1")
    expect(persisted).not.toContain("refresh-1")
    expect(localStorage.length + sessionStorage.length).toBe(0)
  })

  it("treats an expired token as signed out", async () => {
    const manager = createUserManager(OIDC, "http://app.test")
    await manager.storeUser(
      storedUser({ expires_at: Math.floor(Date.now() / 1000) - 10 })
    )
    const auth = new OidcAuth(manager)

    expect(await auth.currentUser()).toBeNull()
    expect(await auth.accessToken()).toBeNull()
  })

  it("uses PKCE with the callback route as redirect URI", () => {
    const manager = createUserManager(OIDC, "http://app.test")

    expect(manager.settings.response_type).toBe("code")
    expect(manager.settings.redirect_uri).toBe(
      `http://app.test${CALLBACK_PATH}`
    )
    expect(manager.settings.post_logout_redirect_uri).toBe("http://app.test/")
    expect(manager.settings.automaticSilentRenew).toBe(true)
  })

  it("asks for sign-in with a sanitised return path", async () => {
    const manager = createUserManager(OIDC, "http://app.test")
    const redirect = vi
      .spyOn(manager, "signinRedirect")
      .mockResolvedValue(undefined)

    await new OidcAuth(manager).signIn("//evil.test/")

    expect(redirect).toHaveBeenCalledWith({ state: { returnTo: "/" } })
  })

  it("finishes sign-in once, even if asked twice, and returns the saved path", async () => {
    const manager = createUserManager(OIDC, "http://app.test")
    const callback = vi
      .spyOn(manager, "signinRedirectCallback")
      .mockResolvedValue(storedUser({ userState: { returnTo: "/cases/7" } }))
    const auth = new OidcAuth(manager)

    const [first, second] = await Promise.all([
      auth.completeSignIn(),
      auth.completeSignIn(),
    ])

    expect(first).toBe("/cases/7")
    expect(second).toBe("/cases/7")
    expect(callback).toHaveBeenCalledTimes(1)
  })

  it("signs out at the identity provider with the ID token as hint", async () => {
    const manager = createUserManager(OIDC, "http://app.test")
    await manager.storeUser(storedUser())
    const signout = vi
      .spyOn(manager, "signoutRedirect")
      .mockResolvedValue(undefined)
    const auth = new OidcAuth(manager)

    await auth.signOut()

    expect(signout).toHaveBeenCalledWith({ id_token_hint: "id-1" })
    expect(await auth.accessToken()).toBeNull()
  })
})
