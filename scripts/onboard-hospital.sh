#!/usr/bin/env bash
# Create/update one hospital realm: clients + persona groups + theme + logo attr.
# Personas are identical every run (from hospital-onboarding/personas.json).
# Permissions matrix is NOT created here — that lives in org DB (see sync script).
set -euo pipefail

ENV_FILE="${1:?usage: $0 path/to/hospital.env}"
# shellcheck disable=SC1090
set -a && source "$ENV_FILE" && set +a

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PERSONAS_FILE="$ROOT/hospital-onboarding/personas.json"

: "${KC_URL:?}"
: "${KC_ADMIN_USER:?}"
: "${KC_ADMIN_PASSWORD:?}"
: "${HOSPITAL_SLUG:?}"
: "${HOSPITAL_DISPLAY_NAME:?}"

REALM="hospital-${HOSPITAL_SLUG}"
LOGIN_THEME="${LOGIN_THEME:-xelerait}"
RACC_CLIENT_ID="${RACC_CLIENT_ID:-racc}"
POD_CLIENT_ID="${POD_CLIENT_ID:-pod}"
POD_ENABLED="${POD_ENABLED:-false}"

need() { command -v "$1" >/dev/null || { echo "need $1 on PATH" >&2; exit 1; }; }
need curl
need jq

echo "==> Admin token"
TOKEN="$(curl -sf -X POST "${KC_URL}/realms/master/protocol/openid-connect/token" \
  -d "client_id=admin-cli" \
  -d "username=${KC_ADMIN_USER}" \
  -d "password=${KC_ADMIN_PASSWORD}" \
  -d "grant_type=password" | jq -r .access_token)"
[[ "$TOKEN" != "null" && -n "$TOKEN" ]] || { echo "failed to get admin token" >&2; exit 1; }

auth=(-H "Authorization: Bearer ${TOKEN}" -H "Content-Type: application/json")

echo "==> Realm ${REALM}"
if curl -sf "${auth[@]}" "${KC_URL}/admin/realms/${REALM}" >/dev/null 2>&1; then
  echo "    exists — updating displayName / theme / logo"
  curl -sf "${auth[@]}" "${KC_URL}/admin/realms/${REALM}" > /tmp/realm.json
  SSL_REQUIRED="${SSL_REQUIRED:-none}"
  jq --arg dn "$HOSPITAL_DISPLAY_NAME" --arg theme "$LOGIN_THEME" --arg logo "${LOGIN_LOGO_URL:-}" --arg ssl "$SSL_REQUIRED" '
    .displayName = $dn
    | .loginTheme = $theme
    | .sslRequired = $ssl
    | .attributes = (.attributes // {})
    | if $logo != "" then .attributes.loginLogoUrl = $logo else . end
  ' /tmp/realm.json > /tmp/realm2.json
  curl -sf -X PUT "${auth[@]}" "${KC_URL}/admin/realms/${REALM}" -d @/tmp/realm2.json
else
  echo "    creating"
  # sslRequired=none for HTTP-dev VMs (KC_HTTP_ENABLED). Use external/all in prod HTTPS.
  SSL_REQUIRED="${SSL_REQUIRED:-none}"
  jq -n \
    --arg realm "$REALM" \
    --arg dn "$HOSPITAL_DISPLAY_NAME" \
    --arg theme "$LOGIN_THEME" \
    --arg logo "${LOGIN_LOGO_URL:-}" \
    --arg ssl "$SSL_REQUIRED" \
    '{
      realm: $realm,
      displayName: $dn,
      enabled: true,
      sslRequired: $ssl,
      registrationAllowed: false,
      loginTheme: $theme,
      attributes: (if $logo != "" then {loginLogoUrl: $logo} else {} end)
    }' | curl -sf -X POST "${auth[@]}" "${KC_URL}/admin/realms" -d @-
fi

upsert_client() {
  local cid="$1" root="$2" redirects="$3" origins="$4" enabled="$5"
  local list uuid
  list="$(curl -sf "${auth[@]}" "${KC_URL}/admin/realms/${REALM}/clients?clientId=${cid}")"
  uuid="$(echo "$list" | jq -r '.[0].id // empty')"
  local body
  body="$(jq -n \
    --arg cid "$cid" \
    --arg root "$root" \
    --argjson enabled "$enabled" \
    --arg redirects "$redirects" \
    --arg origins "$origins" \
    '{
      clientId: $cid,
      name: $cid,
      enabled: $enabled,
      publicClient: true,
      standardFlowEnabled: true,
      directAccessGrantsEnabled: false,
      rootUrl: $root,
      redirectUris: ($redirects | split(" ")),
      webOrigins: ($origins | split(" ")),
      attributes: { "pkce.code.challenge.method": "S256" }
    }')"
  if [[ -n "$uuid" ]]; then
    echo "    client ${cid} — update" >&2
    curl -sf -X PUT "${auth[@]}" "${KC_URL}/admin/realms/${REALM}/clients/${uuid}" -d "$body" >/dev/null
  else
    echo "    client ${cid} — create" >&2
    curl -sf -X POST "${auth[@]}" "${KC_URL}/admin/realms/${REALM}/clients" -d "$body" >/dev/null
  fi
  # refresh uuid
  uuid="$(curl -sf "${auth[@]}" "${KC_URL}/admin/realms/${REALM}/clients?clientId=${cid}" | jq -r '.[0].id')"
  echo "$uuid"
}

ensure_group_mapper() {
  local client_uuid="$1" client_id="$2"
  local mappers
  mappers="$(curl -sf "${auth[@]}" \
    "${KC_URL}/admin/realms/${REALM}/clients/${client_uuid}/protocol-mappers/models")"
  if echo "$mappers" | jq -e '.[] | select(.name=="persona-groups")' >/dev/null 2>&1; then
    echo "    mapper persona-groups on ${client_id} exists"
    return
  fi
  echo "    mapper persona-groups on ${client_id} create"
  jq -n '{
    name: "persona-groups",
    protocol: "openid-connect",
    protocolMapper: "oidc-group-membership-mapper",
    consentRequired: false,
    config: {
      "full.path": "false",
      "id.token.claim": "true",
      "access.token.claim": "true",
      "claim.name": "groups",
      "userinfo.token.claim": "true"
    }
  }' | curl -sf -X POST "${auth[@]}" \
    "${KC_URL}/admin/realms/${REALM}/clients/${client_uuid}/protocol-mappers/models" -d @- >/dev/null
}

echo "==> Clients"
RACC_UUID="$(upsert_client "$RACC_CLIENT_ID" \
  "${RACC_ROOT_URL:-}" \
  "${RACC_REDIRECT_URIS:-*}" \
  "${RACC_WEB_ORIGINS:-+}" \
  true)"

if [[ "$POD_ENABLED" == "true" ]]; then
  POD_UUID="$(upsert_client "$POD_CLIENT_ID" \
    "${POD_ROOT_URL:-}" \
    "${POD_REDIRECT_URIS:-*}" \
    "${POD_WEB_ORIGINS:-+}" \
    true)"
else
  POD_UUID="$(upsert_client "$POD_CLIENT_ID" \
    "${POD_ROOT_URL:-}" \
    "${POD_REDIRECT_URIS:-*}" \
    "${POD_WEB_ORIGINS:-+}" \
    false)"
fi

echo "==> Group membership mappers (groups claim on racc + pod)"
ensure_group_mapper "$RACC_UUID" "$RACC_CLIENT_ID"
ensure_group_mapper "$POD_UUID" "$POD_CLIENT_ID"

echo "==> Persona groups (same pack every hospital; one membership for racc + pod)"
jq -c '.personas[]' "$PERSONAS_FILE" | while read -r row; do
  key="$(echo "$row" | jq -r .key)"
  label="$(echo "$row" | jq -r .label)"
  gname="persona-${key}"
  found="$(curl -sf "${auth[@]}" \
    "${KC_URL}/admin/realms/${REALM}/groups?search=${gname}&exact=true" \
    | jq -r --arg n "$gname" '[.[] | select(.name==$n)][0].id // empty')"
  if [[ -n "$found" ]]; then
    echo "    group ${gname} exists"
  else
    echo "    group ${gname} create"
    jq -n --arg name "$gname" --arg desc "$label" \
      '{name: $name, attributes: {label: [$desc]}}' \
      | curl -sf -X POST "${auth[@]}" \
        "${KC_URL}/admin/realms/${REALM}/groups" -d @- >/dev/null
  fi
done

echo "==> Migrate legacy persona-* client roles on ${RACC_CLIENT_ID} → groups (if any)"
USERS="$(curl -sf "${auth[@]}" "${KC_URL}/admin/realms/${REALM}/users?max=500")"
LEGACY_ROLES="$(curl -sf "${auth[@]}" \
  "${KC_URL}/admin/realms/${REALM}/clients/${RACC_UUID}/roles" \
  | jq -r '[.[].name | select(startswith("persona-"))] | .[]' || true)"

if [[ -n "${LEGACY_ROLES:-}" ]]; then
  echo "$USERS" | jq -c '.[]' | while read -r u; do
    uid="$(echo "$u" | jq -r .id)"
    username="$(echo "$u" | jq -r .username)"
    roles="$(curl -sf "${auth[@]}" \
      "${KC_URL}/admin/realms/${REALM}/users/${uid}/role-mappings/clients/${RACC_UUID}" || echo '[]')"
    echo "$roles" | jq -r '.[].name | select(startswith("persona-"))' | while read -r role; do
      [[ -z "$role" ]] && continue
      gid="$(curl -sf "${auth[@]}" \
        "${KC_URL}/admin/realms/${REALM}/groups?search=${role}&exact=true" \
        | jq -r --arg n "$role" '[.[] | select(.name==$n)][0].id // empty')"
      if [[ -n "$gid" ]]; then
        echo "    migrate ${username} → group ${role}"
        curl -sf -X PUT "${auth[@]}" \
          "${KC_URL}/admin/realms/${REALM}/users/${uid}/groups/${gid}" >/dev/null || true
      fi
    done
  done

  echo "$LEGACY_ROLES" | while read -r role; do
    [[ -z "$role" ]] && continue
    echo "    delete legacy client role ${role}"
    curl -sf -X DELETE "${auth[@]}" \
      "${KC_URL}/admin/realms/${REALM}/clients/${RACC_UUID}/roles/${role}" >/dev/null || true
  done
else
  echo "    no legacy client roles"
fi

echo "==> Done. Realm=${REALM}"
echo "    Assign users to persona-* groups in Admin Console (or API)."
echo "    Run sync-kc-personas-to-orgdb.sh to mirror into org DB + seed matrix keys."
