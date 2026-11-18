# Keycloak providers

`xelerait-keycloak-theme-26.jar` — XelerAIT login theme (Keycloakify).

Theme name in Admin Console: **`xelerait`**

Rebuild from source:

```bash
cd ../theme   # from docker/, or keycloak/theme from package root
npm ci
npm run build-keycloak-theme
cp dist_keycloak/xelerait-keycloak-theme-26.jar ../docker/providers/
```

Then recreate Keycloak so it picks up providers:

```bash
cd ../docker
docker compose up -d --force-recreate keycloak
```

Admin Console → realm → Themes → Login theme = **xelerait**.
