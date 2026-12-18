#!/usr/bin/env bash
# Create / update internal realm "tch" for the XelerAIT engineering team:
# group, tch-gate client, optional Google IdP, users from CSV.
# Idempotent. Run on the Keycloak host (or any host that can reach KC_URL).
#
# Required env:
#   KC_URL              e.g. http://127.0.0.1:8080
#   KC_ADMIN_USER
#   KC_ADMIN_PASSWORD
#
# Optional:
#   REALM               default tch
#   GROUP_NAME          default xelerait-engineering
#   CLIENT_ID           default tch-gate
#   APP_ORIGIN          default https://tch.xelerait.ai
#   LOGIN_THEME         default xelerait (ignored if theme JAR missing)
#   SSL_REQUIRED        default none  (set external once HTTPS is in front)
#   CSV                 path to engineering-team.csv
#   OAUTH_IDP_CLIENT_ID / OAUTH_IDP_CLIENT_SECRET  — if both set, create Google IdP
#   OAUTH_IDP_ALIAS     default google
#   KC_HOSTNAME_PUBLIC  e.g. https://auth.xelerait.ai — printed for Google redirect URI
#
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
: "${KC_URL:?set KC_URL}"
: "${KC_ADMIN_USER:?set KC_ADMIN_USER}"
: "${KC_ADMIN_PASSWORD:?set KC_ADMIN_PASSWORD}"

REALM="${REALM:-tch}"
GROUP_NAME="${GROUP_NAME:-xelerait-engineering}"
CLIENT_ID="${CLIENT_ID:-tch-gate}"
APP_ORIGIN="${APP_ORIGIN:-https://tch.xelerait.ai}"
LOGIN_THEME="${LOGIN_THEME:-xelerait}"
SSL_REQUIRED="${SSL_REQUIRED:-none}"
CSV="${CSV:-$ROOT/engineering-team.csv}"
OAUTH_IDP_ALIAS="${OAUTH_IDP_ALIAS:-google}"
KC_HOSTNAME_PUBLIC="${KC_HOSTNAME_PUBLIC:-}"

need() { command -v "$1" >/dev/null || { echo "missing: $1" >&2; exit 1; }; }
need curl
need jq

token() {
  curl -sf -X POST "${KC_URL}/realms/master/protocol/openid-connect/token" \
    -d "client_id=admin-cli" \
    -d "username=${KC_ADMIN_USER}" \
    -d "password=${KC_ADMIN_PASSWORD}" \
    -d "grant_type=password" | jq -r .access_token
}

AUTH=()
refresh_auth() {
  local t
  t="$(token)"
  AUTH=(-H "Authorization: Bearer ${t}" -H "Content-Type: application/json")
}

echo "==> Auth"
refresh_auth

echo "==> Realm ${REALM}"
if curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}" >/dev/null 2>&1; then
  echo "    exists — updating sslRequired / loginTheme / registration"
  curl -sf "${AUTH[@]}" -X PUT "${KC_URL}/admin/realms/${REALM}" \
    -d "$(curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}" | jq \
      --arg ssl "$SSL_REQUIRED" --arg theme "$LOGIN_THEME" \
      '.sslRequired=$ssl | .loginTheme=$theme | .registrationAllowed=false | .editUsernameAllowed=false | .resetPasswordAllowed=true | .rememberMe=true | .loginWithEmailAllowed=true')" >/dev/null
else
  curl -sf "${AUTH[@]}" -X POST "${KC_URL}/admin/realms" \
    -d "$(jq -n --arg r "$REALM" --arg ssl "$SSL_REQUIRED" --arg theme "$LOGIN_THEME" \
      '{realm:$r, enabled:true, sslRequired:$ssl, loginTheme:$theme, registrationAllowed:false, editUsernameAllowed:false, resetPasswordAllowed:true, rememberMe:true, loginWithEmailAllowed:true, displayName:"XelerAIT"}')" >/dev/null
  echo "    created"
fi

echo "==> Events (login audit)"
refresh_auth
curl -sf "${AUTH[@]}" -X PUT "${KC_URL}/admin/realms/${REALM}/events/config" \
  -d '{"eventsEnabled":true,"eventsListeners":["jboss-logging"],"enabledEventTypes":["LOGIN","LOGIN_ERROR","LOGOUT","CODE_TO_TOKEN","REFRESH_TOKEN","IDENTITY_PROVIDER_LOGIN","IDENTITY_PROVIDER_FIRST_LOGIN","IDENTITY_PROVIDER_POST_LOGIN"],"adminEventsEnabled":true,"adminEventsDetailsEnabled":true}' >/dev/null
echo "    enabled"

echo "==> Group ${GROUP_NAME}"
refresh_auth
GID="$(curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}/groups?search=${GROUP_NAME}&exact=true" \
  | jq -r --arg n "$GROUP_NAME" '.[] | select(.name==$n) | .id' | head -n1)"
if [[ -z "$GID" || "$GID" == "null" ]]; then
  curl -sf "${AUTH[@]}" -X POST "${KC_URL}/admin/realms/${REALM}/groups" \
    -d "$(jq -n --arg n "$GROUP_NAME" '{name:$n}')" >/dev/null
  GID="$(curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}/groups?search=${GROUP_NAME}&exact=true" \
    | jq -r --arg n "$GROUP_NAME" '.[] | select(.name==$n) | .id' | head -n1)"
  echo "    created ${GID}"
else
  echo "    exists ${GID}"
fi

echo "==> Client ${CLIENT_ID}"
refresh_auth
CID="$(curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}/clients?clientId=${CLIENT_ID}" | jq -r '.[0].id // empty')"
REDIRECT="${APP_ORIGIN}/oauth2/callback"
CLIENT_BODY="$(jq -n --arg cid "$CLIENT_ID" --arg origin "$APP_ORIGIN" --arg redirect "$REDIRECT" \
  '{
    clientId: $cid,
    name: $cid,
    enabled: true,
    publicClient: false,
    secret: null,
    protocol: "openid-connect",
    standardFlowEnabled: true,
    directAccessGrantsEnabled: false,
    serviceAccountsEnabled: false,
    redirectUris: [$redirect],
    webOrigins: [$origin],
    rootUrl: $origin,
    baseUrl: $origin,
    attributes: { "pkce.code.challenge.method": "S256" }
  }')"

if [[ -z "$CID" ]]; then
  curl -sf "${AUTH[@]}" -X POST "${KC_URL}/admin/realms/${REALM}/clients" -d "$CLIENT_BODY" >/dev/null
  CID="$(curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}/clients?clientId=${CLIENT_ID}" | jq -r '.[0].id')"
  echo "    created ${CID}"
else
  # Keep existing secret; merge redirect/origins
  EXISTING="$(curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}/clients/${CID}")"
  curl -sf "${AUTH[@]}" -X PUT "${KC_URL}/admin/realms/${REALM}/clients/${CID}" \
    -d "$(echo "$EXISTING" | jq --argjson body "$CLIENT_BODY" '
      .standardFlowEnabled=$body.standardFlowEnabled
      | .directAccessGrantsEnabled=$body.directAccessGrantsEnabled
      | .publicClient=$body.publicClient
      | .redirectUris=$body.redirectUris
      | .webOrigins=$body.webOrigins
      | .rootUrl=$body.rootUrl
      | .baseUrl=$body.baseUrl
      | .attributes = ((.attributes // {}) + $body.attributes)
    ')" >/dev/null
  echo "    updated ${CID}"
fi

echo "==> Group membership mapper on ${CLIENT_ID}"
refresh_auth
MAPPERS="$(curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}/clients/${CID}/protocol-mappers/models")"
if echo "$MAPPERS" | jq -e '.[] | select(.name=="groups")' >/dev/null; then
  echo "    groups mapper exists"
else
  curl -sf "${AUTH[@]}" -X POST "${KC_URL}/admin/realms/${REALM}/clients/${CID}/protocol-mappers/models" \
    -d '{
      "name": "groups",
      "protocol": "openid-connect",
      "protocolMapper": "oidc-group-membership-mapper",
      "consentRequired": false,
      "config": {
        "full.path": "true",
        "id.token.claim": "true",
        "access.token.claim": "true",
        "claim.name": "groups",
        "userinfo.token.claim": "true"
      }
    }' >/dev/null
  echo "    created"
fi

SECRET="$(curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}/clients/${CID}/client-secret" | jq -r .value)"
echo "    tch-gate client secret (store offline for oauth2-proxy): ${SECRET}"

if [[ -n "${OAUTH_IDP_CLIENT_ID:-}" && -n "${OAUTH_IDP_CLIENT_SECRET:-}" ]]; then
  echo "==> Identity provider ${OAUTH_IDP_ALIAS}"
  refresh_auth
  if curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}/identity-provider/instances/${OAUTH_IDP_ALIAS}" >/dev/null 2>&1; then
    echo "    exists — leaving as-is (delete in Admin Console to recreate)"
  else
    IMPORT="$(curl -sf "${AUTH[@]}" -X POST "${KC_URL}/admin/realms/${REALM}/identity-provider/import-config" \
      -d "providerId=oidc&fromUrl=https://accounts.google.com/.well-known/openid-configuration")"
    BODY="$(echo "$IMPORT" | jq --arg alias "$OAUTH_IDP_ALIAS" --arg cid "$OAUTH_IDP_CLIENT_ID" --arg secret "$OAUTH_IDP_CLIENT_SECRET" \
      '{
        alias: $alias,
        displayName: "Google",
        providerId: "oidc",
        enabled: true,
        trustEmail: true,
        storeToken: false,
        firstBrokerLoginFlowAlias: "first broker login",
        config: (. + {
          clientId: $cid,
          clientSecret: $secret,
          syncMode: "IMPORT",
          defaultScope: "openid email profile"
        })
      }')"
    curl -sf "${AUTH[@]}" -X POST "${KC_URL}/admin/realms/${REALM}/identity-provider/instances" -d "$BODY" >/dev/null
    echo "    created"
  fi
else
  echo "==> Identity provider google — skipped (set OAUTH_IDP_CLIENT_ID + OAUTH_IDP_CLIENT_SECRET later)"
fi

if [[ -f "$CSV" ]]; then
  echo "==> Users from ${CSV}"
  refresh_auth
  # skip header
  tail -n +2 "$CSV" | while IFS= read -r line || [[ -n "$line" ]]; do
    [[ -z "${line// }" ]] && continue
    email="$(echo "$line" | cut -d, -f1 | tr -d '[:space:]')"
    first="$(echo "$line" | cut -d, -f2 | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
    last="$(echo "$line" | cut -d, -f3 | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
    [[ -z "$email" || "$email" == "email" ]] && continue
    username="${email%%@*}"

    EXISTING="$(curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}/users?email=${email}&exact=true" | jq -r '.[0].id // empty')"
    if [[ -z "$EXISTING" ]]; then
      LOC="$(curl -sS -D - -o /dev/null "${AUTH[@]}" -X POST "${KC_URL}/admin/realms/${REALM}/users" \
        -d "$(jq -n --arg u "$username" --arg e "$email" --arg f "$first" --arg l "$last" \
          '{username:$u, email:$e, firstName:$f, lastName:$l, enabled:true, emailVerified:true}')" \
        | awk -F'/users/' 'BEGIN{IGNORECASE=1} /^Location:/ {print $2}' | tr -d '\r')"
      EXISTING="$(echo "$LOC" | tr -d '[:space:]')"
      if [[ -z "$EXISTING" ]]; then
        # 409 or no Location — look up again
        EXISTING="$(curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}/users?username=${username}&exact=true" | jq -r '.[0].id // empty')"
      fi
      echo "    created ${username} (${EXISTING})"
    else
      curl -sf "${AUTH[@]}" -X PUT "${KC_URL}/admin/realms/${REALM}/users/${EXISTING}" \
        -d "$(curl -sf "${AUTH[@]}" "${KC_URL}/admin/realms/${REALM}/users/${EXISTING}" | jq \
          --arg e "$email" --arg f "$first" --arg l "$last" \
          '.email=$e | .firstName=$f | .lastName=$l | .enabled=true | .emailVerified=true')" >/dev/null
      echo "    updated ${username} (${EXISTING})"
    fi

    # join group (idempotent)
    curl -sf "${AUTH[@]}" -X PUT "${KC_URL}/admin/realms/${REALM}/users/${EXISTING}/groups/${GID}" >/dev/null
  done
else
  echo "==> Users — skipped (CSV not found: ${CSV})"
  echo "    Copy engineering-team.csv next to the pack root, or set CSV=..."
fi

echo
echo "==> Done (Keycloak side)"
echo "    Realm:   ${REALM}"
echo "    Group:   /${GROUP_NAME}"
echo "    Client:  ${CLIENT_ID}"
echo "    Issuer:  ${KC_URL}/realms/${REALM}"
if [[ -n "$KC_HOSTNAME_PUBLIC" ]]; then
  echo "    Google redirect URI to register:"
  echo "      ${KC_HOSTNAME_PUBLIC%/}/realms/${REALM}/broker/${OAUTH_IDP_ALIAS}/endpoint"
fi
echo "    Next (later): Google OAuth client, HTTPS hostname, oauth2-proxy on app VM"
echo "    See docs/engineering-team-google-sso-action-plan.md"
