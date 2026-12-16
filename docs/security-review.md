# Authentication security review

Scope: user registration, login, bearer JWT, refresh cookies, rotation, logout,
administrator credentials and database transactions. Static source review, updated to reflect current controls;
run the full integration suite for each proposed change before merge.
This is not a penetration test or a production security certification.

## Implemented controls

- Password hashing uses pwdlib/Argon2. User response schemas omit hashes.
- Access JWTs use HS256, required claims, token type and a configurable expiry (15 minutes by default).
  User IDs are constrained to PostgreSQL integer range before lookup.
- Refresh tokens use 32 random bytes; only SHA-256 hashes are persisted.
- Rotation and revocation lock the presented token with SELECT FOR UPDATE.
  The locking query refreshes ORM state even if the row was loaded previously.
  Transaction commit precedes a successful token response.
- Refresh cookies are host-only, HttpOnly, Secure by default, SameSite=Lax
  and scoped to /auth. Token responses and logout use Cache-Control: no-store.
- Login, refresh and logout require a custom CSRF header. Keep the frontend
  same-origin, or configure CORS for explicitly trusted origins only.
- Logout revokes the presented refresh token and expires its cookie.
- Registration, login and refresh have separate per-client-IP atomic Redis fixed-window
  counters (defaults: 5, 5 and 30 requests per 60 seconds). Excess requests receive HTTP 429
  with Retry-After; Redis failures or missing client addresses deny the operation with HTTP 503.
  The limits run before password or token work; blocked refreshes do not rotate tokens.
  Logout remains available independently of these quotas. Integration tests use a dedicated Redis database.
- Required database and authentication settings are validated centrally; secrets
  use SecretStr and validation errors hide input. The two authentication secrets must differ and each must contain at least
  32 UTF-8 bytes after trimming. Generate them independently because length alone cannot guarantee entropy.
- Validation errors omit raw input and exception context; malformed login
  usernames are rejected before a database lookup. Administrator key
  comparison uses bytes to avoid a non-ASCII comparison exception.

## Remaining risks and deployment requirements

| Priority | Finding | Required follow-up |
| --- | --- | --- |
| High | Registration, login and refresh limits are IP-based only | Add complementary gateway controls for distributed abuse; configure reverse proxy trust so clients cannot spoof IPs and clients are not all grouped under one proxy address. Shared NATs share quotas. |
| High | Rotation has no token-family tracking or absolute session expiry | Add session/family identifiers, bounded session lifetime and a deliberate reuse policy before relying on long-lived sessions in production. |
| High | Logout racing a successful refresh can leave the successor active | Coordinate refresh/logout across tabs on frontend; implement family-level revocation for server-side guarantees. Current tests verify revocation winning a race and single-winner rotation, not successor revocation. |
| High | Production secrets and HTTPS are deployment-dependent | Generate independent high-entropy JWT/admin secrets, enforce HTTPS, leave REFRESH_COOKIE_SECURE enabled, and avoid logging Authorization, Cookie, Set-Cookie or credential bodies. |
| Medium | Existing access JWTs survive logout until their configured expiry (15 minutes by default) | Document this intended MVP trade-off; use session-state checks if immediate revocation becomes necessary. |
| Medium | Username enumeration and timing differences | Registration exposes conflicts by design; login performs Argon2 only for existing users. Consider dummy verification and abuse controls. |
| Medium | Expired/revoked refresh rows accumulate | Add scheduled retention/cleanup aligned with any future reuse-detection policy. |
| Medium | XSS can still issue authenticated same-origin requests | Use CSP, safe frontend rendering, dependency updates and no unsafe HTML injection. |
| Medium | Response lost after a successful commit | Old refresh token is already consumed; frontend may need login again. Coordinate refresh calls and avoid blind retry of rotation. |

CI runs on pull requests to `main` and pushes to `main`. It checks lint,
formatting, types, migrations and tests in an isolated environment using locked
dependencies. Follow the [README](../README.md#testing) for equivalent local
checks. Audit locked dependencies and deployment configuration separately;
CI is not a vulnerability scan or a browser security test.
