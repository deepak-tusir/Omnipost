import os
from pathlib import Path
from typing import Dict, Any
from dotenv import load_dotenv

# Base directory of the project
BASE_DIR = Path(__file__).resolve().parent.parent

# Load .env file
ENV_PATH = BASE_DIR / ".env"
load_dotenv(dotenv_path=ENV_PATH)

# Server Config
APP_HOST: str = os.getenv("APP_HOST", "0.0.0.0")
APP_PORT: int = int(os.getenv("PORT") or os.getenv("APP_PORT", "8000"))
PUBLIC_BASE_URL: str = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
CREATOR_HANDLE: str = os.getenv("CREATOR_HANDLE", "@dot.deepax")

# YouTube Config
YOUTUBE_CLIENT_SECRETS_FILE: Path = BASE_DIR / os.getenv("YOUTUBE_CLIENT_SECRETS_FILE", "client_secrets.json")
YOUTUBE_TOKEN_FILE: Path = BASE_DIR / os.getenv("YOUTUBE_TOKEN_FILE", "token.json")
YOUTUBE_DEFAULT_PRIVACY: str = os.getenv("YOUTUBE_DEFAULT_PRIVACY", "public").lower()
YOUTUBE_CATEGORY_ID: str = os.getenv("YOUTUBE_CATEGORY_ID", "28")

# Meta Graph API Config
META_GRAPH_API_VERSION: str = os.getenv("META_GRAPH_API_VERSION", "v19.0")
META_BASE_URL: str = f"https://graph.facebook.com/{META_GRAPH_API_VERSION}"

META_APP_ID: str = os.getenv("META_APP_ID", "")
META_APP_SECRET: str = os.getenv("META_APP_SECRET", "")
META_USER_ACCESS_TOKEN: str = os.getenv("META_USER_ACCESS_TOKEN", "")

FACEBOOK_PAGE_ID: str = os.getenv("FACEBOOK_PAGE_ID", "")
FACEBOOK_PAGE_ACCESS_TOKEN: str = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "")

INSTAGRAM_BUSINESS_ACCOUNT_ID: str = os.getenv("INSTAGRAM_BUSINESS_ACCOUNT_ID", "")

# Upload Storage Directory
UPLOAD_DIR: Path = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def get_platform_statuses() -> Dict[str, Dict[str, Any]]:
    """
    Checks configuration status for each platform to give real-time feedback
    in the dashboard UI.
    """
    has_youtube_secrets = YOUTUBE_CLIENT_SECRETS_FILE.is_file()
    has_youtube_token = YOUTUBE_TOKEN_FILE.is_file()
    
    youtube_ready = has_youtube_secrets or has_youtube_token
    youtube_status = "Ready" if has_youtube_token else ("Auth Needed" if has_youtube_secrets else "Missing client_secrets.json")

    fb_ready = bool(FACEBOOK_PAGE_ID and FACEBOOK_PAGE_ACCESS_TOKEN)
    fb_status = "Ready" if fb_ready else "Missing Page ID / Token"

    ig_ready = bool(INSTAGRAM_BUSINESS_ACCOUNT_ID and (FACEBOOK_PAGE_ACCESS_TOKEN or META_USER_ACCESS_TOKEN))
    ig_status = "Ready" if ig_ready else "Missing IG ID / Token"

    return {
        "youtube": {
            "name": "YouTube Shorts",
            "ready": youtube_ready,
            "status": youtube_status,
            "token_cached": has_youtube_token
        },
        "facebook": {
            "name": "Facebook Page Reels",
            "ready": fb_ready,
            "status": fb_status,
            "page_id": FACEBOOK_PAGE_ID or None
        },
        "instagram": {
            "name": "Instagram Reels",
            "ready": ig_ready,
            "status": ig_status,
            "account_id": INSTAGRAM_BUSINESS_ACCOUNT_ID or None,
            "has_public_url": bool(PUBLIC_BASE_URL)
        }
    }
