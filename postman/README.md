# Testing the Keycloak employee APIs

These are the Keycloak Admin REST APIs that `employee_admin` uses to add hospital staff and map them to personas. Each hospital is its own realm (`hospital-<slug>`), and a persona is a realm group named `persona-<key>` (for example `persona-doctor`).

The calls authenticate as a **realm service account** (`employee-admin`). It can manage users in its own hospital realm only. It cannot touch other hospitals or the master realm.

## What you need

- [Postman](https://www.postman.com/downloads/) (desktop app or web)
- The `employee-admin` client secret, shared with you separately (never commit it)

## Run it

1. In Postman, go to **Import** and choose `keycloak-employee-apis.postman_collection.json`.
2. Open the collection, go to **Variables**, paste the secret into `client_secret`, and save.
3. Run the requests **01 → 13** in order, or click **Run collection** to run them all and see pass/fail.

Each request has tests attached. Request 01 saves the access token, 03/04 save the new user's id, and 06 saves the persona group id, so later requests work without copy-pasting.

| # | API | What it proves |
|---|-----|----------------|
| 01 | `POST /realms/{realm}/protocol/openid-connect/token` | Service account can log in |
| 02 | `GET /admin/realms/{realm}/groups?search=persona-` | Persona groups exist in the realm |
| 03 | `POST /admin/realms/{realm}/users` | Create an employee (201; 409 if it already exists) |
| 04 | `GET /admin/realms/{realm}/users?username=…&exact=true` | Look up the employee |
| 05 | `PUT /admin/realms/{realm}/users/{id}/reset-password` | Set a temporary password (changed at first login) |
| 06 | `GET /admin/realms/{realm}/groups?search=persona-{persona}&exact=true` | Resolve persona to group id |
| 07 | `PUT /admin/realms/{realm}/users/{id}/groups/{groupId}` | Map employee to persona |
| 08 | `GET /admin/realms/{realm}/users/{id}/groups` | Confirm the mapping |
| 09 / 10 | `PUT /admin/realms/{realm}/users/{id}` `{"enabled": false/true}` | Disable / re-enable access |
| 11 | `DELETE /admin/realms/{realm}/users/{id}/groups/{groupId}` | Remove persona |
| 12 | `GET /admin/realms/master/users` | **Should fail (401/403)**: no access outside the hospital realm |
| 13 | `DELETE /admin/realms/{realm}/users/{id}` | Cleanup |

To test another persona or user, change `persona` (any key from `hospital-onboarding/personas.json`), `username` and `email` in the collection variables.

To see the employee log in, skip request 13 and open `{{base_url}}/realms/{{realm}}/account`. Sign in with `username` / `temp_password`, and Keycloak asks for a new password.

## Without Postman (PowerShell)

```powershell
$KC = "http://8.234.120.188:8080"; $REALM = "hospital-qa"
$secret = Read-Host "employee-admin client secret"
$tok = (Invoke-RestMethod -Method Post "$KC/realms/$REALM/protocol/openid-connect/token" -Body @{
  grant_type = "client_credentials"; client_id = "employee-admin"; client_secret = $secret }).access_token
$H = @{ Authorization = "Bearer $tok" }

# create employee
$r = Invoke-WebRequest -Method Post "$KC/admin/realms/$REALM/users" -Headers $H -ContentType "application/json" `
  -Body '{"username":"dr.ps","email":"dr.ps@qa.example","firstName":"Dr","lastName":"PS","enabled":true}'
$uid = ($r.Headers.Location -split "/")[-1]

# map to persona-doctor
$gid = (Invoke-RestMethod "$KC/admin/realms/$REALM/groups?search=persona-doctor&exact=true" -Headers $H |
  Where-Object name -eq "persona-doctor").id
Invoke-RestMethod -Method Put "$KC/admin/realms/$REALM/users/$uid/groups/$gid" -Headers $H

# verify, then clean up
(Invoke-RestMethod "$KC/admin/realms/$REALM/users/$uid/groups" -Headers $H).name
Invoke-RestMethod -Method Delete "$KC/admin/realms/$REALM/users/$uid" -Headers $H
```

## Notes

- The test server uses plain HTTP on port 8080, which is fine for the throwaway `hospital-qa` realm only. Production realms must be behind HTTPS.
- The service-account token lasts a few minutes. If a request returns 401, re-run **01**.
- Rotate the client secret after testing (Keycloak Admin Console → `hospital-qa` → Clients → `employee-admin` → Credentials → Regenerate).
