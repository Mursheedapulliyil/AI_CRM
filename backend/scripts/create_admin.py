"""Create the first Admin account (there is no way to log in as staff until one exists).

Run from the backend folder:
    python -m scripts.create_admin --email admin@yourstore.com --name "Store Admin"
"""
import argparse
import getpass
import sys

from pydantic import ValidationError

from app.core.exceptions import AppError
from app.db.base import Base  # noqa: F401  (loads every model)
from app.db.session import SessionLocal
from app.schemas.auth import StaffCreate
from app.services import auth_service


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an Admin account")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()

    password = getpass.getpass("Password (at least 8 characters): ")
    if password != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")

    try:
        data = StaffCreate(full_name=args.name, email=args.email, password=password, role="ADMIN")
    except ValidationError as exc:
        sys.exit("Invalid input: " + "; ".join(e["msg"] for e in exc.errors()))

    with SessionLocal() as db:
        try:
            staff = auth_service.create_staff(db, data)
        except AppError as exc:
            sys.exit(exc.message)
    print(f"Admin created: {staff.email} (staff id {staff.staff_id})")


if __name__ == "__main__":
    main()
