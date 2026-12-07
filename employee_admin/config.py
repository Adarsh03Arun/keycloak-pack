"""Settings and persona catalog for the employee admin tool."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

PACK_ROOT = Path(__file__).resolve().parent.parent
PERSONAS_FILE = PACK_ROOT / "hospital-onboarding" / "personas.json"
PERSONA_GROUP_PREFIX = "persona-"


class ConfigError(ValueError):
    pass


def read_env_file(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines the way the pack's bash scripts `source` them."""
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :]
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def _is_placeholder(value: str | None) -> bool:
    return not value or value.startswith("REPLACE")


@dataclass(frozen=True)
class Settings:
    kc_url: str
    realm: str
    admin_user: str | None
    admin_password: str | None
    client_id: str | None
    client_secret: str | None
    verify: bool | str

    @property
    def uses_service_account(self) -> bool:
        return bool(self.client_id and self.client_secret)

    @classmethod
    def load(cls, env_file: Path | None = None) -> Settings:
        file_values = read_env_file(env_file) if env_file else {}

        # Process env wins so secrets can be injected without editing the file.
        def get(key: str) -> str | None:
            value = os.environ.get(key) or file_values.get(key)
            return None if _is_placeholder(value) else value

        kc_url = get("KC_URL")
        if not kc_url:
            raise ConfigError("KC_URL is not set")

        realm = get("KC_REALM")
        if not realm:
            slug = get("HOSPITAL_SLUG")
            if not slug:
                raise ConfigError("set HOSPITAL_SLUG (realm = hospital-<slug>) or KC_REALM")
            realm = f"hospital-{slug}"

        settings = cls(
            kc_url=kc_url.rstrip("/"),
            realm=realm,
            admin_user=get("KC_ADMIN_USER"),
            admin_password=get("KC_ADMIN_PASSWORD"),
            client_id=get("KC_CLIENT_ID"),
            client_secret=get("KC_CLIENT_SECRET"),
            verify=_verify_option(get("KC_CA_CERT"), get("KC_VERIFY")),
        )
        if not settings.uses_service_account and not (
            settings.admin_user and settings.admin_password
        ):
            raise ConfigError(
                "set KC_CLIENT_ID + KC_CLIENT_SECRET (realm service account) "
                "or KC_ADMIN_USER + KC_ADMIN_PASSWORD (master admin)"
            )
        return settings


def _verify_option(ca_cert: str | None, verify: str | None) -> bool | str:
    if ca_cert:
        return ca_cert
    if verify and verify.strip().lower() in ("0", "false", "no"):
        return False
    return True


def load_persona_keys(path: Path = PERSONAS_FILE) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [p["key"] for p in data["personas"]]


def normalize_persona(value: str) -> str:
    key = value.strip().lower()
    if key.startswith(PERSONA_GROUP_PREFIX):
        key = key[len(PERSONA_GROUP_PREFIX) :]
    return key
