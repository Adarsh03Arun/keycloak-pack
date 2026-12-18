# Internal Keycloak realm for the engineering team

**Audience:** engineering, whoever stands up Keycloak, whoever edits the app VM  
**Scope:** let the XelerAIT engineering team sign in to the pilot app with Keycloak.  
**Lighter path (Google SSO at the front door):** `docs/engineering-team-google-sso-action-plan.md` — no TCH/API code change; engineers use Google via Keycloak.  
**Lighter path (Keycloak username/password):** `docs/engineering-team-keycloak-action-plan.md`.  
**Out of scope for this cut:** hospital realms (`hospital-<slug>`), persona groups, the permission matrix, org-database sync, Google / Azure login.

The password popup on `https://tch.xelerait.ai` today is Nginx Basic authentication plus an IP allowlist (Siba and NP). It is not Keycloak. Nginx also strips the `Authorization` header, so a Keycloak access token sent through `/backend/` or `/revenue-assurance/` is dropped until that proxy rule is changed.

The old Keycloak VM `xel-openbao-keycloak-dev` is terminated. Do not turn it back on. Stand up a new Keycloak and do not reuse its admin password or client secrets.

## 1. What “done” means

- One realm, `tch`, holds XelerAIT staff.
- Every engineer is a user in the group `xelerait-engineering`.
- Opening the app with no Keycloak session redirects to the Keycloak login page.
- After login, the app accepts the token only when `iss` is `https://<kc-host>/realms/tch` and the user is in `xelerait-engineering`.
- Someone who is not in that group cannot use the app.
- The Nginx Basic-auth popup is gone on the app paths the engineering team uses. The network allowlist or VPN can stay until the pilot is wider.

Hospital personas and “a token from another hospital must fail” are the next pilot, not this one.

## 2. Work to do

### A. Keycloak host (new VM or a fresh install)

1. Pick one public HTTPS name before the first start, for example `https://auth.xelerait.ai`. Keycloak writes that name into every token (`KC_HOSTNAME`). Changing it later invalidates logins.
2. Put TLS in front of Keycloak (Nginx or a load balancer). Do not publish port 8080 on the internet.
3. Start Keycloak from this pack (`docker/`, see `docs/keycloak-setup.md`). It needs its own Postgres database and a DB user that can create tables. Those credentials stay on the **Keycloak** host, not the app VM.
4. Set the realm SSL mode to `external` so browsers must use HTTPS. Master-admin login from outside the host also requires HTTPS.
5. Create realm `tch` (the internal realm). Leave `registrationAllowed` off. Engineers are added by an admin, not by self-signup.
6. Create group `xelerait-engineering`.
7. Create one OIDC client for the app, suggested client id `tch-app`:
   - Standard flow on, direct access grants (password grant) off.
   - Public client with PKCE (`S256`) if the browser (TCH) talks to Keycloak directly.
   - If a backend exchanges the authorization code itself, make that client confidential and store the secret only on the app VM.
   - Redirect URIs: the app origin only, for example `https://tch.xelerait.ai/*`. No `*` across all hosts.
   - Web origins: `https://tch.xelerait.ai`.
   - Put the group in the token (group membership mapper) so the app can see `xelerait-engineering`.
8. Create one user per engineer (Admin Console, or `employee_admin` with `KC_REALM=tch`). Set a temporary password or send an invite. Add each user to `xelerait-engineering`.
9. Confirm discovery from the app VM:

   ```bash
   curl -fsS https://auth.xelerait.ai/realms/tch/.well-known/openid-configuration
   ```

   `issuer` in that JSON must be exactly the issuer you will put in the app env.

### B. App VM (`xel-ch-demo-app-v2`)

The app does not read Keycloak settings yet. Adding the variables below does nothing until TCH, Revenue Assurance, and Enterprise Agent actually redirect to Keycloak and check the token. Track that as the application change. Until it ships, keep the synthetic development identity out of any session that is supposed to show a real person.

1. Open the app to the engineering team. Today GCP firewall, nftables, and Nginx allow only two addresses. Add their IPs, or put them on VPN/IAP. A Keycloak account does not bypass that allowlist.
2. Stop asking for the Nginx Basic-auth password on the app paths. That file is `/etc/nginx/.htpasswd-tch`, site `/etc/nginx/sites-available/tch-https`. Leave the allowlist in place if the pilot is still restricted.
3. Stop stripping `Authorization` on `/backend/` and `/revenue-assurance/`, or the API will never see the bearer token.
4. Point the browser app at the realm and client in section 3. TCH is a static build: `VITE_*` values are baked in at **build** time, then copied to `/var/www/tch`. Changing the VM env without rebuilding TCH does not change the login page.
5. Point the APIs at the same issuer. They must check signature (JWKS), `iss`, `exp`, audience, and group `xelerait-engineering`. Reject tokens from any other realm.
6. Restart only after the code is deployed:

   ```bash
   sudo systemctl restart revenue-assurance enterprise-agent
   ```

### C. Prove it

- Engineer in `xelerait-engineering` can open the app, land on Keycloak, and come back signed in.
- Wrong password fails at Keycloak.
- A user with no group gets no app access.
- A token from another realm is rejected by the API.
- Calling the API with no `Authorization` header is rejected.
- An IP that is not allowlisted still cannot open the site, if the allowlist stays.

## 3. What to put on the app VM

Do **not** put Keycloak admin passwords, the Keycloak database password, or a copied access token in the app env. Access tokens last minutes and are issued when someone logs in. The app VM only needs the issuer and the client identity.

Suggested file for the APIs (same values in both env files if both services verify the token):

- `/etc/enterprise-agent/enterprise-agent.env`
- `/etc/revenue-assurance/revenue-assurance.env`

```ini
# Who minted the token. Must match the discovery "issuer" exactly.
OIDC_ISSUER=https://auth.xelerait.ai/realms/tch

# Client created in realm tch for the engineering team.
OIDC_CLIENT_ID=tch-app

# Only if that client is confidential. Leave unset for a public PKCE client.
# OIDC_CLIENT_SECRET=<from Keycloak: Clients → tch-app → Credentials>

# Optional; default is ${OIDC_ISSUER}/protocol/openid-connect/certs
OIDC_JWKS_URL=https://auth.xelerait.ai/realms/tch/protocol/openid-connect/certs

# Token must be for this client.
OIDC_AUDIENCE=tch-app

# User must be in this group or the API returns 403.
OIDC_REQUIRED_GROUP=xelerait-engineering
```

TCH frontend, set at **build** time (these are visible in the browser bundle; never put a client secret here):

```ini
VITE_OIDC_ISSUER=https://auth.xelerait.ai/realms/tch
VITE_OIDC_CLIENT_ID=tch-app
VITE_OIDC_REDIRECT_URI=https://tch.xelerait.ai/
```

Replace `auth.xelerait.ai` with the hostname chosen in step A1. Use that same hostname in Keycloak, in these files, and in the client redirect URI.

## 4. What stays on the Keycloak host only

| Secret | Where it lives | Why it is not on the app VM |
|---|---|---|
| `KEYCLOAK_ADMIN_PASSWORD` | Keycloak host env | Master-realm admin. The app must not manage Keycloak. |
| `KEYCLOAK_DB_PASSWORD` | Keycloak host env | Database for Keycloak itself. |
| Engineer passwords | Keycloak user store | Each person types their own at the login page. |
| Access token / refresh token | Browser session after login | Short-lived. Do not paste one into an env file. |

`employee_admin` needs `KC_URL`, `KC_REALM=tch`, and either a realm service-account (`KC_CLIENT_ID` + `KC_CLIENT_SECRET`) or the master admin password. Run that from an admin workstation or the Keycloak host. Do not add the master admin password to the app VM.

## 5. Explicitly not required for the engineering team

- `hospital-*` realms, `persona-*` groups, `personas.json`
- `ORG_DB_*` and `scripts/sync-kc-personas-to-orgdb.sh`
- Google, Azure, or Microsoft as an identity provider
- OpenBao AppRole `role_id` / `secret_id` (that is prompt storage, not app login)
- The Revenue Assurance development identity (`READINESS_DEVELOPMENT_IDENTITY_PATH`). Turn that off once real tokens are enforced. Do not use it to skip Keycloak.

## 6. APIs the app code calls

`{KC_URL}` is the Keycloak origin, for example `https://auth.xelerait.ai`. `{realm}` is `tch` for the engineering team and `hospital-<slug>` in the hospital pilot. `{issuer}` is `{KC_URL}/realms/{realm}`.

The login calls below are the ones to build into TCH and into the Revenue Assurance and Enterprise Agent APIs. They are standard OpenID Connect. Do not hardcode `tch` or `xelerait-engineering` in source. Read issuer, client id, redirect URI, audience, and the allowed groups from configuration.

### 6.1 Login (browser and token handler)

| Step | Call | Who calls it |
|---|---|---|
| Discover endpoints | `GET {issuer}/.well-known/openid-configuration` | App, on startup or first login |
| Send the user to log in | `GET {issuer}/protocol/openid-connect/auth` | Browser redirect |
| Exchange the code | `POST {issuer}/protocol/openid-connect/token` | TCH backend or the API that holds the client secret |
| Refresh | `POST {issuer}/protocol/openid-connect/token` | Same caller, when the access token expires (about 5 minutes) |
| Load signing keys | `GET {issuer}/protocol/openid-connect/certs` | Every API that accepts the bearer token |
| Optional profile | `GET {issuer}/protocol/openid-connect/userinfo` | App, with `Authorization: Bearer <access_token>` |
| Log out | `GET {issuer}/protocol/openid-connect/logout` | Browser redirect |

Authorization redirect query string:

```text
client_id={OIDC_CLIENT_ID}
redirect_uri={the app callback}
response_type=code
scope=openid
state={random}
code_challenge={PKCE S256}
code_challenge_method=S256
```

Token request body (`application/x-www-form-urlencoded`):

```text
grant_type=authorization_code
client_id={OIDC_CLIENT_ID}
redirect_uri={the same callback}
code={code from Keycloak}
code_verifier={PKCE verifier}
client_secret={only if the client is confidential}
```

Refresh uses the same token URL with `grant_type=refresh_token`, `client_id`, `refresh_token`, and `client_secret` when the client is confidential.

### 6.2 What every protected API checks

The browser sends `Authorization: Bearer <access_token>` to `/backend/` and `/revenue-assurance/`. Nginx must leave that header in place. On each request the API checks:

| Check | Fail |
|---|---|
| Signature using the JWKS from `.../certs` | 401 |
| `iss` equals `OIDC_ISSUER` | 401 |
| `exp` is in the future | 401 |
| `aud` or `azp` matches `OIDC_AUDIENCE` / the app client id | 401 |
| `groups` contains the group this deployment requires | 403 |

For the engineering team the required group is `xelerait-engineering`. For a hospital the groups look like `persona-doctor`. The check is the same function. Only the configured group list changes.

Claims the app should read from the token:

| Claim | Use |
|---|---|
| `sub` | Stable Keycloak user id. Store this as the link to the app user. |
| `preferred_username`, `email`, `given_name`, `family_name` | Display only. Do not authorize from these. |
| `groups` | Which engineering-team group or `persona-*` groups the user is in. |

### 6.3 Staff-management APIs (hospital admin screens, not the engineering-team login)

The login flow does not call these. Build them when the app creates employees or assigns personas. Same paths in every realm. A realm service account (`client_credentials`) calls them. Do not put the master admin password in the app.

| Action | Call |
|---|---|
| Service-account token | `POST {KC_URL}/realms/{realm}/protocol/openid-connect/token` with `grant_type=client_credentials` |
| Create user | `POST {KC_URL}/admin/realms/{realm}/users` |
| Find user | `GET {KC_URL}/admin/realms/{realm}/users?username={username}&exact=true` |
| Temporary password | `PUT {KC_URL}/admin/realms/{realm}/users/{userId}/reset-password` |
| Invite email | `PUT {KC_URL}/admin/realms/{realm}/users/{userId}/execute-actions-email` |
| Find a group | `GET {KC_URL}/admin/realms/{realm}/groups?search={groupName}&exact=true` |
| Assign group | `PUT {KC_URL}/admin/realms/{realm}/users/{userId}/groups/{groupId}` |
| List groups | `GET {KC_URL}/admin/realms/{realm}/users/{userId}/groups` |
| Remove group | `DELETE {KC_URL}/admin/realms/{realm}/users/{userId}/groups/{groupId}` |
| Disable or enable | `PUT {KC_URL}/admin/realms/{realm}/users/{userId}` with `{"enabled": false}` or `true` |

`employee_admin` in this pack is a CLI over those admin calls. The app can call the same URLs itself later.

## 7. Same code for the hospital pilot and production

Yes. The integration code stays. The realm does not.

Write the client against `{issuer}` and the checks in section 6.2. The engineering team, the hospital pilot, and production then differ only by configuration and by which groups exist:

| | Engineering team | Hospital pilot / production |
|---|---|---|
| Realm in the issuer | `tch` | `hospital-<slug>` (one realm per hospital) |
| Client id | `tch-app` | `racc` (and `pod` for that app) |
| Group in the token | `xelerait-engineering` | `persona-doctor`, `persona-nurse`, … |
| Who may do what inside the app | Member of that one group, or not | Persona from the token, then the permission matrix in the org database |

Do not fork the login code per hospital. Select the issuer from the hospital URL (or the hospital the user picked) and keep one code path.

Two pieces are extra in the hospital pilot. They are not a rewrite of this login:

- After the token is valid, map `persona-*` to the org-database permission matrix (full / view / none per module). Keycloak does not hold those cells.
- Reject a token whose `iss` is a different hospital's realm, even if the signature is valid. That falls out of checking `iss` against the hospital the request is for.
