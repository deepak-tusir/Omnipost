"""
OmniPost - Centralized Security Utilities
Provides:
- Fernet symmetric encryption at rest for OAuth access/refresh tokens
- Sliding-window in-memory rate limiting
- Strict file upload validation & path traversal confinement
- Account & secret response sanitization
"""
import os
import re
import hmac
import time
import base64
import hashlib
import secrets
import threading
from collections import defaultdict, deque
from pathlib import Path
from typing import Dict, Any, List, Optional, Set, Tuple

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, UploadFile

from backend.config import BASE_DIR, UPLOAD_DIR

CONFIG_DIR = BASE_DIR / "config"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
JWT_SECRET_FILE = CONFIG_DIR / "jwt_secret.key"

ENC_PREFIX = "enc:v1:"

VIDEO_EXTENSIONS: Set[str] = {".mp4", ".mov", ".webm", ".m4v", ".avi", ".mkv"}
IMAGE_EXTENSIONS: Set[str] = {".jpg", ".jpeg", ".png", ".webp"}
MEDIA_EXTENSIONS: Set[str] = VIDEO_EXTENSIONS | IMAGE_EXTENSIONS

DEFAULT_MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "500")) * 1024 * 1024

_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: Dict[str, deque] = defaultdict(deque)


def get_master_secret() -> str:
    """Returns JWT_SECRET_KEY / persistent secret key from config/jwt_secret.key."""
    env_secret = (os.getenv("JWT_SECRET_KEY") or "").strip()
    if len(env_secret) >= 16:
        return env_secret

    if JWT_SECRET_FILE.exists():
        try:
            saved = JWT_SECRET_FILE.read_text(encoding="utf-8").strip()
            if saved:
                return saved
        except Exception:
            pass

    new_secret = secrets.token_hex(32)
    try:
        JWT_SECRET_FILE.write_text(new_secret, encoding="utf-8")
    except Exception:
        pass
    return new_secret


def _get_fernet() -> Fernet:
    raw_key = (os.getenv("TOKEN_ENCRYPTION_KEY") or "").strip() or get_master_secret()
    digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: Optional[str]) -> str:
    """Encrypts a sensitive token/secret at rest using Fernet."""
    if not plaintext:
        return ""
    text = str(plaintext)
    if text.startswith(ENC_PREFIX):
        return text
    token = _get_fernet().encrypt(text.encode("utf-8")).decode("utf-8")
    return f"{ENC_PREFIX}{token}"


def decrypt_secret(ciphertext: Optional[str]) -> str:
    """Decrypts an encrypted token/secret, returning legacy plaintext transparently."""
    if not ciphertext:
        return ""
    text = str(ciphertext)
    if not text.startswith(ENC_PREFIX):
        return text
    raw = text[len(ENC_PREFIX):]
    try:
        return _get_fernet().decrypt(raw.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return ""


def check_rate_limit(bucket: str, key: str, limit: int, window_seconds: int):
    """Enforces a thread-safe sliding-window rate limit, raising HTTP 429 on excess."""
    now = time.monotonic()
    composite = f"{bucket}:{key}"
    cutoff = now - window_seconds
    with _RATE_LOCK:
        q = _RATE_BUCKETS[composite]
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please wait a few minutes and try again."
            )
        q.append(now)


def sanitize_filename(raw_name: Optional[str]) -> Tuple[str, str]:
    """Strips directory components and unsafe chars; returns (safe_name, lowercase_ext)."""
    base = Path(raw_name or "upload.bin").name
    stem, ext = os.path.splitext(base)
    clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-") or "media"
    clean_ext = ext.lower()
    return f"{clean_stem}{clean_ext}", clean_ext


def _validate_media_magic_bytes(header: bytes, ext: str) -> None:
    """Verifies that file header magic bytes match the declared media extension."""
    if not header or len(header) < 4:
        raise HTTPException(
            status_code=400,
            detail=f"File is too small or corrupted for declared {ext} media format."
        )

    valid = False
    if ext in (".jpg", ".jpeg"):
        valid = header.startswith(b"\xff\xd8\xff")
    elif ext == ".png":
        valid = header.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext == ".webp":
        valid = len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP"
    elif ext in (".mp4", ".m4v", ".mov"):
        valid = len(header) >= 12 and header[4:8] == b"ftyp"
    elif ext in (".webm", ".mkv"):
        valid = header.startswith(b"\x1a\x45\xdf\xa3")
    elif ext == ".avi":
        valid = len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"AVI "

    if not valid:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid or spoofed media content for {ext} extension."
        )


def validate_and_save_upload(
    upload: UploadFile,
    allowed_extensions: Set[str],
    prefix_len: int = 12,
    max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES
) -> Tuple[Path, str, int, str]:
    """
    Validates extension and magic bytes, enforces byte limit while streaming, and writes safely inside UPLOAD_DIR.
    Returns (saved_path, unique_filename, total_bytes, original_safe_name).
    """
    if not upload or not upload.filename:
        raise HTTPException(status_code=400, detail="No file provided.")

    safe_orig_name, ext = sanitize_filename(upload.filename)
    if ext not in allowed_extensions:
        allowed_str = ", ".join(sorted(allowed_extensions))
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext or 'unknown'}'. Allowed: {allowed_str}"
        )

    unique_filename = f"{secrets.token_hex(prefix_len // 2)}_{safe_orig_name}"
    saved_path = (UPLOAD_DIR / unique_filename).resolve()
    upload_root = UPLOAD_DIR.resolve()
    if not saved_path.is_relative_to(upload_root):
        raise HTTPException(status_code=400, detail="Invalid upload filename.")

    total_bytes = 0
    chunk_size = 1024 * 1024  # 1 MB chunks
    magic_checked = False
    try:
        upload.file.seek(0)
        with open(saved_path, "wb") as out:
            while True:
                chunk = upload.file.read(chunk_size)
                if not chunk:
                    break
                if not magic_checked:
                    try:
                        _validate_media_magic_bytes(chunk[:16], ext)
                    except HTTPException:
                        out.close()
                        if saved_path.exists():
                            saved_path.unlink()
                        raise
                    magic_checked = True
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    out.close()
                    if saved_path.exists():
                        saved_path.unlink()
                    max_mb = max_bytes // (1024 * 1024)
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds maximum allowed upload size of {max_mb} MB."
                    )
                out.write(chunk)
    except HTTPException:
        raise
    except Exception:
        if saved_path.exists():
            saved_path.unlink()
        raise HTTPException(status_code=400, detail="Failed to store uploaded file safely.")
    finally:
        try:
            upload.file.close()
        except Exception:
            pass

    if total_bytes == 0:
        if saved_path.exists():
            saved_path.unlink()
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    return saved_path, unique_filename, total_bytes, safe_orig_name


def resolve_upload_path(raw_path: Optional[str]) -> Optional[Path]:
    """Confines existing local video path references strictly inside UPLOAD_DIR."""
    if not raw_path:
        return None
    try:
        candidate = Path(raw_path).resolve()
        upload_root = UPLOAD_DIR.resolve()
        if not candidate.is_relative_to(upload_root):
            return None
        return candidate
    except Exception:
        return None


def is_safe_media_reference(raw_path: Optional[str]) -> bool:
    """Validates either a local UPLOAD_DIR path or a safe r2://uploads/... URI."""
    if not raw_path:
        return False
    from backend.r2_storage import r2_storage
    if r2_storage.is_r2_uri(raw_path):
        return True
    return resolve_upload_path(raw_path) is not None


def sanitize_account_for_client(acc: Dict[str, Any]) -> Dict[str, Any]:
    """Strips OAuth access tokens and secret token payloads before sending to browser."""
    safe = dict(acc)
    has_token = bool(safe.pop("access_token", None))
    has_file = bool(safe.pop("token_file", None))
    safe["has_token"] = has_token or has_file

    meta = safe.get("metadata")
    if isinstance(meta, dict):
        clean_meta = {
            k: v for k, v in meta.items()
            if k not in ("token_payload", "access_token", "refresh_token", "client_secret")
        }
        safe["metadata"] = clean_meta
    return safe


def sanitize_accounts_map(accounts: Dict[str, List[Dict[str, Any]]]) -> Dict[str, List[Dict[str, Any]]]:
    """Sanitizes every platform list inside load_accounts output for API responses."""
    return {
        plat: [sanitize_account_for_client(a) for a in (items or [])]
        for plat, items in (accounts or {}).items()
    }


def sign_oauth_state(prefix: str, user_id: Optional[str] = None) -> str:
    """Creates an HMAC-SHA256 signed OAuth state binding prefix, user_id, and nonce."""
    clean_prefix = re.sub(r"[^a-zA-Z0-9_-]+", "", prefix or "oauth") or "oauth"
    uid_part = str(user_id) if (user_id and re.fullmatch(r"usr_[a-f0-9]+", str(user_id))) else "anon"
    nonce = secrets.token_hex(8)
    payload = f"{clean_prefix}.{uid_part}.{nonce}"
    sig = hmac.new(get_master_secret().encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    return f"{payload}.{sig}"


def parse_verified_oauth_state(state: Optional[str]) -> Tuple[bool, Optional[str]]:
    """
    Verifies HMAC-signed OAuth state.
    Returns (is_valid, extracted_user_id_or_None).
    """
    if not state or not isinstance(state, str):
        return False, None
    parts = state.split(".")
    if len(parts) != 4:
        return False, None
    prefix, uid_part, nonce, sig = parts
    if not prefix or not nonce or not sig:
        return False, None
    if uid_part != "anon" and not re.fullmatch(r"usr_[a-f0-9]+", uid_part):
        return False, None
    payload = f"{prefix}.{uid_part}.{nonce}"
    expected = hmac.new(get_master_secret().encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    if not hmac.compare_digest(expected, sig):
        return False, None
    return True, (uid_part if uid_part.startswith("usr_") else None)
