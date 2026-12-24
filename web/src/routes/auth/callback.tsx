import {
  createFileRoute,
  redirect,
  type ErrorComponentProps,
} from "@tanstack/react-router"

import { Button } from "@/components/ui/button"

/** Where the identity provider sends the browser back with the code (PKCE). */
export const Route = createFileRoute("/auth/callback")({
  beforeLoad: async ({ context }) => {
    const returnTo = await context.auth.completeSignIn()
    // null: a silent renewal's hidden frame, already answered; show nothing.
    if (returnTo !== null) {
      throw redirect({ href: returnTo, replace: true })
    }
  },
  component: () => null,
  errorComponent: SignInFailed,
})

function SignInFailed({ error }: ErrorComponentProps) {
  const { auth } = Route.useRouteContext()
  return (
    <div role="alert" className="flex flex-col items-center gap-3">
      <p>
        Sign-in did not complete:{" "}
        {error instanceof Error ? error.message : String(error)}
      </p>
      <Button onClick={() => void auth.signIn("/")}>Try again</Button>
    </div>
  )
}
