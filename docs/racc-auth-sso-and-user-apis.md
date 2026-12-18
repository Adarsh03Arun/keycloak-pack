# RACC authentication, SSO, and Keycloak user APIs

Validation checklist + Admin REST APIs for hospital realms (`hospital-<slug>`).
RACC authenticates only against Keycloak (OIDC). Google / Azure / other IdPs are
brokered by Keycloak — RACC never talks to them directly.

Related: `hospital-onboarding/DECISION.md`, `hospital-onboarding/hospital.env.example`,
`scripts/onboard-hospital.sh`, `scripts/bootstrap_keycloak.sh` (IdP flags).

---

## 1. Nomenclature — what the names mean

Plain-language meanings for terms and env/API flags used in this pack. Read this
first when validating config or wiring the backend.

### 1.1 Core concepts

| Term | Meaning |
|---|---|
| **Keycloak** | Our identity server. Issues login sessions and JWT access tokens. Apps trust Keycloak, not Google/Azure directly. |
| **OIDC (OpenID Connect)** | Login protocol on top of OAuth 2.0. RACC uses the *authorization code* flow with Keycloak. |
| **SSO (Single Sign-On)** | User signs in once (e.g. Google/Azure) and can reach apps without a separate hospital password — *if* Keycloak brokers that IdP. |
| **IdP (Identity Provider)** | Upstream login system (Google, Azure AD, Okta, hospital AD). Keycloak can *broker* it. |
| **Broker / federation** | Keycloak sits in the middle: user clicks “Sign in with Azure” → Azure authenticates → Keycloak creates/links a local user → RACC still only talks to Keycloak. |
| **Realm** | Isolated tenancy bucket in Keycloak. **One hospital = one realm** named `hospital-<slug>`. Users, clients, and groups in realm A are invisible to realm B. |
| **Client** | An application registered in a realm (`racc`, `pod`). Has redirect URLs and security settings. Not a human user. |
| **User** | A person (or service account) who can log in. Has `id` (UUID), `username`, optional `email`, password and/or IdP link. |
| **Group** | Named membership set. We use groups for **personas** (`persona-doctor`, …). Assigned once; applies to every client in the realm. |
| **Persona** | Job function in the hospital product (Nurse, Doctor, Lab, …). *Not* a fine-grained permission. Stored as realm group `persona-<key>`. |
| **Permission matrix** | Which actions a persona may take (e.g. Claims:view). Lives in the **org DB**, keyed by persona — not in Keycloak. |
| **JWT / access token** | Signed JSON Keycloak gives RACC after login. Holds `sub`, `iss`, `groups`, expiry, etc. RACC validates it on each API call. |
| **Claim** | One field inside the JWT (e.g. `groups`, `email`, `sub`). |
| **Mapper (protocol mapper)** | Keycloak rule that copies user/group data into token claims (ours: `persona-groups` → `groups`). |
| **PKCE** | Extra proof for public (browser) clients so authorization codes cannot be stolen and replayed. We require method `S256`. |
| **Public client** | App that cannot keep a secret (SPA / mobile). Uses PKCE; no `client_secret` in the browser. |
| **Confidential client** | Backend app that *can* keep a secret. Preferred for Admin/user-management APIs. |
| **Discovery URL / well-known** | Standard JSON document listing auth, token, and JWKS endpoints for a realm or IdP. |
| **JWKS** | Public keys used to verify JWT signatures. |
| **Issuer (`iss`)** | Who minted the token — for us: `{KC_URL}/realms/hospital-<slug>`. |
| **Subject (`sub`)** | Stable user id in the token. For local Keycloak users this equals the Keycloak user UUID. We mirror it as org DB `external_subject`. |
| **Audience / `azp`** | Which client the token is for (authorized party). RACC should check it matches `racc`. |
| **Slug** | Short URL-safe hospital id (`meridian`, `tch`). Used in realm name and env files: `hospital-meridian`. |
| **SoR (system of record)** | Authoritative store for a fact. Personas → Keycloak; permission cells → org DB. |
| **Admin API** | Keycloak HTTP APIs under `/admin/realms/...` to create users, groups, clients, IdPs. Needs a privileged bearer token. |
| **Master realm** | Built-in Keycloak realm that holds platform admins (`KC_ADMIN_*`). Not a hospital realm. |

### 1.2 Env / flag names (hospital + Keycloak)

| Flag / param | Meaning |
|---|---|
| `KC_URL` | Base URL of the Keycloak server (scheme + host + port), e.g. `http://127.0.0.1:8080`. No trailing path. |
| `KC_ADMIN_USER` | Username of a Keycloak **master**-realm admin used by scripts/backend to call Admin APIs. |
| `KC_ADMIN_PASSWORD` | Password for that admin. Treat as a secret; prefer a dedicated service client in production. |
| `HOSPITAL_SLUG` | Short hospital code. Realm becomes `hospital-${HOSPITAL_SLUG}`. |
| `HOSPITAL_DISPLAY_NAME` | Human-readable hospital name on the login page and Admin UI. |
| `HOSPITAL_ID` | Id of the hospital row in the **org DB** (may match slug or be a UUID). Used only by sync — not Keycloak’s realm name. |
| `SSL_REQUIRED` | Whether Keycloak insists on HTTPS for login/token calls. `none` = allow HTTP (dev). `external` = HTTPS required except localhost. `all` = HTTPS everywhere. |
| `LOGIN_THEME` | Keycloak login skin name. Ours is `xelerait` (branded JAR). |
| `LOGIN_LOGO_URL` | Public HTTPS URL of the hospital logo; stored as realm attribute `loginLogoUrl` for the theme. |
| `RACC_CLIENT_ID` | OIDC `client_id` string for the RACC app (default `racc`). Must match what the RACC frontend sends. |
| `RACC_ROOT_URL` | Canonical base URL of the RACC web app (used as Keycloak client `rootUrl`). |
| `RACC_REDIRECT_URIS` | Allowlist of URLs Keycloak may redirect to *after* login (space-separated in env). Prevents open redirects. |
| `RACC_WEB_ORIGINS` | Browser CORS origins allowed to talk to Keycloak from RACC (space-separated). |
| `POD_CLIENT_ID` | Same idea as RACC, for the medical POD / kiosk app (default `pod`). |
| `POD_ENABLED` | `true`/`false` — whether the `pod` client is enabled in Keycloak. |
| `POD_ROOT_URL` / `POD_REDIRECT_URIS` / `POD_WEB_ORIGINS` | Same meanings as `RACC_*`, for the POD app. |
| `ORG_DB_HOST` / `PORT` / `NAME` / `USER` / `PASSWORD` | Postgres connection for the org DB (permissions + mirrored users). Not Keycloak’s own database. |
| `OAUTH_IDP_ALIAS` | Short name of the brokered IdP inside Keycloak (`google`, `azure`, …). Appears in broker URLs and on the login button. |
| `OAUTH_IDP_DISCOVERY_URL` | Upstream IdP’s `/.well-known/openid-configuration` URL. Keycloak imports endpoints from it. |
| `OAUTH_IDP_CLIENT_ID` | Client id of the app you registered **at Google/Azure** (Keycloak is the OAuth client of that IdP). |
| `OAUTH_IDP_CLIENT_SECRET` | Secret for that Google/Azure app registration. |
| Auth mode `local` | Users log in with Keycloak username/password only (no Google/Azure button). |
| Auth mode `oidc-broker` | Users are expected to use the external IdP; local passwords optional/disabled. |
| Auth mode `both` | Local password **and** IdP button available. |

### 1.3 Client / realm security fields (API & Admin Console)

| Field | Meaning |
|---|---|
| `publicClient` | `true` = no client secret (browser app). Pair with PKCE. |
| `pkce.code.challenge.method` = `S256` | Only accept SHA-256 PKCE challenges. |
| `standardFlowEnabled` | Allows authorization-code login (normal browser SSO). Keep `true` for RACC. |
| `directAccessGrantsEnabled` | Allows “password grant” (app posts username/password to token endpoint). Keep **`false`** — less secure, easy to misuse. |
| `registrationAllowed` | If `true`, strangers can self-sign-up on the realm login page. We keep **`false`**; provision via Admin API or IdP. |
| `redirectUris` | Same as `RACC_REDIRECT_URIS` inside the client JSON. |
| `webOrigins` | Same as `RACC_WEB_ORIGINS` inside the client JSON. |
| `enabled` (user or client) | Soft switch: disabled users/clients cannot authenticate. |
| `emailVerified` | Whether Keycloak treats the email as confirmed. |
| `temporary` (password) | If `true`, user must change password at next login. |

### 1.4 IdP broker settings

| Field | Meaning |
|---|---|
| `enabled` (IdP) | Show this IdP as a login option. |
| `trustEmail` | Trust the IdP’s email as verified (skip Keycloak email verification). |
| `syncMode` `IMPORT` | On first login, copy profile from IdP; later logins do not overwrite local edits. |
| `syncMode` `FORCE` | Every login overwrites local profile fields from the IdP. |
| Broker redirect URI | URL you must register at Google/Azure: `{KC_URL}/realms/{realm}/broker/{alias}/endpoint`. |

### 1.5 Token / org-DB field names

| Name | Meaning |
|---|---|
| `groups` (JWT claim) | List of Keycloak group names for the user, e.g. `["persona-doctor"]`. |
| `persona-<key>` | Group naming convention. `<key>` matches `personas.json` (`doctor`, `nurse`, …). |
| `external_subject` | Org DB column storing Keycloak user id (`sub`) so app rows link to IAM. |
| `role_key` | Org DB persona catalog key (same string as persona `<key>`, without the `persona-` prefix). |

### 1.6 Naming patterns (how to read identifiers)

| Pattern | Example | Reads as |
|---|---|---|
| `hospital-<slug>` | `hospital-meridian` | Realm for that hospital |
| `persona-<key>` | `persona-nurse` | Group = Nurse persona |
| `hospital-<slug>.env` | `hospital-meridian.env` | Onboard/sync env file for that hospital |
| `RACC_*` | `RACC_ROOT_URL` | Settings for the RACC client |
| `POD_*` | `POD_ENABLED` | Settings for the POD client |
| `OAUTH_IDP_*` | `OAUTH_IDP_ALIAS` | Settings for an external SSO broker |
| `KC_*` | `KC_URL` | Settings for talking to Keycloak itself |
| `ORG_DB_*` | `ORG_DB_NAME` | Settings for the permissions database |

---

## 2. Model (what to validate)

| Concern | System of record | How it shows up |
|---|---|---|
| Hospital | Keycloak **realm** `hospital-<slug>` | JWT `iss` |
| App | Client `racc` (and optional `pod`) | JWT `azp` / audience |
| Persona (Doctor, Nurse, …) | Realm **groups** `persona-<key>` | JWT claim `groups` |
| Permission matrix | Org DB | After sync from KC |
| User identity | Keycloak user `id` (= JWT `sub` for local users) | Org DB `external_subject` |

Personas come from `hospital-onboarding/personas.json`. One group membership
covers both `racc` and `pod`.

---

## 3. Config flags to validate

Meanings of each name: **§1**. This section is the checklist only.

### 3.1 Keycloak / hospital realm (`hospital-<slug>.env`)

| Param | Required | Validate |
|---|---|---|
| `KC_URL` | yes | Reachable; discovery works (see §6) |
| `KC_ADMIN_USER` / `KC_ADMIN_PASSWORD` | yes | Master-realm admin; can get Admin API token |
| `HOSPITAL_SLUG` | yes | Realm name = `hospital-${HOSPITAL_SLUG}` |
| `HOSPITAL_DISPLAY_NAME` | yes | Shown on login / Admin |
| `SSL_REQUIRED` | yes | `none` on HTTP-dev VMs; `external` (or `all`) behind HTTPS |
| `LOGIN_THEME` | no | Default `xelerait` |
| `LOGIN_LOGO_URL` | no | Public HTTPS URL; realm attr `loginLogoUrl` |
| `RACC_CLIENT_ID` | no | Default `racc` |
| `RACC_ROOT_URL` | yes (prod) | Matches real RACC origin |
| `RACC_REDIRECT_URIS` | yes | Exact paths / patterns; not `*` in prod |
| `RACC_WEB_ORIGINS` | yes | CORS allowlist for SPA |
| `POD_*` / `POD_ENABLED` | no | Same pattern when POD is on |

**Client security (set by onboard script — confirm in Admin or via API):**

- `publicClient: true` + PKCE `S256`
- `standardFlowEnabled: true` (authorization code)
- `directAccessGrantsEnabled: false` (no resource-owner password grant)
- Protocol mapper `persona-groups` → claim `groups` (full.path = false)
- `registrationAllowed: false` on the realm

### 3.2 SSO / third-party IdP (optional — Google, Azure AD, Okta, …)

Keycloak **Identity provider** (OIDC broker). Already implemented for the shared
`tch` / prompt-vault bootstrap (`OAUTH_IDP_*` in `scripts/bootstrap_keycloak.sh`).
**Not yet wired into** `onboard-hospital.sh` — same Admin APIs apply per hospital
realm; add these to hospital env when you enable SSO.

| Param | Required if SSO on | Example |
|---|---|---|
| `OAUTH_IDP_ALIAS` | yes | `google`, `azure`, `hospital-aad` |
| `OAUTH_IDP_DISCOVERY_URL` | yes | Provider `/.well-known/openid-configuration` |
| `OAUTH_IDP_CLIENT_ID` | yes | App registration client id |
| `OAUTH_IDP_CLIENT_SECRET` | yes | App registration secret |
| Auth mode (your backend flag) | recommended | `local` \| `oidc-broker` \| `both` |

**On the Google / Azure side**, register redirect URI:

```text
{KC_URL}/realms/hospital-<slug>/broker/<OAUTH_IDP_ALIAS>/endpoint
```

**Useful IdP toggles (Admin API / console):**

| Setting | Typical value | Notes |
|---|---|---|
| `enabled` | `true` | Shows SSO button on login |
| `trustEmail` | `true` if IdP verifies email | Skip KC email verify |
| `syncMode` | `IMPORT` or `FORCE` | How profile attrs sync on login |
| First-broker flow / default groups | assign `persona-*` | Or assign persona via your backend after first login |

Leave IdP unset → Keycloak-local users only. Set IdP → same RACC OIDC code path;
only the login page gains an SSO option.

### 3.3 RACC application env (OIDC client)

| Param | Value |
|---|---|
| Issuer | `{KC_URL}/realms/hospital-<slug>` |
| Authorization | `{issuer}/protocol/openid-connect/auth` |
| Token | `{issuer}/protocol/openid-connect/token` |
| JWKS | `{issuer}/protocol/openid-connect/certs` |
| Logout | `{issuer}/protocol/openid-connect/logout` |
| `client_id` | `racc` |
| PKCE | S256 (required for public client) |
| Validate on each request | `iss`, signature (JWKS), expiry; treat `groups` as personas |

Permissions: map `persona-<key>` → org DB matrix (do not encode fine-grained
permissions only in Keycloak).

### 3.4 Org DB sync (optional for auth; required for permissions)

| Param | Purpose |
|---|---|
| `ORG_DB_*`, `HOSPITAL_ID` | `scripts/sync-kc-personas-to-orgdb.sh` |
| Mirror | KC user id → `users.external_subject`; persona group → role |

---

## 4. Secure defaults checklist

- [ ] One realm per hospital; RACC is a client inside that realm
- [ ] Redirect URIs / web origins locked to real hosts (no `*` in prod)
- [ ] HTTPS in front of Keycloak; `SSL_REQUIRED=external` (or `all`)
- [ ] Password grant disabled; use authorization code + PKCE
- [ ] Self-registration off; users created by Admin API or IdP first-login
- [ ] Personas only via `persona-*` groups (not duplicated as client roles)
- [ ] Backend uses a **service account** or guarded admin credentials for user APIs — never embed master admin password in the browser
- [ ] Prefer a dedicated confidential client with `realm-management` roles (or finer) over sharing `kc-admin` long-term

---

## 5. Keycloak Admin APIs — create / manage users (for your backend)

Base: `{KC_URL}/admin/realms/{realm}`  
Auth: `Authorization: Bearer <access_token>`

`{realm}` = `hospital-<slug>` (example: `hospital-meridian`).

### 5.1 Get an admin access token

Use the **master** realm for the bootstrap admin (what our scripts use), or a
confidential client in the hospital realm with manage-users rights.

```http
POST {KC_URL}/realms/master/protocol/openid-connect/token
Content-Type: application/x-www-form-urlencoded

client_id=admin-cli
&username={KC_ADMIN_USER}
&password={KC_ADMIN_PASSWORD}
&grant_type=password
```

Response: JSON with `access_token` (short-lived). Refresh before expiry.

**Production preference:** confidential client + `client_credentials` with only
the roles you need (`manage-users`, `view-users`, `query-groups`, …) instead of
password grant as the hospital bootstrap admin.

### 5.2 Create a user

```http
POST {KC_URL}/admin/realms/{realm}/users
Authorization: Bearer {access_token}
Content-Type: application/json

{
  "username": "jane.doe",
  "email": "jane.doe@hospital.example",
  "firstName": "Jane",
  "lastName": "Doe",
  "enabled": true,
  "emailVerified": true,
  "attributes": {}
}
```

**Success:** `201 Created`. User id is in the `Location` header:

```text
Location: {KC_URL}/admin/realms/{realm}/users/{userId}
```

There is **no user body** in the 201 response by default — parse `Location` or
look up by username (next call).

**Conflict:** `409` if username/email already exists (depending on realm settings).

**curl example:**

```bash
KC_URL=http://127.0.0.1:8080
REALM=hospital-meridian
TOKEN=...   # from §5.1

curl -sS -D - -o /dev/null -X POST \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  "${KC_URL}/admin/realms/${REALM}/users" \
  -d '{
    "username": "jane.doe",
    "email": "jane.doe@hospital.example",
    "firstName": "Jane",
    "lastName": "Doe",
    "enabled": true,
    "emailVerified": true
  }'
# Read userId from Location header
```

### 5.3 Find user id by username (if you did not keep Location)

```http
GET {KC_URL}/admin/realms/{realm}/users?username={username}&exact=true
Authorization: Bearer {access_token}
```

Response: JSON array; take `[0].id`.

### 5.4 Set / reset password (local users only; skip if SSO-only)

```http
PUT {KC_URL}/admin/realms/{realm}/users/{userId}/reset-password
Authorization: Bearer {access_token}
Content-Type: application/json

{
  "type": "password",
  "value": "TemporaryPass-ChangeMe!",
  "temporary": true
}
```

`temporary: true` forces change on next login.

### 5.5 Assign a persona group

1. Resolve group id for `persona-<key>` (e.g. `persona-doctor`):

```http
GET {KC_URL}/admin/realms/{realm}/groups?search=persona-doctor&exact=true
Authorization: Bearer {access_token}
```

2. Attach user to group:

```http
PUT {KC_URL}/admin/realms/{realm}/users/{userId}/groups/{groupId}
Authorization: Bearer {access_token}
```

(No body. Success: `204`.)

List current groups:

```http
GET {KC_URL}/admin/realms/{realm}/users/{userId}/groups
```

Remove:

```http
DELETE {KC_URL}/admin/realms/{realm}/users/{userId}/groups/{groupId}
```

### 5.6 Other user operations your backend may need

| Action | Method / path |
|---|---|
| Get user | `GET /admin/realms/{realm}/users/{userId}` |
| Update profile | `PUT /admin/realms/{realm}/users/{userId}` (full representation) |
| Disable | `PUT .../users/{userId}` with `"enabled": false` |
| Delete | `DELETE /admin/realms/{realm}/users/{userId}` |
| List users | `GET /admin/realms/{realm}/users?search=...&first=0&max=50` |
| Send verify email | `PUT .../users/{userId}/send-verify-email` |
| Logout all sessions | `POST .../users/{userId}/logout` |

### 5.7 Minimal backend flow (recommended)

1. Obtain admin (or service-account) token.
2. `POST .../users` → parse `userId` from `Location`.
3. Optionally `PUT .../reset-password` (local auth).
4. Resolve `persona-<key>` group id → `PUT .../users/{id}/groups/{groupId}`.
5. Run org-DB sync (or upsert `external_subject` = Keycloak `userId` yourself).
6. User signs into RACC via OIDC; token includes `groups: ["persona-doctor", ...]`.

### 5.8 SSO-brokered users

If the hospital uses Google/Azure IdP, you often **do not** create a password:

- Either let first IdP login create the KC user (then your backend assigns persona), or
- Pre-create the KC user (email/username) with **no** password and link/federate later.

Still use the same Admin APIs to assign `persona-*` groups.

---

## 6. Validation commands (smoke)

Replace `KC_URL`, `REALM`, `TOKEN` as needed.

```bash
# Discovery (RACC issuer)
curl -sS "${KC_URL}/realms/${REALM}/.well-known/openid-configuration" | jq .issuer,.authorization_endpoint,.token_endpoint,.jwks_uri

# Admin token
TOKEN=$(curl -sf -X POST "${KC_URL}/realms/master/protocol/openid-connect/token" \
  -d "client_id=admin-cli" \
  -d "username=${KC_ADMIN_USER}" \
  -d "password=${KC_ADMIN_PASSWORD}" \
  -d "grant_type=password" | jq -r .access_token)

# Realm + clients + persona groups exist
curl -sf -H "Authorization: Bearer ${TOKEN}" "${KC_URL}/admin/realms/${REALM}" | jq .realm,.sslRequired,.loginTheme
curl -sf -H "Authorization: Bearer ${TOKEN}" "${KC_URL}/admin/realms/${REALM}/clients?clientId=racc" | jq '.[0].clientId,.redirectUris,.publicClient'
curl -sf -H "Authorization: Bearer ${TOKEN}" "${KC_URL}/admin/realms/${REALM}/groups?max=100" | jq '[.[].name | select(startswith("persona-"))]'

# Optional: IdP present
curl -sf -H "Authorization: Bearer ${TOKEN}" "${KC_URL}/admin/realms/${REALM}/identity-provider/instances" | jq '.[].alias,.providerId,.enabled'
```

Onboard + sync (from pack root):

```bash
./scripts/onboard-hospital.sh ./hospital-<slug>.env
./scripts/sync-kc-personas-to-orgdb.sh ./hospital-<slug>.env   # when org DB is up
```

---

## 7. Gaps / follow-ups

| Item | Status |
|---|---|
| Hospital realm + `racc` + persona groups | Done (`onboard-hospital.sh`) |
| Org DB persona sync | Done (`sync-kc-personas-to-orgdb.sh`) |
| `OAUTH_IDP_*` on **hospital** onboard | Not wired yet — reuse logic from `bootstrap_keycloak.sh` |
| Dedicated confidential client for backend user-admin | Recommended; not created by onboard today |
| Keycloak login for auditor / Prompt Vault UI | Separate from RACC hospital realms |

---

## 8. Quick reference — create user + persona

```bash
# 1) token (§5.1)
# 2) create
LOC=$(curl -sS -D - -o /dev/null -X POST \
  -H "Authorization: Bearer ${TOKEN}" -H "Content-Type: application/json" \
  "${KC_URL}/admin/realms/${REALM}/users" \
  -d '{"username":"jane.doe","email":"jane.doe@hospital.example","enabled":true,"emailVerified":true}' \
  | awk -F'/users/' '/^Location:/ {print $2}' | tr -d '\r')
USER_ID=$(echo "$LOC" | tr -d '[:space:]')

# 3) password (local only)
curl -sS -X PUT -H "Authorization: Bearer ${TOKEN}" -H "Content-Type: application/json" \
  "${KC_URL}/admin/realms/${REALM}/users/${USER_ID}/reset-password" \
  -d '{"type":"password","value":"ChangeMe-Now!","temporary":true}'

# 4) persona-doctor
GID=$(curl -sf -H "Authorization: Bearer ${TOKEN}" \
  "${KC_URL}/admin/realms/${REALM}/groups?search=persona-doctor&exact=true" \
  | jq -r --arg n persona-doctor '[.[] | select(.name==$n)][0].id')
curl -sS -X PUT -H "Authorization: Bearer ${TOKEN}" \
  "${KC_URL}/admin/realms/${REALM}/users/${USER_ID}/groups/${GID}"
```
