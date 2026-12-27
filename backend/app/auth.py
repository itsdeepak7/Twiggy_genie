import hashlib
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import Token, User, now

hasher = PasswordHasher()
# Verified against when an email is unknown, so timing doesn't reveal who has an account.
DUMMY_HASH = hasher.hash("not-a-real-password")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
bearer = HTTPBearer(auto_error=False)


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def password_ok(user: User | None, password: str) -> bool:
    try:
        hasher.verify(user.password_hash if user and user.password_hash else DUMMY_HASH, password)
        return bool(user and user.password_hash)
    except (Argon2Error, InvalidHashError):
        return False


def issue_token(db: Session, user: User) -> str:
    token = f"twg_{secrets.token_urlsafe(32)}"
    db.add(Token(token_hash=sha256(token), user_id=user.id, expires_at=now() + timedelta(days=settings.token_days)))
    return token


def user_for_token(db: Session, token: str) -> User | None:
    row = db.get(Token, sha256(token))
    return db.get(User, row.user_id) if row and row.expires_at > now() else None


def raw_token(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    if not creds:
        raise HTTPException(401, "Log in first", headers={"WWW-Authenticate": "Bearer"})
    return creds.credentials


def current_user(token: str = Depends(raw_token), db: Session = Depends(get_db)) -> User:
    user = user_for_token(db, token)
    if not user:
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    return user


class RateLimit:
    """Sliding one-minute window per IP. In memory, which is enough for one instance."""

    def __init__(self, per_minute: int):
        self.per_minute, self.hits = per_minute, defaultdict(deque)

    def __call__(self, request: Request) -> None:
        ip, t = request.client.host if request.client else "?", time.monotonic()
        if len(self.hits) > 10_000:
            self.hits.clear()
        window = self.hits[ip]
        while window and window[0] < t - 60:
            window.popleft()
        if len(window) >= self.per_minute:
            raise HTTPException(429, "Too many requests, try again in a minute")
        window.append(t)
