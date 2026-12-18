# Action plan: engineering team login through Keycloak (local password)

**Audience:** whoever stands up Keycloak and whoever edits the app VM  
**Scope:** each XelerAIT engineer signs in with their own Keycloak username and password before the app loads.  
**Preferred path now:** Google Sign-In instead of local passwords — use `docs/engineering-team-google-sso-action-plan.md`.  
**App code:** unchanged. TCH, Revenue Assurance, and Enterprise Agent do not need a Keycloak client for this.

This replaces the shared Nginx Basic-auth popup on `https://tch.xelerait.ai`. That popup is one gate for the whole site. It is not a separate account per person.

A small proxy (`oauth2-proxy`) sits in Nginx. If the browser has no Keycloak session, Nginx redirects that person to realm `tch`. Keycloak checks **their** password. Only members of the group `xelerait-engineering` are sent through to the app.

The in-app login (bearer tokens inside TCH and the APIs) is a later change. It is written up in `docs/internal-realm-engineering-team.md`. Do not do both at once.

The old Keycloak VM `xel-openbao-keycloak-dev` is terminated. Stand up a new Keycloak. Do not reuse its admin password or client secrets.

## 1. What “done” means

- Realm `tch` exists, with group `xelerait-engineering`.
- Each engineer has their own Keycloak user and their own password.
- Opening `https://tch.xelerait.ai` redirects to the Keycloak login page.
- A wrong password, or a user who is not in the group, does not reach the app.
- The Nginx `htpasswd` prompt is gone on these paths.
- No change was deployed to TCH, Revenue Assurance, or Enterprise Agent.

## 2. GCP access — Siba/Np

Siba is the platform admin for project `xel-dev-platform`. Firewall, IAM, DNS, and a new VM are his steps. The proxy process needs no GCP role and no service-account key. `xel-app-recovery@xel-dev-platform.iam.gserviceaccount.com` stays as it is.

Send him this list. He should record the timestamp, the rule he changed, and how to roll it back.

1. **Let you onto the app VM,** if you are installing the proxy. On project `xel-dev-platform`, grant your Google account `roles/iap.tunnelResourceAccessor`, `roles/compute.osLogin` (or `roles/compute.osAdminLogin` if you need sudo), and `roles/compute.viewer`. Then confirm:

   ```bash
   gcloud compute ssh xel-ch-demo-app-v2 --project=xel-dev-platform --zone=us-central1-b --tunnel-through-iap
   ```

   If Siba would rather install the proxy himself, skip this grant. Do not hand out `roles/owner` or `roles/editor`.

2. **Pick the Keycloak host.** `xel-openbao-keycloak-dev` stays terminated. The recovery plan also said not to add another application VM. A separate Keycloak VM still has to be agreed with Siba. Do not publish port 8080.

3. **DNS.** Add `auth.xelerait.ai` (or the name he chooses) in the same zone as `tch.xelerait.ai`. Point it at the Keycloak HTTPS address. Set that name as `KC_HOSTNAME` before Keycloak's first start.

4. **Allow engineer browsers to the app.** Find the existing ingress rule that already allows `49.37.163.54/32` (Siba) and `49.207.250.223/32` (NP) to `35.193.110.6:443`. Add each other engineer as their own `/32` on that rule. Do not open `0.0.0.0/0`.

   ```bash
   gcloud compute firewall-rules list --project=xel-dev-platform --filter="allowed[].IPProtocol:tcp AND allowed[].ports:443"
   ```

   Repeat the same addresses in `/etc/nftables.conf` and in the Nginx allowlist on `xel-ch-demo-app-v2`. All three lists have to match. Leave the IAP SSH range (`35.235.240.0/20` to port 22) in place.

5. **Allow Keycloak on 443 only.**
   - From the app VM `10.128.15.225` to the Keycloak host, TCP 443 (the proxy calls the token and JWKS URLs).
   - From those same engineer `/32`s to the Keycloak host, TCP 443 (the browser loads the login page).
   - No rule for TCP 8080, and no public address on `oauth2-proxy`.

6. **Hand back** the Keycloak hostname, confirmation that your SSH works, and the engineer IPs he added. He does not need the Keycloak admin password or the `tch-gate` client secret.

## 3. Keycloak

1. Pick one HTTPS name before the first start, for example `https://auth.xelerait.ai`, and set it as `KC_HOSTNAME`. Do not publish port 8080 on the internet.
2. Start Keycloak from this pack (`docker/`, see `docs/keycloak-setup.md`). Its database password and master admin password stay on the Keycloak host.
3. Create realm `tch`. Leave self-registration off. Set SSL mode to `external`.
4. Create group `xelerait-engineering`.
5. Create a confidential client, suggested id `tch-gate`:
   - Standard flow on. Direct access grants (password grant) off.
   - Valid redirect URI: `https://tch.xelerait.ai/oauth2/callback`
   - Web origins: `https://tch.xelerait.ai`
   - Copy the client secret from Clients → `tch-gate` → Credentials. It goes only in the proxy env on the app VM.
6. Add a group membership mapper on that client so the token contains the claim `groups`, with the full path. The value the proxy expects is `/xelerait-engineering`.
7. From the app VM, confirm the issuer:

   ```bash
   curl -fsS https://auth.xelerait.ai/realms/tch/.well-known/openid-configuration
   ```

   `issuer` in that JSON must match `OAUTH2_PROXY_OIDC_ISSUER_URL` below.

### One account per engineer

Create each person in the Admin Console: realm `tch` → Users → Add user. Set username and email, enable the user, then Credentials → set a temporary password with “temporary” on, so Keycloak forces a new password at first login. Join the user to `xelerait-engineering`.

`employee_admin` is not the right tool for this group. It only assigns the hospital personas in `personas.json` (`doctor`, `nurse`, and the rest).

Share the temporary password with that person over a direct message. Do not put a list of passwords in git, in this doc, or in the app env files.

## 4. App VM (`xel-ch-demo-app-v2`)

Install `oauth2-proxy` and run it on localhost only (`127.0.0.1:4180`). It does not need a public port.

Generate a cookie secret once and store it next to the client secret:

```bash
openssl rand -base64 32 | tr -- '+/' '-_'
```

`/etc/oauth2-proxy/oauth2-proxy.env` (mode `600`, root-owned):

```ini
OAUTH2_PROXY_PROVIDER=keycloak-oidc
OAUTH2_PROXY_OIDC_ISSUER_URL=https://auth.xelerait.ai/realms/tch
OAUTH2_PROXY_CLIENT_ID=tch-gate
OAUTH2_PROXY_CLIENT_SECRET=<client secret from tch-gate>
OAUTH2_PROXY_COOKIE_SECRET=<output of the openssl command>
OAUTH2_PROXY_REDIRECT_URL=https://tch.xelerait.ai/oauth2/callback
OAUTH2_PROXY_EMAIL_DOMAINS=*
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

Replace `auth.xelerait.ai` with the hostname Siba chose in section 2. Restart the proxy after any change. Do not put `KEYCLOAK_ADMIN_PASSWORD` or engineer passwords in this file.

Run it under systemd so it comes back on reboot. `OAUTH2_PROXY_UPSTREAMS=static://202` means the proxy only answers “is this session allowed?”. Nginx still serves TCH and still proxies the APIs.

## 5. Nginx

Site file: `/etc/nginx/sites-available/tch-https`.

Remove `auth_basic` and `auth_basic_user_file` (`/etc/nginx/.htpasswd-tch`) from the locations the engineering team uses. Leaving both on asks for the shared password and then for the Keycloak password.

Send those locations through the proxy instead:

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

# On the TCH, /backend/, and /revenue-assurance/ locations:
#   auth_request /oauth2/auth;
#   error_page 401 = /oauth2/sign_in;
```

Then:

```bash
sudo nginx -t && sudo systemctl reload nginx
```

The IP allowlist (GCP firewall, nftables, and Nginx) is separate. A Keycloak account does not open the site for an address that is still blocked. Add each engineer’s IP, or put the team on VPN or IAP.

## 6. Prove it

- Engineer A signs in with their own username and password and reaches the app.
- Engineer B uses a different username and password and reaches the app.
- A wrong password stays on the Keycloak page.
- A user who is not in `xelerait-engineering` gets no app.
- The old shared `htpasswd` prompt does not appear.
- TCH and the API processes were not rebuilt for this.

## 7. What this does not do

The app still cannot tell engineers apart. Nginx has already checked the session before the request reaches TCH or the APIs. A client that can reach those processes without Nginx is not checked.

Hospital pilot and production still need the app itself to validate the token (issuer `hospital-<slug>`, group `persona-*`, then the org-database permission matrix). That work is `docs/internal-realm-engineering-team.md`. This proxy can stay as an outer gate or come off once the app checks tokens.
