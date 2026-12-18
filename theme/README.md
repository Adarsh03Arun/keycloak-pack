# XelerAIT Keycloak login theme

Branded Keycloak login UI for XelerAIT hospital identity, built with [Keycloakify](https://keycloakify.dev).

Theme name in Keycloak Admin: **`xelerait`**

## Preview locally

```bash
cd theme   # this folder
npm install
npm run dev
```

Opens a mocked `login.ftl` page (no Keycloak required), including a **Continue with Google** button for local UI preview. On a real Keycloak realm the same button appears when an IdP with alias `google` is enabled; `loginUrl` then comes from Keycloak.

Optional Storybook:

```bash
npm run storybook
```

## Build the JAR (Keycloak 26)

Requires Java + Maven on `PATH`.

```bash
npm run build-keycloak-theme
```

JAR output:

`dist_keycloak/xelerait-keycloak-theme-26.jar`

## Deploy

1. Copy the JAR into the compose providers folder:

   ```bash
   cp dist_keycloak/xelerait-keycloak-theme-26.jar ../docker/providers/
   ```

2. Ensure `docker/docker-compose.yml` mounts `./providers` to `/opt/keycloak/providers`.

3. Restart Keycloak:

   ```bash
   cd ../docker
   docker compose up -d --force-recreate keycloak
   ```

4. In Keycloak Admin → Realm settings → Themes:

   - Login theme: **xelerait**
   - Save

Hospital onboard script also sets `loginTheme=xelerait` on each hospital realm.

## What’s customized

- Official XelerAIT logo always shown
- Optional **hospital logo beside XelerAIT** (co-brand)
- Generic copy (no product/app names)
- English only (language switcher hidden)
- Site palette: navy `#0A1921`, teal CTA `#137077`, paper `#F8FAFB`, green accent `#6BC048`

### Per-hospital logo (with XelerAIT)

Same theme on every hospital realm. Prefer setting via onboard env `LOGIN_LOGO_URL`
(Admin API attribute `loginLogoUrl` — stock KC 26 has no Realm Attributes UI).

Login shows: `[hospital logo] | [XelerAIT logo]`
