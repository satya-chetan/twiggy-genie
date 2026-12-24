"""Passwords and tokens."""
import hashlib
import secrets
from datetime import timedelta

from pwdlib import PasswordHash

from backend.config import TOKEN_DAYS
from backend.db import Session, Token, User, now

passwords = PasswordHash.recommended()  # Argon2
DUMMY_HASH = passwords.hash("not-a-real-password")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_token(db, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    db.add(Token(token_hash=hash_token(token), user_id=user_id,
                 expires_at=now() + timedelta(days=TOKEN_DAYS)))
    return token


def user_id_from_token(token: str) -> int | None:
    with Session() as db:
        row = db.get(Token, hash_token(token))
        return row.user_id if row and row.expires_at > now() else None


def password_ok(user: User | None, password: str) -> bool:
    # Check a dummy hash for unknown emails too, so timing does not reveal who has an account.
    correct = passwords.verify(password, user.password_hash if user else DUMMY_HASH)
    return correct and user is not None
