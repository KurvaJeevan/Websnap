"""Create the first Developer/Admin (there is no public sign-up).
Usage:  python -m app.scripts.create_user --email you@example.com --role admin
The password is prompted, never passed on the command line or stored in files."""
import argparse
import getpass

from app.core.security import hash_password, validate_password_strength
from app.main import init_db
from app.db.models import PhotographerProfile, Role, User
from app.db.session import SessionLocal


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--email", required=True)
    p.add_argument("--role", required=True, choices=["developer", "admin", "photographer"])
    p.add_argument("--name", default="")
    a = p.parse_args()
    pw = getpass.getpass("Password (min 8 chars): ")
    if pw != getpass.getpass("Confirm password: "):
        raise SystemExit("Passwords do not match.")
    validate_password_strength(pw)
    init_db()
    with SessionLocal() as db:
        if db.query(User).filter_by(email=a.email.lower()).first():
            raise SystemExit("A user with this email already exists.")
        role = db.query(Role).filter_by(name=a.role).one()
        u = User(email=a.email.lower(), role_id=role.id, password_hash=hash_password(pw), status="active")
        db.add(u)
        db.flush()
        if a.role == "photographer":
            db.add(PhotographerProfile(user_id=u.id, display_name=a.name or a.email))
        db.commit()
    print(f"Created {a.role}: {a.email}")


if __name__ == "__main__":
    main()
