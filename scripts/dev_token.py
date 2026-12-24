"""Print an access token for a dev realm user, for curl against the local API.

Uses the dev realm's DEV ONLY password-grant client and computes the user's
TOTP code from the known dev secret (keycloak/osint-poi-realm.json). Local use
only. Usage: `just token analyst` (or reviewer, auditor, admin).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

KEYCLOAK_ENDPOINT = "http://127.0.0.1:8180/realms/osint-poi/protocol/openid-connect/token"
USERS = ("analyst", "reviewer", "auditor", "admin")


def totp(secret: str) -> str:
    counter = struct.pack(">Q", int(time.time()) // 30)
    digest = hmac.new(secret.encode(), counter, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{code % 1_000_000:06d}"


def main() -> int:
    username = sys.argv[1] if len(sys.argv) > 1 else "analyst"
    if username not in USERS:
        sys.exit(f"dev_token: unknown dev user {username!r}; pick one of {', '.join(USERS)}")
    form = {
        "grant_type": "password",
        "client_id": "osint-poi-dev-cli",
        "username": username,
        "password": "osint-dev",
        "totp": totp(f"osint-dev-totp-{username}"),
    }
    request = urllib.request.Request(KEYCLOAK_ENDPOINT, data=urllib.parse.urlencode(form).encode())
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - fixed local URL
            print(json.load(response)["access_token"])
    except urllib.error.HTTPError as exc:
        # Keycloak refuses a TOTP code that was already used; codes change every 30 s.
        sys.exit(f"dev_token: Keycloak refused the sign-in ({exc.code}); wait 30 s and retry")
    except OSError as exc:
        sys.exit(
            f"dev_token: cannot reach Keycloak at {KEYCLOAK_ENDPOINT} ({exc}); run `just deps`"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
