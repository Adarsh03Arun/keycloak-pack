# Keycloak (hospital IAM pack)

Self-contained pack for Keycloak + Postgres, hospital realm onboarding, persona
groups, org-DB sync, and the XelerAIT login theme.

Branch: `feat/keycloak-pack` (contents at **repo root**).

## Layout

```
.
├── docker/                 # Keycloak + Postgres from scratch
│   ├── docker-compose.yml
│   ├── .env.example
│   ├── run.sh
│   ├── realm-export.json   # optional shared `tch` realm import
│   └── providers/          # theme JAR mounted into Keycloak
├── scripts/
│   ├── onboard-hospital.sh           # create/update hospital-${SLUG} realm
│   ├── sync-kc-personas-to-orgdb.sh  # KC groups → org DB
│   └── bootstrap_keycloak.sh         # optional shared `tch` / prompt-vault client
├── hospital-onboarding/    # hospital-agnostic template
│   ├── hospital.env.example
│   ├── personas.json
│   ├── DECISION.md
│   └── README.md
├── theme/                  # Keycloakify source (build → JAR)
└── docs/
    ├── keycloak-setup.md
    └── keycloak-ops-notes.md
```

## 1. Start Keycloak + Postgres from scratch

```bash
cd docker
cp .env.example .env
# set KEYCLOAK_ADMIN_PASSWORD and KEYCLOAK_DB_PASSWORD (must differ)
chmod +x run.sh
./run.sh
```

- Keycloak: `http://localhost:8080` (or `KEYCLOAK_HOSTNAME`)
- Admin: `KEYCLOAK_ADMIN_USER` / `KEYCLOAK_ADMIN_PASSWORD` (master realm)
- Postgres: loopback only (`127.0.0.1:5432` by default) — Keycloak owns this DB

## 2. Onboard a hospital (name-agnostic)

```bash
cp hospital-onboarding/hospital.env.example hospital-<slug>.env
# edit HOSPITAL_SLUG, display name, URIs, KC_*, ORG_DB_*

./scripts/onboard-hospital.sh ./hospital-<slug>.env
```

Creates realm `hospital-<slug>`, clients `racc` + `pod`, persona **groups**
`persona-*`, login theme `xelerait`, optional logo via `LOGIN_LOGO_URL`.

Assign users in Admin Console → Groups (once; covers RACC and POD).

## 3. Sync personas → org DB

```bash
./scripts/sync-kc-personas-to-orgdb.sh ./hospital-<slug>.env
```

Keycloak is SoR for persona membership; org DB is SoR for the permission matrix.

## 4. Theme

- Built JAR: `docker/providers/xelerait-keycloak-theme-26.jar`
- Source: `theme/` — see `theme/README.md` and `docker/providers/README.md`

## Docs

| Doc | What |
|---|---|
| `docs/keycloak-setup.md` | VM / Postgres / first-start notes |
| `docs/keycloak-ops-notes.md` | Ops quirks (theme, SSL, logo, personas) |
| `docs/racc-auth-sso-and-user-apis.md` | Glossary of params/flags; RACC auth + SSO checklist; Admin APIs to create users |
| `hospital-onboarding/DECISION.md` | Personas in KC groups; permissions in org DB |

## Not included on purpose

- Hospital-specific `.env` files (use the example template)
- Live passwords / VM IPs
- OpenBao / prompt-vault policies (separate pack)
