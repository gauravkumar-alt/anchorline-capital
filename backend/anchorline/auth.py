"""Password hashing, signed bearer tokens and backend role enforcement."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Family, User
from .settings import get_settings

ROLES = ("investment_head", "family_rep", "owner")
TOKEN_TTL = 12 * 3600
PBKDF2_ITER = 260_000


def hash_password(pw: str, salt: Optional[bytes] = None) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, PBKDF2_ITER)
    return f"pbkdf2_sha256${PBKDF2_ITER}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        algo, it, salt, dk = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), base64.b64decode(salt), int(it))
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except (ValueError, TypeError):
        return False


def _secret() -> bytes:
    s = get_settings().auth_secret
    if not s or len(s) < 32:
        raise HTTPException(503, "AUTH_SECRET not configured (min 32 chars)")
    return s.encode()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue_token(user: User) -> str:
    payload = {"sub": user.id, "role": user.role, "fam": user.family_id, "exp": int(time.time()) + TOKEN_TTL}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def decode_token(token: str) -> Dict:
    try:
        body, sig = token.split(".")
    except ValueError:
        raise HTTPException(401, "invalid token")
    expected = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(401, "invalid token")
    payload = json.loads(_unb64(body))
    if payload.get("exp", 0) < time.time():
        raise HTTPException(401, "token expired")
    return payload


def current_user(authorization: Optional[str] = Header(None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "authentication required")
    payload = decode_token(authorization.split(" ", 1)[1].strip())
    user = db.get(User, payload["sub"])
    if not user or not user.is_active or user.role != payload["role"]:
        raise HTTPException(401, "user inactive or role changed")
    return user


def open_access_user(db: Session, role: str) -> User:
    """Sign-in switched off (REQUIRE_LOGIN=false): a transient, unsaved user with the role the view needs.
    The family view uses the first configured family."""
    fam = db.execute(select(Family.id).order_by(Family.id).limit(1)).scalar()
    return User(id=0, username="open-access", display_name="Open access", role=role, family_id=fam,
                password_hash="", is_active=True)


def require(*roles: str):
    def dep(authorization: Optional[str] = Header(None), db: Session = Depends(get_db)) -> User:
        if not get_settings().require_login:
            return open_access_user(db, roles[0])
        user = current_user(authorization, db)
        if user.role not in roles:
            raise HTTPException(403, "your role cannot access this resource")
        return user
    return dep


# simple per-IP login throttle (single instance)
_attempts: Dict[str, Deque[float]] = defaultdict(deque)


def throttle_login(request: Request) -> None:
    ip = request.client.host if request.client else "?"
    q = _attempts[ip]
    now = time.time()
    while q and now - q[0] > 300:
        q.popleft()
    if len(q) >= 10:
        raise HTTPException(429, "too many login attempts; wait 5 minutes")
    q.append(now)


def authenticate(db: Session, username: str, password: str) -> Optional[User]:
    user = db.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        return None
    return user
