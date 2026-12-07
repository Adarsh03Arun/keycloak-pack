"""Command-line entry point: python -m employee_admin --env hospital-<slug>.env <command>."""

from __future__ import annotations

import argparse
import csv
import re
import secrets
import string
import sys
from dataclasses import dataclass
from pathlib import Path

from employee_admin.config import ConfigError, Settings, load_persona_keys, normalize_persona
from employee_admin.keycloak_admin import Employee, KeycloakAdmin, KeycloakError

CSV_COLUMNS = ("username", "email", "first_name", "last_name", "personas")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ORG_DB_HINT = "Next: run scripts/sync-kc-personas-to-orgdb.sh to mirror users/personas into the org DB."


@dataclass
class OnboardResult:
    username: str
    user_id: str
    created: bool
    temp_password: str | None = None


def generate_temp_password(length: int = 16) -> str:
    # Guarantees one of each class so typical realm password policies accept it.
    pools = (string.ascii_uppercase, string.ascii_lowercase, string.digits, "!@#$%^&*-_")
    chars = [secrets.choice(pool) for pool in pools]
    alphabet = "".join(pools)
    chars += [secrets.choice(alphabet) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def validate_employee(employee: Employee, persona_keys: list[str]) -> list[str]:
    errors = []
    if not employee.username:
        errors.append("username is required")
    if not EMAIL_RE.match(employee.email):
        errors.append(f"invalid email {employee.email!r}")
    if not employee.first_name or not employee.last_name:
        errors.append("first_name and last_name are required")
    if not employee.personas:
        errors.append("at least one persona is required")
    unknown = [p for p in employee.personas if p not in persona_keys]
    if unknown:
        errors.append(f"unknown persona(s) {unknown}; valid: {', '.join(persona_keys)}")
    return errors


def make_employee(username: str, email: str, first: str, last: str, personas: list[str]) -> Employee:
    return Employee(
        username=username.strip().lower(),
        email=email.strip(),
        first_name=first.strip(),
        last_name=last.strip(),
        personas=list(dict.fromkeys(normalize_persona(p) for p in personas if p.strip())),
    )


def read_employees_csv(path: Path) -> list[Employee]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in CSV_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ConfigError(f"{path}: missing CSV column(s) {missing}; expected {list(CSV_COLUMNS)}")
        return [
            make_employee(
                row["username"] or "",
                row["email"] or "",
                row["first_name"] or "",
                row["last_name"] or "",
                (row["personas"] or "").split(";"),
            )
            for row in reader
        ]


def onboard_employee(admin: KeycloakAdmin, employee: Employee, credentials: str | None) -> OnboardResult:
    user_id, created = admin.create_user(employee)
    admin.add_personas(user_id, employee.personas)
    result = OnboardResult(employee.username, user_id, created)
    # Never touch credentials of an account that already existed.
    if created and credentials == "temp-password":
        result.temp_password = generate_temp_password()
        admin.set_temporary_password(user_id, result.temp_password)
    elif created and credentials == "invite":
        admin.send_invite(user_id)
    return result


def _credentials(args: argparse.Namespace) -> str | None:
    if args.invite:
        return "invite"
    if args.temp_password:
        return "temp-password"
    return None


def _print_result(result: OnboardResult, personas: list[str]) -> None:
    status = "created" if result.created else "exists "
    print(f"ok  {status}  {result.username}  id={result.user_id}  personas={','.join(personas)}")


def _print_temp_passwords(results: list[OnboardResult]) -> None:
    issued = [r for r in results if r.temp_password]
    if issued:
        print("\nTemporary passwords (shown once; user must change on first login):")
        print("username,temp_password")
        for r in issued:
            print(f"{r.username},{r.temp_password}")


# --- command handlers ------------------------------------------------------


def cmd_add(admin: KeycloakAdmin, args: argparse.Namespace, persona_keys: list[str]) -> int:
    employee = make_employee(args.username, args.email, args.first_name, args.last_name, args.personas)
    errors = validate_employee(employee, persona_keys)
    if errors:
        print(f"error: {'; '.join(errors)}", file=sys.stderr)
        return 2
    result = onboard_employee(admin, employee, _credentials(args))
    _print_result(result, employee.personas)
    if not result.created:
        print("    user already existed; personas added, credentials left unchanged")
    _print_temp_passwords([result])
    print(ORG_DB_HINT)
    return 0


def cmd_bulk(admin: KeycloakAdmin, args: argparse.Namespace, persona_keys: list[str]) -> int:
    employees = read_employees_csv(args.csv_file)
    results: list[OnboardResult] = []
    failures = 0
    # Row numbers start at 2 because row 1 is the CSV header.
    for row_number, employee in enumerate(employees, start=2):
        errors = validate_employee(employee, persona_keys)
        if errors:
            failures += 1
            print(f"FAIL row {row_number} {employee.username or '?'}: {'; '.join(errors)}")
            continue
        try:
            result = onboard_employee(admin, employee, _credentials(args))
        except KeycloakError as exc:
            failures += 1
            print(f"FAIL row {row_number} {employee.username}: {exc}")
            continue
        results.append(result)
        _print_result(result, employee.personas)

    created = sum(r.created for r in results)
    print(
        f"\nDone: {len(employees)} rows, {created} created, "
        f"{len(results) - created} already existed, {failures} failed"
    )
    _print_temp_passwords(results)
    if results:
        print(ORG_DB_HINT)
    return 1 if failures else 0


def validate_csv(args: argparse.Namespace, persona_keys: list[str]) -> int:
    employees = read_employees_csv(args.csv_file)
    failures = 0
    for row_number, employee in enumerate(employees, start=2):
        errors = validate_employee(employee, persona_keys)
        if errors:
            failures += 1
            print(f"FAIL row {row_number} {employee.username or '?'}: {'; '.join(errors)}")
    print(f"Dry run: {len(employees)} rows, {failures} invalid. No changes made.")
    return 1 if failures else 0


def cmd_set_persona(admin: KeycloakAdmin, args: argparse.Namespace, persona_keys: list[str]) -> int:
    personas = list(dict.fromkeys(normalize_persona(p) for p in args.personas))
    unknown = [p for p in personas if p not in persona_keys]
    if unknown:
        print(f"error: unknown persona(s) {unknown}; valid: {', '.join(persona_keys)}", file=sys.stderr)
        return 2
    user = admin.require_user(args.username)
    admin.set_personas(user["id"], personas)
    print(f"ok  {user['username']}  personas={','.join(personas)}")
    print(ORG_DB_HINT)
    return 0


def cmd_remove_persona(admin: KeycloakAdmin, args: argparse.Namespace, persona_keys: list[str]) -> int:
    persona = normalize_persona(args.persona)
    user = admin.require_user(args.username)
    admin.remove_persona(user["id"], persona)
    remaining = sorted(admin.user_personas(user["id"]))
    print(f"ok  {user['username']}  removed={persona}  personas={','.join(remaining) or '(none)'}")
    print(ORG_DB_HINT)
    return 0


def _set_enabled(admin: KeycloakAdmin, username: str, enabled: bool) -> int:
    user = admin.require_user(username)
    admin.set_enabled(user["id"], enabled)
    print(f"ok  {user['username']}  enabled={str(enabled).lower()}")
    return 0


def cmd_disable(admin: KeycloakAdmin, args: argparse.Namespace, persona_keys: list[str]) -> int:
    return _set_enabled(admin, args.username, False)


def cmd_enable(admin: KeycloakAdmin, args: argparse.Namespace, persona_keys: list[str]) -> int:
    return _set_enabled(admin, args.username, True)


def cmd_show(admin: KeycloakAdmin, args: argparse.Namespace, persona_keys: list[str]) -> int:
    user = admin.require_user(args.username)
    personas = sorted(admin.user_personas(user["id"]))
    print(f"username : {user['username']}")
    print(f"id       : {user['id']}")
    print(f"name     : {user.get('firstName', '')} {user.get('lastName', '')}".rstrip())
    print(f"email    : {user.get('email', '')}")
    print(f"enabled  : {str(user.get('enabled', False)).lower()}")
    print(f"personas : {', '.join(personas) or '(none)'}")
    return 0


HANDLERS = {
    "add": cmd_add,
    "bulk": cmd_bulk,
    "set-persona": cmd_set_persona,
    "remove-persona": cmd_remove_persona,
    "disable": cmd_disable,
    "enable": cmd_enable,
    "show": cmd_show,
}


def _add_credential_flags(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--invite",
        action="store_true",
        help="email new users a set-password link (realm SMTP must be configured)",
    )
    group.add_argument(
        "--temp-password",
        action="store_true",
        help="give new users a random temporary password, printed once",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m employee_admin",
        description="Add and manage hospital employees in a Keycloak hospital realm.",
    )
    parser.add_argument(
        "--env",
        type=Path,
        help="hospital-<slug>.env file; environment variables override its values",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="create one employee and assign personas")
    add.add_argument("--username", required=True)
    add.add_argument("--email", required=True)
    add.add_argument("--first-name", required=True)
    add.add_argument("--last-name", required=True)
    add.add_argument(
        "--persona",
        dest="personas",
        action="append",
        required=True,
        help="persona key from personas.json (e.g. doctor); repeat for more than one",
    )
    _add_credential_flags(add)

    bulk = sub.add_parser("bulk", help="create employees from a CSV file")
    bulk.add_argument("csv_file", type=Path, help=f"columns: {','.join(CSV_COLUMNS)}")
    bulk.add_argument("--dry-run", action="store_true", help="validate the CSV only; no Keycloak calls")
    _add_credential_flags(bulk)

    set_persona = sub.add_parser("set-persona", help="replace a user's personas")
    set_persona.add_argument("username")
    set_persona.add_argument("personas", nargs="+")

    remove_persona = sub.add_parser("remove-persona", help="remove one persona from a user")
    remove_persona.add_argument("username")
    remove_persona.add_argument("persona")

    for name, help_text in (
        ("disable", "block a user from signing in"),
        ("enable", "re-enable a disabled user"),
        ("show", "print a user's profile and personas"),
    ):
        sub.add_parser(name, help=help_text).add_argument("username")

    sub.add_parser("personas", help="list valid persona keys")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        persona_keys = load_persona_keys()
        if args.command == "personas":
            print("\n".join(persona_keys))
            return 0
        if args.command == "bulk" and args.dry_run:
            return validate_csv(args, persona_keys)

        admin = KeycloakAdmin(Settings.load(args.env))
        return HANDLERS[args.command](admin, args, persona_keys)
    except (ConfigError, KeycloakError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
