"""
OmniPost - Authentication & User Management Engine
Provides secure bcrypt password hashing, JWT session management,
and multi-user authentication for production deployment.
"""
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Dict, Any, Tuple

import bcrypt
import jwt
from starlette.requests import Request
from starlette.responses import Response

from backend.config import BASE_DIR
from backend.database import (
    create_user,
    get_user_by_email,
    get_user_by_id,
    update_user_last_login,
    count_users,
    list_users,
    change_user_password
)

CONFIG_DIR = BASE_DIR / "config"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
JWT_SECRET_FILE = CONFIG_DIR / "jwt_secret.key"

COOKIE_NAME = "omnipost_session"
DEFAULT_EXPIRY_DAYS = 30
JWT_ALGORITHM = "HS256"


def get_jwt_secret() -> str:
    """Retrieves or auto-generates a persistent cryptographically strong JWT secret."""
    env_secret = os.getenv("JWT_SECRET_KEY")
    if env_secret and len(env_secret.strip()) >= 16:
        return env_secret.strip()

    if JWT_SECRET_FILE.exists():
        try:
            with open(JWT_SECRET_FILE, "r", encoding="utf-8") as f:
                saved = f.read().strip()
                if saved:
                    return saved
        except Exception:
            pass

    # Generate persistent random secret
    new_secret = secrets.token_hex(32)
    try:
        with open(JWT_SECRET_FILE, "w", encoding="utf-8") as f:
            f.write(new_secret)
    except Exception:
        pass
    return new_secret


JWT_SECRET = get_jwt_secret()


# =============================================================================
# PASSWORD HASHING (BCRYPT)
# =============================================================================
def hash_password(plain_password: str) -> str:
    """Hashes a password using bcrypt with salt."""
    pwd_bytes = plain_password.strip().encode("utf-8")
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(pwd_bytes, salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verifies a plain password against a stored bcrypt hash."""
    if not plain_password or not hashed_password:
        return False
    try:
        return bcrypt.checkpw(
            plain_password.strip().encode("utf-8"),
            hashed_password.encode("utf-8")
        )
    except Exception:
        return False


# =============================================================================
# JWT TOKEN HANDLING
# =============================================================================
def create_access_token(user_data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """Generates a signed JWT token containing user identity and role."""
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(days=DEFAULT_EXPIRY_DAYS))
    payload = {
        "sub": user_data["id"],
        "email": user_data["email"],
        "name": user_data.get("name", ""),
        "role": user_data.get("role", "admin"),
        "exp": expire,
        "iat": datetime.now(timezone.utc)
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    """Decodes and validates a signed JWT token."""
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return payload
    except (jwt.ExpiredSignatureError, jwt.InvalidTokenError):
        return None


# =============================================================================
# COOKIE HELPERS
# =============================================================================
def set_auth_cookie(response: Response, token: str, request: Optional[Request] = None):
    """Sets a secure HTTPOnly session cookie on the response."""
    # Check if HTTPS is used
    is_secure = False
    if request:
        proto = request.headers.get("x-forwarded-proto", "").lower()
        if proto == "https" or str(request.base_url).startswith("https://"):
            is_secure = True

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=int(timedelta(days=DEFAULT_EXPIRY_DAYS).total_seconds()),
        httponly=True,
        samesite="lax",
        secure=is_secure,
        path="/"
    )


def clear_auth_cookie(response: Response):
    """Deletes the authentication session cookie."""
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/"
    )


# =============================================================================
# USER AUTHENTICATION & REGISTRATION LOGIC
# =============================================================================
class AuthManager:
    def register(self, name: str, email: str, password: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Registers a new user. The first registered user automatically becomes the system 'admin'."""
        name = name.strip()
        email = email.strip().lower()
        password = password.strip()

        if not name or len(name) < 2:
            return False, "Please enter a valid full name (at least 2 characters).", None

        if not email or "@" not in email or "." not in email:
            return False, "Please enter a valid email address.", None

        if not password or len(password) < 6:
            return False, "Password must be at least 6 characters long.", None

        existing = get_user_by_email(email)
        if existing:
            return False, "An account with this email address already exists.", None

        # First registered user is Admin; subsequent users are standard users
        total_existing = count_users()
        role = "admin" if total_existing == 0 else "user"

        pwd_hash = hash_password(password)
        user = create_user(
            name=name,
            email=email,
            password_hash=pwd_hash,
            role=role
        )
        return True, "Account registered successfully.", user

    def authenticate(self, email: str, password: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Validates user credentials and updates their last login timestamp."""
        email = email.strip().lower()
        password = password.strip()

        user = get_user_by_email(email)
        if not user:
            return False, "Invalid email or password.", None

        if not verify_password(password, user["password_hash"]):
            return False, "Invalid email or password.", None

        update_user_last_login(user["id"])
        
        # Don't leak password hash
        safe_user = {k: v for k, v in user.items() if k != "password_hash"}
        return True, "Login successful.", safe_user

    def get_current_user(self, request: Request) -> Optional[Dict[str, Any]]:
        """
        Extracts and verifies the current authenticated user from:
        1. HTTPOnly session cookie 'omnipost_session'
        2. Authorization header 'Bearer <token>'
        """
        token = request.cookies.get(COOKIE_NAME)
        if not token:
            auth_header = request.headers.get("Authorization", "")
            if auth_header.startswith("Bearer "):
                token = auth_header[7:].strip()

        if not token:
            return None

        payload = decode_access_token(token)
        if not payload or "sub" not in payload:
            return None

        user = get_user_by_id(payload["sub"])
        if not user:
            return None

        safe_user = {k: v for k, v in user.items() if k != "password_hash"}
        return safe_user

    def has_any_users(self) -> bool:
        """Returns True if at least one user is registered in the system."""
        return count_users() > 0


auth_manager = AuthManager()
