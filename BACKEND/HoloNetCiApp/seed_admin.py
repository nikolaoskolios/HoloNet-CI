"""Create the first admin account (self-signup can never create admins).

Run from BACKEND/:
    python -m HoloNetCiApp.seed_admin --username admin --email admin@example.com
The password is prompted for (never passed on the command line).
"""
import argparse
import getpass
import sys

from pydantic import ValidationError

from .database import SessionLocal
from .enums import Role
from .exceptions import DomainError
from .schemas.users import AdminCreateUserRequest
from .services.users import create_user


def main() -> int:
    parser = argparse.ArgumentParser(description='Create an admin user.')
    parser.add_argument('--username', required=True)
    parser.add_argument('--email', required=True)
    parser.add_argument('--first-name', default='Admin')
    parser.add_argument('--last-name', default='User')
    parser.add_argument('--phone-number', default='')
    args = parser.parse_args()

    password = getpass.getpass('Password: ')
    if password != getpass.getpass('Confirm password: '):
        print('Passwords do not match.', file=sys.stderr)
        return 1

    try:
        data = AdminCreateUserRequest(
            username=args.username, email=args.email, first_name=args.first_name,
            last_name=args.last_name, phone_number=args.phone_number,
            password=password, role=Role.ADMIN)
    except ValidationError as e:
        for error in e.errors():
            print(f"{'.'.join(map(str, error['loc']))}: {error['msg']}", file=sys.stderr)
        return 1

    db = SessionLocal()
    try:
        create_user(db, data, role=Role.ADMIN, is_active=True)
    except DomainError as e:
        print(e.detail, file=sys.stderr)
        return 1
    finally:
        db.close()

    print(f"Admin '{data.username}' created.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
