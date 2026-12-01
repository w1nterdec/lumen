"""Dev-only seed script — creates ONE clean test account.

Usage (from server/api):
    DATABASE_URL=... python scripts/seed_dev.py [--email dev@example.com] [--password ...]

No demo data is seeded: no fake user, no fake usage numbers, no fake
tasks. This account exists only so a developer can log in and verify
the Phase 0 loop by hand. Never run against production.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal  # noqa: E402
from app.models import User  # noqa: E402
from app.security import hash_password  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", default="dev@example.com")
    parser.add_argument("--password", default="dev-password-123")
    parser.add_argument("--nickname", default="Dev")
    args = parser.parse_args()

    db = SessionLocal()
    existing = db.query(User).filter(User.email == args.email).first()
    if existing:
        print(f"already exists: {args.email} (id={existing.id})")
        return
    user = User(email=args.email, password_hash=hash_password(args.password), nickname=args.nickname)
    db.add(user)
    db.commit()
    print(f"created dev account: {args.email} (id={user.id})")
    print("password: (the one you passed / default dev-password-123) — change it in real use")


if __name__ == "__main__":
    main()
