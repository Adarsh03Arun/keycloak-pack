# Hospital onboarding template (hospital-agnostic)

Copy `hospital.env.example` → `hospital-<slug>.env`, fill values, run onboard + sync.
Do **not** commit real passwords or hospital-specific `.env` files.

## Model

| | Keycloak | Org DB |
|---|---|---|
| Personas (Doctor, Nurse, …) | **SoR** — realm groups `persona-*` | Mirror catalog + user.role_id |
| Permission matrix | — | **SoR** |
| User login identity | **SoR** (`sub`, realm) | `users.external_subject` |

Same persona pack for every hospital (`personas.json`). Assign a user to
`persona-doctor` **once**; it applies to RACC and POD.

Realm id is always `hospital-${HOSPITAL_SLUG}`.

## Steps

From the `keycloak/` package root:

1. Copy env:

```bash
cp hospital-onboarding/hospital.env.example hospital-<slug>.env
# edit HOSPITAL_*, URIs, KC_*, ORG_DB_*
```

2. Onboard Keycloak realm (clients + persona groups + theme + logo attr):

```bash
chmod +x scripts/onboard-hospital.sh scripts/sync-kc-personas-to-orgdb.sh
./scripts/onboard-hospital.sh ./hospital-<slug>.env
```

3. Hospital IT assigns users to groups `persona-doctor`, etc. in Admin Console
   (Groups → Members, or Users → Groups).

4. Sync to org DB (when DB is reachable):

```bash
./scripts/sync-kc-personas-to-orgdb.sh ./hospital-<slug>.env
```

5. Maintain matrix cells only in org DB (Full/View/Edit/Assigned/None per module).

Preview login: `http://<KC_HOST>:8080/realms/hospital-<slug>/account/`

## Notes

- Stock KC 26 has no Realm Attributes UI — `loginLogoUrl` is set by the onboard script via Admin API.
- Adjust SQL in `sync-kc-personas-to-orgdb.sh` if your `roles`/`users` column names differ.
- Re-run onboard to refresh clients/theme/logo/groups; re-run sync after persona assignment changes.
- Onboard migrates any legacy `persona-*` **client roles** on `racc` into groups, then removes those roles.
