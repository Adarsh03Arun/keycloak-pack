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

3. Add employees and assign personas — either in the Admin Console
   (Groups → Members, or Users → Groups) or with the `employee_admin` CLI,
   which calls the Keycloak Admin REST API:

```bash
pip install -r employee_admin/requirements.txt

# one employee (--temp-password prints a one-time password; --invite emails a set-password link)
python -m employee_admin --env ./hospital-<slug>.env add \
  --username dr.rao --email ravi.rao@hospital.example \
  --first-name Ravi --last-name Rao --persona doctor --temp-password

# many employees from CSV (see employee_admin/employees.example.csv; personas separated by ;)
python -m employee_admin --env ./hospital-<slug>.env bulk employees.csv --dry-run
python -m employee_admin --env ./hospital-<slug>.env bulk employees.csv --invite

# change / inspect
python -m employee_admin --env ./hospital-<slug>.env set-persona dr.rao doctor
python -m employee_admin --env ./hospital-<slug>.env remove-persona dr.rao nurse
python -m employee_admin --env ./hospital-<slug>.env disable dr.rao
python -m employee_admin --env ./hospital-<slug>.env show dr.rao
python -m employee_admin personas
```

   Re-running `add`/`bulk` is safe: existing users are reused, personas are
   added, and their credentials are left alone. Auth uses `KC_CLIENT_ID` +
   `KC_CLIENT_SECRET` (realm service account) when set, otherwise the master
   `KC_ADMIN_*` credentials. Tests: `python -m pytest employee_admin/tests -q`.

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
