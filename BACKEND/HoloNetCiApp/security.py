import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import bcrypt
from dotenv import load_dotenv
from jose import JWTError, jwt

load_dotenv(Path(__file__).resolve().parent.parent / '.env')

SECRET_KEY = os.environ['SECRET_KEY']
ALGORITHM = 'HS256'


def normalize_identity(value):
    """Usernames and emails are stored lowercase (enforced by DB check constraints)."""
    return value.strip().lower() if isinstance(value, str) else value


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


def create_access_token(username: str, user_id: int, role: str, expires_delta: timedelta) -> str:
    claims = {'sub': username, 'id': user_id, 'role': role,
              'exp': datetime.now(timezone.utc) + expires_delta}
    return jwt.encode(claims, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None


def new_api_key() -> str:
    return secrets.token_urlsafe(32)


def hash_api_key(raw_key: str) -> str:
    # A random, high-entropy token doesn't need a slow password hash like
    # bcrypt (that's for low-entropy human passwords) - SHA-256 is standard
    # practice for API keys (same approach GitHub/Stripe use).
    return hashlib.sha256(raw_key.encode()).hexdigest()
