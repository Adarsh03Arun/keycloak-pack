"""Unit tests against a scripted fake Keycloak; no server needed.

Run from the pack root: python -m pytest employee_admin/tests -q
"""

from __future__ import annotations

import pytest

from employee_admin.cli import (
    generate_temp_password,
    main,
    make_employee,
    onboard_employee,
    read_employees_csv,
    validate_employee,
)
from employee_admin.config import Settings
from employee_admin.keycloak_admin import KeycloakAdmin, KeycloakError

KC = "https://kc.example"
REALM_BASE = f"{KC}/admin/realms/hospital-acme"
PERSONA_KEYS = ["doctor", "nurse", "billing-counter"]


class FakeResponse:
    def __init__(self, status_code=200, json_body=None, headers=None, text=""):
        self.status_code = status_code
        self._json = json_body
        self.headers = headers or {}
        self.text = text

    def json(self):
        return self._json


class FakeSession:
    """Routes (method, url) to queued responses and records every call."""

    def __init__(self):
        self.verify = True
        self.routes: dict[tuple[str, str], list[FakeResponse]] = {}
        self.calls: list[tuple[str, str, dict]] = []
        self.token_requests = 0

    def add(self, method, path, *responses):
        self.routes.setdefault((method, f"{REALM_BASE}{path}"), []).extend(responses)

    def post(self, url, data=None, timeout=None):
        self.token_requests += 1
        return FakeResponse(200, {"access_token": f"tok{self.token_requests}", "expires_in": 60})

    def request(self, method, url, headers=None, timeout=None, **kwargs):
        self.calls.append((method, url, kwargs))
        queue = self.routes.get((method, url))
        if not queue:
            raise AssertionError(f"unexpected call {method} {url}")
        return queue.pop(0) if len(queue) > 1 else queue[0]


def settings(**overrides) -> Settings:
    base = dict(
        kc_url=KC,
        realm="hospital-acme",
        admin_user="kc-admin",
        admin_password="pw",
        client_id=None,
        client_secret=None,
        verify=True,
    )
    base.update(overrides)
    return Settings(**base)


def doctor_group(session: FakeSession) -> None:
    session.add(
        "GET",
        "/groups",
        FakeResponse(200, [{"id": "g-doc", "name": "persona-doctor"}]),
    )


def test_create_new_user_reads_id_from_location() -> None:
    session = FakeSession()
    session.add("POST", "/users", FakeResponse(201, headers={"Location": f"{REALM_BASE}/users/u-1"}))
    admin = KeycloakAdmin(settings(), session=session)

    user_id, created = admin.create_user(make_employee("Dr.Rao", "r@x.in", "Ravi", "Rao", ["doctor"]))

    assert (user_id, created) == ("u-1", True)
    assert session.calls[0][2]["json"]["username"] == "dr.rao"


def test_create_existing_user_reuses_id() -> None:
    session = FakeSession()
    session.add("POST", "/users", FakeResponse(409, text="User exists"))
    session.add("GET", "/users", FakeResponse(200, [{"id": "u-9", "username": "dr.rao"}]))
    admin = KeycloakAdmin(settings(), session=session)

    assert admin.create_user(make_employee("dr.rao", "r@x.in", "R", "R", ["doctor"])) == ("u-9", False)


def test_conflict_on_email_only_raises() -> None:
    session = FakeSession()
    session.add("POST", "/users", FakeResponse(409, text="email exists"))
    session.add("GET", "/users", FakeResponse(200, []))
    admin = KeycloakAdmin(settings(), session=session)

    with pytest.raises(KeycloakError, match="email"):
        admin.create_user(make_employee("new.user", "taken@x.in", "N", "U", ["doctor"]))


def test_missing_persona_group_points_to_onboard_script() -> None:
    session = FakeSession()
    session.add("GET", "/groups", FakeResponse(200, []))
    admin = KeycloakAdmin(settings(), session=session)

    with pytest.raises(KeycloakError, match="onboard-hospital.sh"):
        admin.persona_group_id("doctor")


def test_set_personas_removes_extras_and_adds_missing() -> None:
    session = FakeSession()
    session.add(
        "GET",
        "/users/u-1/groups",
        FakeResponse(200, [{"id": "g-nurse", "name": "persona-nurse"}, {"id": "g-x", "name": "other"}]),
    )
    session.add("DELETE", "/users/u-1/groups/g-nurse", FakeResponse(204))
    doctor_group(session)
    session.add("PUT", "/users/u-1/groups/g-doc", FakeResponse(204))
    admin = KeycloakAdmin(settings(), session=session)

    admin.set_personas("u-1", ["doctor"])

    methods = [(m, u.removeprefix(REALM_BASE)) for m, u, _ in session.calls]
    assert ("DELETE", "/users/u-1/groups/g-nurse") in methods
    assert ("PUT", "/users/u-1/groups/g-doc") in methods
    assert not any("g-x" in u for _, u in methods)


def test_onboard_sets_temp_password_only_for_new_users() -> None:
    session = FakeSession()
    session.add("POST", "/users", FakeResponse(409, text="exists"))
    session.add("GET", "/users", FakeResponse(200, [{"id": "u-9", "username": "dr.rao"}]))
    doctor_group(session)
    session.add("PUT", "/users/u-9/groups/g-doc", FakeResponse(204))
    admin = KeycloakAdmin(settings(), session=session)

    result = onboard_employee(admin, make_employee("dr.rao", "r@x.in", "R", "R", ["doctor"]), "temp-password")

    assert result.created is False
    assert result.temp_password is None
    assert not any("reset-password" in u for _, u, _ in session.calls)


def test_token_is_refreshed_after_expiry() -> None:
    now = [0.0]
    session = FakeSession()
    doctor_group(session)
    admin = KeycloakAdmin(settings(), session=session, clock=lambda: now[0])

    admin.persona_group_id("doctor")
    admin._group_ids.clear()
    now[0] = 100.0
    admin.persona_group_id("doctor")

    assert session.token_requests == 2


def test_validate_employee_flags_unknown_persona_and_bad_email() -> None:
    employee = make_employee("x", "not-an-email", "A", "B", ["persona-doctor", "janitor"])

    errors = validate_employee(employee, PERSONA_KEYS)

    assert employee.personas == ["doctor", "janitor"]
    assert any("invalid email" in e for e in errors)
    assert any("janitor" in e for e in errors)


def test_read_csv_splits_personas(tmp_path) -> None:
    path = tmp_path / "emp.csv"
    path.write_text(
        "username,email,first_name,last_name,personas\n"
        "k.menon,k@x.in,Kavya,Menon,doctor; billing-counter\n",
        encoding="utf-8",
    )

    [employee] = read_employees_csv(path)

    assert employee.personas == ["doctor", "billing-counter"]


def test_bulk_dry_run_makes_no_network_calls(tmp_path, capsys) -> None:
    path = tmp_path / "emp.csv"
    path.write_text(
        "username,email,first_name,last_name,personas\n"
        "dr.rao,r@x.in,Ravi,Rao,doctor\n"
        "bad,nope,,,unknown\n",
        encoding="utf-8",
    )

    exit_code = main(["bulk", str(path), "--dry-run"])

    assert exit_code == 1
    assert "2 rows, 1 invalid" in capsys.readouterr().out


def test_temp_password_has_every_character_class() -> None:
    password = generate_temp_password()

    assert len(password) == 16
    assert any(c.isupper() for c in password)
    assert any(c.islower() for c in password)
    assert any(c.isdigit() for c in password)
    assert any(not c.isalnum() for c in password)
