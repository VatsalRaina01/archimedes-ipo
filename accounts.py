"""Create a local team in the selected data directory. Passwords are entered privately."""

import argparse
import getpass
import os
import re
import sqlite3
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

ROLES = ("analyst", "reviewer", "viewer")


def database():
    return (
        Path(os.environ.get("ARCHIMEDES_DATA", Path(__file__).parent / "data"))
        / "team.sqlite"
    )


def set_account(name, role, password):
    if not re.fullmatch(r"[a-z][a-z0-9._-]{2,39}", name) or role not in ROLES:
        raise ValueError(
            "Use 3 to 40 lowercase letters, digits, dots, dashes or underscores, starting with a letter."
        )
    if not 12 <= len(password) <= 128 or not password.strip():
        raise ValueError("Choose a password with 12 to 128 characters.")
    digest = generate_password_hash(password)
    database().parent.mkdir(exist_ok=True, parents=True)
    with sqlite3.connect(database()) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS accounts (name TEXT PRIMARY KEY, role TEXT, digest TEXT, stamp TEXT)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO accounts VALUES(?,?,?,lower(hex(randomblob(16))))",
            (name, role, digest),
        )


def account(name):
    with sqlite3.connect(database().resolve().as_uri() + "?mode=ro", uri=True) as conn:
        return conn.execute(
            "SELECT role,digest,stamp FROM accounts WHERE name=?", (name,)
        ).fetchone()


def authenticate(name, password):
    row = account(name)
    if (
        row
        and row[0] in ROLES
        and len(password) <= 128
        and check_password_hash(row[1], password)
    ):
        return row[2]
    return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Add or reset an individual local login. The first account enables team mode."
    )
    parser.add_argument("name")
    parser.add_argument("role", choices=ROLES + ("disable",))
    args = parser.parse_args()
    if args.role == "disable":
        if not database().is_file():
            parser.error("No team directory configured.")
        with sqlite3.connect(database()) as conn:
            conn.execute("DELETE FROM accounts WHERE name=?", (args.name,))
    else:
        value = getpass.getpass("Password (12 to 128 characters): ")
        if value != getpass.getpass("Repeat password: "):
            parser.error("Passwords differ.")
        set_account(args.name, args.role, value)
    print("Local account updated. Restart the desk if this is the first account.")
