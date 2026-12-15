"""Admin CLI.

  python -m anchorline.cli init-db                    create tables (SQLite/dev) and initial config
  python -m anchorline.cli seed-family                 create the labelled DEMO family (1/14 equal weight)
  python -m anchorline.cli create-user USER ROLE "Display Name" [--family-id N]   (password read from prompt/env)
  python -m anchorline.cli verify-paper                check Alpaca paper connectivity
  python -m anchorline.cli tick                        run one scheduler tick now
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys

from sqlalchemy import select

from . import config_store as cs
from .auth import ROLES, hash_password
from .db import engine, session_scope
from .models import Base, Family, FamilyAllocation, User
from .settings import STARTING_EQUITY


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="anchorline")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    sub.add_parser("seed-family")
    cu = sub.add_parser("create-user")
    cu.add_argument("username")
    cu.add_argument("role", choices=ROLES)
    cu.add_argument("display_name")
    cu.add_argument("--family-id", type=int)
    sub.add_parser("verify-paper")
    sub.add_parser("tick")
    a = ap.parse_args(argv)

    if a.cmd == "init-db":
        Base.metadata.create_all(engine())
        with session_scope() as db:
            cs.ensure_initial_config(db)
        print("tables created; initial config v1 ensured")
    elif a.cmd == "seed-family":
        with session_scope() as db:
            fam = db.execute(select(Family).where(Family.name == "Demo Family A")).scalar_one_or_none()
            if not fam:
                fam = Family(name="Demo Family A", is_demo=True)
                db.add(fam)
                db.flush()
                pct = round(100 / 14, 4)
                db.add(FamilyAllocation(family_id=fam.id, allocation_pct=pct, allocated_capital=round(STARTING_EQUITY * pct / 100, 2),
                                        is_demo=True, note="DEMO allocation: equal 1/14 share. Real family weights were not supplied."))
            print(f"demo family id={fam.id}")
    elif a.cmd == "create-user":
        pw = os.environ.get("NEW_USER_PASSWORD") or getpass.getpass("Password (min 12 chars): ")
        if len(pw) < 12:
            print("password too short", file=sys.stderr)
            return 2
        if a.role == "family_rep" and not a.family_id:
            print("family_rep requires --family-id", file=sys.stderr)
            return 2
        with session_scope() as db:
            u = db.execute(select(User).where(User.username == a.username.lower())).scalar_one_or_none()
            if u:
                u.password_hash, u.role, u.display_name, u.family_id = hash_password(pw), a.role, a.display_name, a.family_id
            else:
                db.add(User(username=a.username.lower(), role=a.role, display_name=a.display_name,
                            family_id=a.family_id, password_hash=hash_password(pw)))
        print(f"user {a.username} saved ({a.role})")
    elif a.cmd == "verify-paper":
        from .clients.alpaca import AlpacaClient
        acct = AlpacaClient().verify_paper_account()
        print(json.dumps({k: acct.get(k) for k in ("status", "equity", "cash", "buying_power", "currency")}, indent=2))
    elif a.cmd == "tick":
        from .db import SessionLocal
        from .pipeline import build_deps, tick
        with SessionLocal() as db:
            print(json.dumps(tick(db, build_deps(), trigger="manual"), indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
