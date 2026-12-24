/**
 * Sign-in for the SPA (SEC-01, ADR-0005, ADR-0007).
 *
 * Authorization Code with PKCE as a public client. Tokens live in memory only:
 * a reload signs in again, which the identity provider's own session cookie
 * makes a quick round trip. Only the short-lived PKCE verifier and return path
 * sit in sessionStorage, and only while the browser is away at the provider.
 * Access tokens are renewed in the background with the refresh token; when the
 * provider issues none, oidc-client-ts renews through a hidden iframe that
 * loads the callback route, which then only hands the response back.
 */
import {
  InMemoryWebStorage,
  UserManager,
  WebStorageStateStore,
  type User,
} from "oidc-client-ts"

import type { OidcConfig } from "@/config"

export const CALLBACK_PATH = "/auth/callback"

export type SignedInUser = {
  subject: string
  displayName: string
}

/** What the rest of the app needs from sign-in; tests pass a fake. */
export type Auth = {
  /** The signed-in user, or null when signed out or the session has expired. */
  currentUser(): Promise<SignedInUser | null>
  /** A valid access token, or null. */
  accessToken(): Promise<string | null>
  /** Leave for the identity provider, coming back to `returnTo` afterwards. */
  signIn(returnTo: string): Promise<void>
  /**
   * Finish the flow on the callback page; returns where to go next, or null
   * when this page is the hidden frame of a silent renewal, which has passed
   * the response to the window that asked for it and should show nothing.
   */
  completeSignIn(): Promise<string | null>
  /** End the session at the identity provider too. */
  signOut(): Promise<void>
}

/**
 * Only same-origin paths are followed after sign-in, so a crafted link
 * cannot bounce the user to another site.
 */
export function safeReturnTo(value: unknown): string {
  if (
    typeof value !== "string" ||
    /[\t\r\n]/.test(value) ||
    !value.startsWith("/") ||
    value.startsWith("//") ||
    value.startsWith("/\\") ||
    value.startsWith(CALLBACK_PATH)
  ) {
    return "/"
  }
  return value
}

export function createUserManager(
  config: OidcConfig,
  origin: string = window.location.origin
): UserManager {
  return new UserManager({
    authority: config.authority,
    client_id: config.clientId,
    redirect_uri: `${origin}${CALLBACK_PATH}`,
    post_logout_redirect_uri: `${origin}/`,
    response_type: "code",
    scope: "openid profile email",
    userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
    stateStore: new WebStorageStateStore({ store: window.sessionStorage }),
    automaticSilentRenew: true,
  })
}

function toSignedInUser(user: User): SignedInUser {
  const { profile } = user
  return {
    subject: profile.sub,
    displayName: profile.name ?? profile.preferred_username ?? profile.sub,
  }
}

export class OidcAuth implements Auth {
  private readonly manager: UserManager
  private completing: Promise<string | null> | null = null

  constructor(manager: UserManager) {
    this.manager = manager
    // Renewal failed and the token ran out: forget it, so the next navigation
    // goes back through sign-in instead of sending a dead token.
    manager.events.addAccessTokenExpired(() => {
      void manager.removeUser()
    })
  }

  private async liveUser(): Promise<User | null> {
    const user = await this.manager.getUser()
    return user && !user.expired ? user : null
  }

  async currentUser(): Promise<SignedInUser | null> {
    const user = await this.liveUser()
    return user ? toSignedInUser(user) : null
  }

  async accessToken(): Promise<string | null> {
    return (await this.liveUser())?.access_token ?? null
  }

  signIn(returnTo: string): Promise<void> {
    return this.manager.signinRedirect({
      state: { returnTo: safeReturnTo(returnTo) },
    })
  }

  completeSignIn(): Promise<string | null> {
    // The authorization code is single-use: a second call would fail.
    // signinCallback dispatches on the request that started the flow: a
    // redirect sign-in is redeemed here, a silent renewal is handed back.
    this.completing ??= this.manager
      .signinCallback()
      .then((user) =>
        user
          ? safeReturnTo(
              (user.state as { returnTo?: unknown } | undefined)?.returnTo
            )
          : null
      )
    return this.completing
  }

  async signOut(): Promise<void> {
    const user = await this.manager.getUser()
    await this.manager.removeUser()
    await this.manager.signoutRedirect({ id_token_hint: user?.id_token })
  }
}

/**
 * The route guard: the signed-in user, or null after starting the redirect
 * to the identity provider. The callback page itself is never guarded.
 */
export async function ensureSignedIn(
  auth: Auth,
  location: { pathname: string; href: string }
): Promise<SignedInUser | null> {
  if (location.pathname === CALLBACK_PATH) {
    return null
  }
  const user = await auth.currentUser()
  if (user === null) {
    await auth.signIn(location.href)
  }
  return user
}
