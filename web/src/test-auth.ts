import { vi } from "vitest"

import type { Auth, SignedInUser } from "@/lib/auth"

/** An in-memory Auth for tests: signed in as `user`, or signed out when null. */
export function fakeAuth(user: SignedInUser | null, token = "test-token") {
  return {
    currentUser: vi.fn(async () => user),
    accessToken: vi.fn(async () => (user ? token : null)),
    signIn: vi.fn(async (_returnTo: string) => {}),
    completeSignIn: vi.fn(async (): Promise<string | null> => "/"),
    signOut: vi.fn(async () => {}),
  } satisfies Auth
}
