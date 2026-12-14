"""Konten ohne Browser verwalten, für Server ohne Bildschirm hinter Firewall oder Reverse Proxy:
`docker exec -it audiobook-wizarrd abw-admin create <name>` legt einen Administrator an, `password <name>` setzt ein neues
Passwort (alle Sitzungen enden), `list` zeigt die Konten. Das Passwort kommt aus der Eingabe, ohne Terminal aus stdin."""
import argparse
import getpass
import sys

from . import auth, config, db, i18n


def _password() -> str:
    if not sys.stdin.isatty():
        return sys.stdin.readline().strip()
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat password: "):
        raise ValueError("The passwords do not match")
    return first


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="abw-admin", description="Manage AudioBook Wizarrd accounts from the command line.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("create", help="create an administrator").add_argument("name")
    sub.add_parser("password", help="set a new password for an account").add_argument("name")
    sub.add_parser("list", help="list accounts")
    args = p.parse_args(argv)
    db.init()
    config.reload(db.conn())
    try:
        if args.cmd == "list":
            for u in auth.users():
                print(f"{u['name']}\t{u['role']}")
            return 0
        if args.cmd == "create":
            auth.create(args.name, _password(), "admin")
            print(f"Administrator '{args.name}' created. Sign in at your ABW address.")
            return 0
        user = auth.find(args.name)
        if not user:
            raise ValueError(f"There is no account '{args.name}'")
        auth.set_password(user["id"], _password(), local=True)
        print(f"New password set for '{args.name}', all sessions ended.")
        return 0
    except ValueError as e:
        print(f"abw-admin: {i18n.tr(str(e), 'en')}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
