# Action plan: Google SSO in front of the app (via Keycloak)

**Audience:** Adarsh (Keycloak + proxy), Siba (GCP / DNS / firewall / HTTPS)  
**Goal:** Opening `https://tch.xelerait.ai` shows a login page. Engineers click **Sign in with Google**, use their own `@xelerait.com` account, and only then reach the app.  
**App code:** unchanged. TCH, Revenue Assurance, and Enterprise Agent do not talk to Google.  
**Pattern:** browser → Nginx → `oauth2-proxy` → Keycloak realm `tch` → Google → back to Keycloak → app.

This is the same front-door approach as `docs/engineering-team-keycloak-action-plan.md`, with Google instead of Keycloak username/password.

Related:

- Local-password front door: `docs/engineering-team-keycloak-action-plan.md`
- In-app token validation (later / hospital): `docs/internal-realm-engineering-team.md`
- IdP glossary and flags: `docs/racc-auth-sso-and-user-apis.md` §3.2
- Script that can create an OIDC IdP: `scripts/bootstrap_keycloak.sh` (`OAUTH_IDP_*`)

## 0. Architecture (read once)

```text
Engineer browser
    │
    ▼
https://tch.xelerait.ai          (app VM: Nginx + oauth2-proxy)
    │  no session → redirect
    ▼
https://<kc-host>/realms/tch     (Keycloak login page)
    │  "Sign in with Google"
    ▼
accounts.google.com
    │  redirects back to Keycloak broker URL
    ▼
Keycloak creates/links user, issues tokens to oauth2-proxy
    │
    ▼
App (TCH / APIs) — no Google secrets, no app rebuild
```

| Piece | Owns | Does not own |
|---|---|---|
| Google Cloud OAuth client | One `client_id` + `client_secret` for Keycloak | Per-user passwords |
| Keycloak IdP `google` | Brokers Google; maps people into realm `tch` | Serving TCH HTML |
| Keycloak client `tch-gate` | App/proxy login to Keycloak | Talking to Google |
| `oauth2-proxy` | Session cookie on the site | App authorization / claim permissions |
| TCH / RA / EA | Unchanged for this cut | Knowing which engineer clicked what (unless you later forward identity) |

**One Google client for the whole engineering realm.** Do not create a Google client per engineer. Do not put the Google secret in TCH, Nginx, or `oauth2-proxy`. Only Keycloak stores it.

## 1. Done when

- [ ] Keycloak realm `tch` exists; Google IdP enabled.
- [ ] Opening `https://tch.xelerait.ai` redirects to Keycloak, then Google.
- [ ] An `@xelerait.com` engineer in group `xelerait-engineering` reaches the app.
- [ ] A Google account outside the allowed set (or outside the group) does not.
- [ ] Shared Nginx Basic-auth popup is gone on those paths.
- [ ] Keycloak Events show Google logins (audit trail).
- [ ] No rebuild of TCH / Revenue Assurance / Enterprise Agent.

## 2. Prerequisites (current state)

Already verified on `xel-openbao-keycloak-dev` (`asia-south1-a`):

- Containers up: `xelerait-keycloak`, `xelerait-keycloak-db`, OpenBao.
- `http://127.0.0.1:8080/realms/master` → `200`.

Still required before Google SSO works for real users:

| Need | Owner | Why |
|---|---|---|
| Public HTTPS URL for Keycloak, e.g. `https://auth.xelerait.ai` | Siba | Google will not complete OAuth against `http://127.0.0.1:8080` |
| DNS A/AAAA (or LB) for that hostname | Siba | Browsers and Google must resolve it |
| TLS certificate in front of Keycloak | Siba | `sslRequired` / browser trust |
| Firewall: engineer IPs → Keycloak `:443` | Siba | Login page loads in the browser |
| Firewall: app VM `10.128.15.225` → Keycloak `:443` | Siba | `oauth2-proxy` calls token + JWKS |
| Engineer IPs on app HTTPS allowlist (GCP + nftables + Nginx) | Siba | Same as today for Siba/NP; expand for the team |
| Access to app VM `xel-ch-demo-app-v2` (or Siba installs proxy) | Siba | Install `oauth2-proxy` + Nginx changes |
| Google Cloud project access to create an OAuth client | Adarsh / Workspace admin | Client id + secret |

Until HTTPS exists, you can still create the realm, group, `tch-gate` client, and IdP config on the VM via SSH tunnel. End-to-end Google login waits for the public Keycloak URL.

## 3. Phase A — Siba (GCP / network / DNS)

Ask Siba to do these in order. Record timestamp, change, and rollback for each.

1. **Confirm Keycloak host stays** `xel-openbao-keycloak-dev` (already running). Do not recreate unless agreed.
2. **HTTPS hostname** for Keycloak, preferred: `auth.xelerait.ai` in the same DNS zone as `tch.xelerait.ai`.
3. **TLS** in front of Keycloak (Nginx/Caddy/LB). Upstream to `127.0.0.1:8080` on that VM. **Do not** publish raw `:8080` to the internet.
4. **Firewall**
   - Engineer `/32`s → Keycloak host TCP **443**
   - App VM `10.128.15.225` → Keycloak host TCP **443**
   - Leave IAP SSH (`35.235.240.0/20` → 22)
   - Do **not** open `0.0.0.0/0` on 8080
5. **App allowlist** — add engineer IPs to the existing HTTPS rule for `35.193.110.6:443`, and mirror in nftables + Nginx on `xel-ch-demo-app-v2`.
6. **Hand back:** final Keycloak URL (`https://auth.xelerait.ai`), confirmation of TLS, list of allowlisted IPs.

Placeholder used below: `https://auth.xelerait.ai`. Replace everywhere if Siba picks another name. That value becomes `KC_HOSTNAME` / issuer base. Changing it later breaks issued tokens and Google redirect URIs.

## 4. Phase B — Google Cloud (one OAuth client)

Owner: whoever can create OAuth clients in the XelerAIT Google Cloud / Workspace project.

1. Google Cloud Console → **APIs & Services → OAuth consent screen**
   - User type: **Internal** (Workspace-only). Prefer this so only company accounts can start the flow.
   - If Internal is not available, use External and restrict later in Keycloak (domain + group).
2. **Credentials → Create credentials → OAuth client ID**
   - Application type: **Web application**
   - Name: e.g. `keycloak-tch-broker`
   - Authorized redirect URIs (exact):

     ```text
     https://auth.xelerait.ai/realms/tch/broker/google/endpoint
     ```

   - No other redirect URIs unless you add another realm later.
3. Copy **Client ID** and **Client secret**. Store in a password manager. Do not put them in git, Slack channels, or the app VM env files.
4. If the consent screen needs scopes, default OpenID scopes (`openid`, `email`, `profile`) are enough.

## 5. Phase C — Keycloak realm `tch` (on the Keycloak VM)

### C.0 Finish Keycloak-only work first (script)

Until Siba has HTTPS and Google OAuth credentials exist, finish the Keycloak side with:

```bash
# on xel-openbao-keycloak-dev, from a clone of this pack that includes engineering-team.csv
export KC_URL=http://127.0.0.1:8080
export KC_ADMIN_USER='...'          # master admin
export KC_ADMIN_PASSWORD='...'
# optional later:
# export OAUTH_IDP_CLIENT_ID='...'
# export OAUTH_IDP_CLIENT_SECRET='...'
# export KC_HOSTNAME_PUBLIC=https://auth.xelerait.ai

chmod +x scripts/setup-engineering-realm.sh
./scripts/setup-engineering-realm.sh
```

That creates realm `tch`, group `xelerait-engineering`, client `tch-gate` (prints the client secret once), turns on login events, and imports users from `engineering-team.csv`. Google IdP is skipped until the two `OAUTH_IDP_*` vars are set. Store the printed `tch-gate` secret offline for `oauth2-proxy`; do not commit it.

Then continue with the Admin Console steps below only if you prefer a manual path, or to verify the script result.

### C.1 Reach the Admin Console

From your laptop:

```bash
gcloud compute ssh xel-openbao-keycloak-dev \
  --project=xel-dev-platform --zone=asia-south1-a --tunnel-through-iap \
  -- -N -L 18080:127.0.0.1:8080
```

Open `http://127.0.0.1:18080/admin/` with the master admin credentials for this VM.

### C.2 Create / configure realm

1. Create realm **`tch`** (skip if it already exists).
2. **Realm settings → Login**
   - User registration: **Off**
   - Forgot password / remember me: as you prefer
3. **Realm settings → General / Login / Sessions** as needed.
4. **Realm settings → Events**
   - Save events: **On**
   - Include login, identity provider login, logout
5. **Realm settings → Security defenses / Tokens** leave defaults unless ops says otherwise.
6. **Realm settings → SSL**
   - After public HTTPS is live: `external` (or `all`)
   - Until then, local tunnel testing may need `none` temporarily; switch back before go-live

Confirm:

```bash
curl -fsS http://127.0.0.1:8080/realms/tch/.well-known/openid-configuration | jq .issuer
```

After HTTPS: issuer must be `https://auth.xelerait.ai/realms/tch` (exact match).

### C.3 Group

**Groups → Create group:** `xelerait-engineering`  
Full path will be `/xelerait-engineering` (required by `oauth2-proxy` later).

### C.4 App client for the proxy (`tch-gate`)

**Clients → Create client**

| Field | Value |
|---|---|
| Client type | OpenID Connect |
| Client ID | `tch-gate` |
| Client authentication | **On** (confidential) |
| Standard flow | **On** |
| Direct access grants | **Off** |
| Implicit | **Off** |
| Valid redirect URIs | `https://tch.xelerait.ai/oauth2/callback` |
| Web origins | `https://tch.xelerait.ai` |
| Root URL (optional) | `https://tch.xelerait.ai` |

**Client scopes / dedicated mappers**

- Add **Group Membership** mapper  
  - Name: `groups`  
  - Token Claim Name: `groups`  
  - Full group path: **On**  
  - Add to ID token and access token: **On**

**Credentials** tab → copy client secret for `tch-gate`. This goes only in `/etc/oauth2-proxy/oauth2-proxy.env` on the app VM. This is **not** the Google secret.

### C.5 Google Identity Provider

**Identity providers → Add provider**

Either:

- Built-in **Google** provider, or  
- Generic **OpenID Connect v1.0** (same idea as `bootstrap_keycloak.sh`)

Recommended values:

| Field | Value |
|---|---|
| Alias | `google` |
| Enabled | On |
| Display name | Google |
| Client ID | *(from Phase B)* |
| Client secret | *(from Phase B)* |
| Trust email | **On** (Google verifies `@xelerait.com`) |
| Sync mode | `IMPORT` (first login copies profile; later logins do not wipe local edits) |

If using generic OIDC discovery:

```text
https://accounts.google.com/.well-known/openid-configuration
```

Broker redirect URI shown by Keycloak (must match Google Cloud exactly):

```text
https://auth.xelerait.ai/realms/tch/broker/google/endpoint
```

Optional but recommended:

- Hide local username/password on the login theme if Google-only is the policy (Authentication → flows / realm login settings, or theme), **or** leave both until the team is comfortable.
- First broker login: decide whether unknown Google users are created automatically. Safer for eng: **pre-create** users / only allow domain + assign group after first login.

### C.6 Who may enter (pick one policy)

**Policy A — Pre-create engineers (safest for a small team)**

1. Users → Add user for each engineer (`username` = email local-part or full email).
2. Email = company email. Email verified = On.
3. No password required if Google-only.
4. Join group `xelerait-engineering`.
5. After first Google login, Keycloak links the Google identity to that user (Account linking / first-broker flow). If auto-link by email is enabled and emails match, linking is smoother.

**Policy B — First Google login creates the user, then restrict**

1. Allow create-user on first broker login.
2. Restrict IdP to hosted domain `@xelerait.com` (Google IdP config / hosted domain field if present; otherwise enforce in `oauth2-proxy` with email domain).
3. Assign default group `xelerait-engineering` via IdP mapper **or** manually after first login.
4. Disable anyone who should not keep access.

`employee_admin` is **not** used here; it assigns hospital `persona-*` groups, not `xelerait-engineering`.

### C.7 Optional: scripted IdP create

Once HTTPS issuer is final and Google credentials exist, from a machine with `kcadm.sh` authenticated:

```bash
export KEYCLOAK_REALM_NAME=tch
export OAUTH_IDP_ALIAS=google
export OAUTH_IDP_DISCOVERY_URL=https://accounts.google.com/.well-known/openid-configuration
export OAUTH_IDP_CLIENT_ID='...'
export OAUTH_IDP_CLIENT_SECRET='...'
# then run the IdP section of scripts/bootstrap_keycloak.sh
# or create via Admin Console (Phase C.5) — Console is fine for one realm
```

Do not commit the secret.

## 6. Phase D — App VM (`xel-ch-demo-app-v2`)

### D.1 Install and run `oauth2-proxy`

Listen on **localhost only** (`127.0.0.1:4180`). No public firewall rule for 4180.

```bash
openssl rand -base64 32 | tr -- '+/' '-_'
```

`/etc/oauth2-proxy/oauth2-proxy.env` (mode `600`, root-owned):

```ini
OAUTH2_PROXY_PROVIDER=keycloak-oidc
OAUTH2_PROXY_OIDC_ISSUER_URL=https://auth.xelerait.ai/realms/tch
OAUTH2_PROXY_CLIENT_ID=tch-gate
OAUTH2_PROXY_CLIENT_SECRET=<tch-gate client secret from Keycloak>
OAUTH2_PROXY_COOKIE_SECRET=<openssl output>
OAUTH2_PROXY_REDIRECT_URL=https://tch.xelerait.ai/oauth2/callback
OAUTH2_PROXY_EMAIL_DOMAINS=xelerait.com
OAUTH2_PROXY_ALLOWED_GROUPS=/xelerait-engineering
OAUTH2_PROXY_COOKIE_SECURE=true
OAUTH2_PROXY_COOKIE_HTTPONLY=true
OAUTH2_PROXY_REVERSE_PROXY=true
OAUTH2_PROXY_HTTP_ADDRESS=127.0.0.1:4180
OAUTH2_PROXY_UPSTREAMS=static://202
OAUTH2_PROXY_SKIP_PROVIDER_BUTTON=true
OAUTH2_PROXY_CODE_CHALLENGE_METHOD=S256
OAUTH2_PROXY_WHITELIST_DOMAINS=auth.xelerait.ai
```

Notes:

- `OIDC_ISSUER_URL` is Keycloak, **not** Google.
- `CLIENT_ID` / `CLIENT_SECRET` are **`tch-gate`**, not the Google pair.
- `EMAIL_DOMAINS=xelerait.com` blocks personal Gmail even if Google login succeeds.
- `ALLOWED_GROUPS=/xelerait-engineering` requires the group mapper on `tch-gate`.

Run under systemd; restart after env changes.

### D.2 Nginx

Site: `/etc/nginx/sites-available/tch-https`.

1. Remove `auth_basic` / `auth_basic_user_file` on TCH, `/backend/`, `/revenue-assurance/` (avoids double login).
2. Add:

```nginx
location /oauth2/ {
    proxy_pass http://127.0.0.1:4180;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Uri $request_uri;
    proxy_set_header X-Forwarded-Proto $scheme;
}

location = /oauth2/auth {
    internal;
    proxy_pass http://127.0.0.1:4180;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Uri $request_uri;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Content-Length "";
    proxy_pass_request_body off;
}

# On TCH, /backend/, /revenue-assurance/ locations:
#   auth_request /oauth2/auth;
#   error_page 401 = /oauth2/sign_in;
```

```bash
sudo nginx -t && sudo systemctl reload nginx
```

## 7. Phase E — Test plan

| # | Test | Expected |
|---|---|---|
| 1 | Discovery | `curl -fsS https://auth.xelerait.ai/realms/tch/.well-known/openid-configuration` → issuer matches env |
| 2 | Open site from allowlisted IP | Redirect to Keycloak, then Google |
| 3 | Sign in with `@xelerait.com` in group | Land on TCH |
| 4 | Sign in with personal Gmail | Denied (consent / domain / proxy) |
| 5 | `@xelerait.com` not in group | Denied by `ALLOWED_GROUPS` |
| 6 | Wrong Google password | Stays on Google |
| 7 | Second engineer, own Google account | Separate session / own audit event |
| 8 | Keycloak Events | Login + IdP login recorded |
| 9 | Old Basic-auth popup | Must not appear |
| 10 | App processes | No rebuild required |

## 8. Secrets inventory (where each lives)

| Secret | Location | Not allowed on |
|---|---|---|
| Google OAuth client secret | Keycloak IdP config only | App VM, git, TCH build |
| `tch-gate` client secret | `/etc/oauth2-proxy/oauth2-proxy.env` | Browser, TCH `VITE_*` |
| Cookie secret | same proxy env | git |
| Keycloak master admin password | Keycloak host / password manager | App env |
| Engineer Google passwords | Google Account | Anywhere in XelerAIT infra |

Rotate Google secret and `tch-gate` secret if either is pasted into chat.

## 9. Rollback

1. Nginx: remove `auth_request`; restore `auth_basic` if needed; `nginx -t && reload`.
2. Stop `oauth2-proxy` systemd unit.
3. Leave Keycloak IdP disabled (`google` IdP → Enabled off) if you must stop Google login without touching Nginx.
4. Firewall rules: reverse only the rules Siba added for this change.

## 10. What this does not give you

- Per-action audit inside TCH (“opened claim X”) — Keycloak only audits **login**. App-level audit needs identity forwarded later.
- Hospital personas / permission matrix — still `hospital-<slug>` + org DB later.
- In-app bearer-token authorization — still `docs/internal-realm-engineering-team.md` when pilot needs it.

## 11. Suggested work order (checklist)

| Step | Owner | Depends on |
|---|---|---|
| A1–A6 HTTPS + DNS + firewall | Siba | Running KC VM |
| B Google OAuth client | Adarsh / Workspace admin | Final `auth.` hostname |
| C2–C4 Realm, group, `tch-gate` | Adarsh | SSH to KC VM |
| C5–C6 Google IdP + users | Adarsh | B + public redirect URI |
| D Proxy + Nginx | Adarsh or Siba | A + C + app VM access |
| E Tests | Adarsh + 1 other engineer | D |

Do **not** run the in-app OIDC code change in parallel with this front-door cut. Finish Google SSO at the edge first.
