"""Thin client over the Keycloak Admin REST API for one hospital realm."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import requests

from employee_admin.config import PERSONA_GROUP_PREFIX, Settings

TIMEOUT_SECONDS = 30
INVITE_ACTIONS = ("UPDATE_PASSWORD", "VERIFY_EMAIL")


class KeycloakError(RuntimeError):
    pass


@dataclass
class Employee:
    username: str
    email: str
    first_name: str
    last_name: str
    personas: list[str] = field(default_factory=list)
    email_verified: bool = False


class KeycloakAdmin:
    def __init__(
        self,
        settings: Settings,
        session: requests.Session | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._http = session or requests.Session()
        self._http.verify = settings.verify
        self._clock = clock
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._group_ids: dict[str, str] = {}

    @property
    def realm(self) -> str:
        return self._settings.realm

    def _access_token(self) -> str:
        # master admin-cli tokens live ~60s, so long bulk runs must refresh.
        if self._token and self._clock() < self._token_expires_at:
            return self._token

        s = self._settings
        if s.uses_service_account:
            url = f"{s.kc_url}/realms/{s.realm}/protocol/openid-connect/token"
            data = {
                "grant_type": "client_credentials",
                "client_id": s.client_id,
                "client_secret": s.client_secret,
            }
        else:
            url = f"{s.kc_url}/realms/master/protocol/openid-connect/token"
            data = {
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": s.admin_user,
                "password": s.admin_password,
            }

        resp = self._http.post(url, data=data, timeout=TIMEOUT_SECONDS)
        if resp.status_code != 200:
            raise KeycloakError(f"token request failed ({resp.status_code}): {resp.text[:200]}")
        body = resp.json()
        self._token = body["access_token"]
        self._token_expires_at = self._clock() + max(int(body.get("expires_in", 60)) - 15, 5)
        return self._token

    def _request(
        self, method: str, path: str, *, expected: Iterable[int] = (200,), **kwargs
    ) -> requests.Response:
        url = f"{self._settings.kc_url}/admin/realms/{self.realm}{path}"
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        resp = self._http.request(method, url, headers=headers, timeout=TIMEOUT_SECONDS, **kwargs)
        if resp.status_code not in tuple(expected):
            raise KeycloakError(f"{method} {path} -> {resp.status_code}: {resp.text[:300]}")
        return resp

    # --- users -----------------------------------------------------------

    def find_user(self, username: str) -> dict | None:
        users = self._request(
            "GET", "/users", params={"username": username, "exact": "true"}
        ).json()
        return next((u for u in users if u.get("username") == username.lower()), None)

    def require_user(self, username: str) -> dict:
        user = self.find_user(username)
        if user is None:
            raise KeycloakError(f"user {username!r} not found in realm {self.realm}")
        return user

    def create_user(self, employee: Employee) -> tuple[str, bool]:
        """Create the user, or return the existing one. Returns (user_id, created)."""
        rep = {
            "username": employee.username,
            "email": employee.email,
            "firstName": employee.first_name,
            "lastName": employee.last_name,
            "enabled": True,
            "emailVerified": employee.email_verified,
        }
        resp = self._request("POST", "/users", json=rep, expected=(201, 409))
        if resp.status_code == 201:
            return resp.headers["Location"].rstrip("/").rsplit("/", 1)[-1], True

        existing = self.find_user(employee.username)
        if existing is None:
            # 409 without a matching username means the email is taken by another account.
            raise KeycloakError(
                f"{employee.username}: conflict creating user, email {employee.email} "
                f"may belong to another account ({resp.text[:200]})"
            )
        return existing["id"], False

    def set_enabled(self, user_id: str, enabled: bool) -> None:
        self._request("PUT", f"/users/{user_id}", json={"enabled": enabled}, expected=(204,))

    def set_temporary_password(self, user_id: str, password: str) -> None:
        self._request(
            "PUT",
            f"/users/{user_id}/reset-password",
            json={"type": "password", "value": password, "temporary": True},
            expected=(204,),
        )

    def send_invite(self, user_id: str, actions: Iterable[str] = INVITE_ACTIONS) -> None:
        """Email the user a link to set their password (needs realm SMTP configured)."""
        self._request(
            "PUT", f"/users/{user_id}/execute-actions-email", json=list(actions), expected=(204,)
        )

    # --- personas (realm groups persona-<key>) ---------------------------

    def persona_group_id(self, persona: str) -> str:
        name = PERSONA_GROUP_PREFIX + persona
        if name not in self._group_ids:
            groups = self._request(
                "GET", "/groups", params={"search": name, "exact": "true"}
            ).json()
            match = next((g for g in groups if g.get("name") == name), None)
            if match is None:
                raise KeycloakError(
                    f"group {name} not found in realm {self.realm}; run scripts/onboard-hospital.sh first"
                )
            self._group_ids[name] = match["id"]
        return self._group_ids[name]

    def user_personas(self, user_id: str) -> dict[str, str]:
        """persona key -> group id for the user's current persona-* groups."""
        groups = self._request("GET", f"/users/{user_id}/groups").json()
        return {
            g["name"][len(PERSONA_GROUP_PREFIX) :]: g["id"]
            for g in groups
            if g.get("name", "").startswith(PERSONA_GROUP_PREFIX)
        }

    def add_personas(self, user_id: str, personas: Iterable[str]) -> None:
        for persona in personas:
            group_id = self.persona_group_id(persona)
            self._request("PUT", f"/users/{user_id}/groups/{group_id}", expected=(204,))

    def remove_persona(self, user_id: str, persona: str) -> None:
        group_id = self.persona_group_id(persona)
        self._request("DELETE", f"/users/{user_id}/groups/{group_id}", expected=(204,))

    def set_personas(self, user_id: str, personas: Iterable[str]) -> None:
        """Make the user's persona-* groups exactly `personas`."""
        wanted = list(dict.fromkeys(personas))
        current = self.user_personas(user_id)
        for persona, group_id in current.items():
            if persona not in wanted:
                self._request("DELETE", f"/users/{user_id}/groups/{group_id}", expected=(204,))
        self.add_personas(user_id, [p for p in wanted if p not in current])
