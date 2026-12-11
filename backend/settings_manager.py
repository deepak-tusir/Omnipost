import os
import json
from pathlib import Path
from typing import Dict, Any
from dotenv import set_key, load_dotenv

from backend.config import (
    BASE_DIR,
    ENV_PATH,
    CREATOR_HANDLE,
    META_APP_ID,
    YOUTUBE_CLIENT_SECRETS_FILE
)


ALLOWED_ENV_KEYS = {
    "META_APP_ID",
    "META_APP_SECRET",
    "META_USER_ACCESS_TOKEN",
    "META_IG_CONFIG_ID",
    "META_LOGIN_CONFIG_ID",
    "CREATOR_HANDLE",
    "PUBLIC_BASE_URL",
    "YOUTUBE_DEFAULT_PRIVACY",
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
}


def get_current_settings() -> Dict[str, Any]:
    load_dotenv(dotenv_path=ENV_PATH, override=True)
    
    meta_token = os.getenv("META_USER_ACCESS_TOKEN", "")
    masked_token = ""
    if meta_token:
        masked_token = f"{meta_token[:10]}...{meta_token[-6:]}" if len(meta_token) > 16 else "********"

    meta_secret = os.getenv("META_APP_SECRET", "")
    masked_meta_secret = f"{meta_secret[:4]}****{meta_secret[-4:]}" if len(meta_secret) > 10 else ("********" if meta_secret else "")

    gemini_key = os.getenv("GEMINI_API_KEY", "")
    masked_gemini = f"{gemini_key[:6]}...{gemini_key[-4:]}" if len(gemini_key) > 10 else ("Configured" if gemini_key else "")

    openai_key = os.getenv("OPENAI_API_KEY", "")
    masked_openai = f"{openai_key[:6]}...{openai_key[-4:]}" if len(openai_key) > 10 else ("Configured" if openai_key else "")

    has_yt_secrets = YOUTUBE_CLIENT_SECRETS_FILE.is_file()

    return {
        "creator_handle": os.getenv("CREATOR_HANDLE", "@dot.deepax"),
        "meta_app_id": os.getenv("META_APP_ID", ""),
        "has_meta_secret": bool(meta_secret),
        "meta_secret_masked": masked_meta_secret,
        "has_meta_token": bool(meta_token),
        "meta_token_masked": masked_token,
        "has_youtube_secrets": has_yt_secrets,
        "youtube_default_privacy": os.getenv("YOUTUBE_DEFAULT_PRIVACY", "public"),
        "public_base_url": os.getenv("PUBLIC_BASE_URL", ""),
        "has_gemini_key": bool(gemini_key),
        "gemini_key_masked": masked_gemini,
        "has_openai_key": bool(openai_key),
        "openai_key_masked": masked_openai
    }


def update_env_settings(updates: Dict[str, str]) -> Dict[str, Any]:
    if not ENV_PATH.exists():
        ENV_PATH.touch()

    for key, value in updates.items():
        if key not in ALLOWED_ENV_KEYS:
            raise ValueError(f"Setting '{key}' cannot be modified via API.")
        if value is not None:
            clean_val = str(value).strip()
            set_key(str(ENV_PATH), key, clean_val)
            os.environ[key] = clean_val

    load_dotenv(dotenv_path=ENV_PATH, override=True)
    return get_current_settings()


def save_uploaded_client_secrets(file_content: bytes) -> Dict[str, Any]:
    """
    Validates and saves the uploaded Google Cloud OAuth JSON file
    directly as client_secrets.json in the project root.
    """
    try:
        data = json.loads(file_content.decode("utf-8"))
    except Exception as e:
        raise ValueError(f"Invalid JSON file: {str(e)}")

    if "installed" not in data and "web" not in data:
        raise ValueError("JSON file does not appear to be a valid Google OAuth Client ID file.")

    target_file = BASE_DIR / "client_secrets.json"
    with open(target_file, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    return {
        "success": True,
        "message": "client_secrets.json uploaded and configured successfully!"
    }
