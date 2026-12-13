"""
OmniPost - OAuth 2.0 1-Click Social Connection Engine
Provides seamless 1-click connect flows for YouTube (Google OAuth 2.0)
and Facebook & Instagram (Meta Graph API OAuth 2.0).
Eliminates manual developer console navigation for end creators.
"""
import os
import json
import uuid
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Any, Tuple, Optional, List
import requests

from backend.config import (
    BASE_DIR,
    ENV_PATH,
    META_GRAPH_API_VERSION,
    META_BASE_URL,
    META_APP_ID,
    META_APP_SECRET
)
from backend.accounts_manager import AccountsManager
from backend.database import save_account_analytics

TOKENS_DIR = BASE_DIR / "tokens"
TOKENS_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_DIR = BASE_DIR / "config"


class OAuthManager:
    def __init__(self):
        self.accounts_mgr = AccountsManager()

    # =========================================================================
    # CREDENTIALS RESOLVERS
    # =========================================================================
    def get_google_credentials(self) -> Tuple[Optional[str], Optional[str]]:
        """
        Retrieves Google OAuth Client ID & Secret from:
        1. Environment variables (GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET)
        2. client_secrets.json in root or config/
        3. Existing token files in tokens/
        """
        client_id = os.getenv("GOOGLE_CLIENT_ID")
        client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
        if client_id and client_secret:
            return client_id.strip(), client_secret.strip()

        # Check client_secrets.json
        possible_secret_paths = [
            BASE_DIR / "client_secrets.json",
            CONFIG_DIR / "client_secrets.json"
        ]
        for p in possible_secret_paths:
            if p.exists():
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        inst = data.get("installed") or data.get("web") or {}
                        cid = inst.get("client_id")
                        csec = inst.get("client_secret")
                        if cid and csec:
                            return cid.strip(), csec.strip()
                except Exception:
                    pass

        # Check tokens directory
        if TOKENS_DIR.exists():
            for t_file in TOKENS_DIR.glob("*.json"):
                try:
                    with open(t_file, "r", encoding="utf-8") as f:
                        td = json.load(f)
                        cid = td.get("client_id")
                        csec = td.get("client_secret")
                        if cid and csec:
                            return cid.strip(), csec.strip()
                except Exception:
                    pass

        return None, None

    def get_meta_credentials(self) -> Tuple[Optional[str], Optional[str]]:
        """
        Retrieves Meta App ID and App Secret from environment variables or settings.
        """
        app_id = os.getenv("META_APP_ID") or META_APP_ID
        app_secret = os.getenv("META_APP_SECRET") or META_APP_SECRET
        return (app_id.strip() if app_id else None), (app_secret.strip() if app_secret else None)

    def get_instagram_login_credentials(self) -> Tuple[Optional[str], Optional[str]]:
        """
        Retrieves Instagram App ID and Secret for 'Instagram API with Instagram Login'.
        """
        ig_id = os.getenv("INSTAGRAM_APP_ID") or ""
        ig_secret = os.getenv("INSTAGRAM_APP_SECRET") or ""
        return (ig_id.strip() if ig_id else None), (ig_secret.strip() if ig_secret else None)

    def get_oauth_status(self) -> Dict[str, Any]:
        """
        Reports whether 1-Click Connect is ready for Google and Meta.
        """
        g_id, g_sec = self.get_google_credentials()
        m_id, m_sec = self.get_meta_credentials()
        return {
            "google_ready": bool(g_id and g_sec),
            "google_client_id_preview": f"{g_id[:12]}...apps.googleusercontent.com" if g_id else None,
            "meta_ready": bool(m_id and m_sec),
            "meta_app_id_preview": f"{m_id[:6]}***" if m_id else None
        }

    # =========================================================================
    # YOUTUBE (GOOGLE OAUTH 2.0)
    # =========================================================================
    def get_youtube_auth_url(self, redirect_uri: str, state: Optional[str] = None, user_id: Optional[str] = None) -> str:
        client_id, _ = self.get_google_credentials()
        if not client_id:
            raise ValueError(
                "Google OAuth Client ID is missing. Add GOOGLE_CLIENT_ID & GOOGLE_CLIENT_SECRET in Render Environment Variables, or upload client_secrets.json in Settings & Keys."
            )

        scopes = [
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly",
            "https://www.googleapis.com/auth/userinfo.profile"
        ]
        if not state:
            state = f"yt_{user_id or 'default'}_{uuid.uuid4().hex[:8]}"

        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(scopes),
            "access_type": "offline",  # Crucial to receive refresh_token for 24/7 scheduler
            "prompt": "consent",        # Forces refresh_token issuance
            "state": state
        }
        return f"https://accounts.google.com/o/oauth2/v2/auth?{urllib.parse.urlencode(params)}"

    def handle_youtube_callback(self, code: str, redirect_uri: str, user_id: Optional[str] = None) -> Dict[str, Any]:
        client_id, client_secret = self.get_google_credentials()
        if not client_id or not client_secret:
            raise ValueError("Google Client ID or Secret missing.")

        # 1. Exchange authorization code for tokens
        token_url = "https://oauth2.googleapis.com/token"
        token_payload = {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code"
        }
        resp = requests.post(token_url, data=token_payload, timeout=20)
        token_data = resp.json()
        if not resp.ok:
            err_msg = token_data.get("error_description") or token_data.get("error") or "Failed to exchange token"
            raise RuntimeError(f"Google Token Exchange Error: {err_msg}")

        access_token = token_data.get("access_token")
        refresh_token = token_data.get("refresh_token")
        expires_in = int(token_data.get("expires_in") or 3500)
        expiry_iso = (datetime.now(timezone.utc) + timedelta(seconds=max(60, expires_in - 60))).strftime("%Y-%m-%dT%H:%M:%SZ")

        # 2. Fetch Channel profile and details
        channel_url = "https://www.googleapis.com/youtube/v3/channels"
        headers = {"Authorization": f"Bearer {access_token}"}
        ch_resp = requests.get(channel_url, headers=headers, params={"part": "snippet,statistics", "mine": "true"}, timeout=15)
        ch_json = ch_resp.json()

        items = ch_json.get("items", [])
        if not items:
            raise RuntimeError("No YouTube channel found for this Google account.")

        ch = items[0]
        channel_id = ch.get("id")
        snippet = ch.get("snippet", {})
        statistics = ch.get("statistics", {})
        channel_name = snippet.get("title", f"Channel {channel_id}")
        thumbnail_url = snippet.get("thumbnails", {}).get("default", {}).get("url")
        subscribers = int(statistics.get("subscriberCount", 0))
        views = int(statistics.get("viewCount", 0))

        # 3. Store credentials JSON in tokens/
        clean_name = "".join(c if c.isalnum() else "_" for c in channel_name.lower())[:15]
        token_filename = f"yt_{clean_name}_{uuid.uuid4().hex[:6]}.json"
        token_file_path = TOKENS_DIR / token_filename

        stored_token_payload = {
            "token": access_token,
            "refresh_token": refresh_token,
            "token_uri": "https://oauth2.googleapis.com/token",
            "client_id": client_id,
            "client_secret": client_secret,
            "expiry": expiry_iso,
            "scopes": [
                "https://www.googleapis.com/auth/youtube.upload",
                "https://www.googleapis.com/auth/youtube.readonly",
                "https://www.googleapis.com/auth/userinfo.profile"
            ],
            "universe_domain": "googleapis.com",
            "account": ""
        }
        with open(token_file_path, "w", encoding="utf-8") as tf:
            json.dump(stored_token_payload, tf, indent=2)

        # 4. Register in AccountsManager for this specific user (with metadata backup for cloud persistence)
        account_data = {
            "id": channel_id,
            "name": channel_name,
            "token_file": f"tokens/{token_filename}",
            "avatar": thumbnail_url,
            "subscriber_count": subscribers,
            "view_count": views,
            "is_active": True,
            "metadata": {"token_payload": stored_token_payload}
        }
        self.accounts_mgr.add_or_update_account("youtube", account_data, user_id=user_id)

        # 5. Record initial analytics
        save_account_analytics(
            platform="youtube",
            account_id=channel_id,
            account_name=channel_name,
            total_views=views,
            subscribers_or_followers=subscribers,
            user_id=user_id or ""
        )

        return {
            "success": True,
            "platform": "youtube",
            "channel_id": channel_id,
            "channel_name": channel_name,
            "subscribers": subscribers,
            "avatar": thumbnail_url
        }

    # =========================================================================
    # META (FACEBOOK & INSTAGRAM OAUTH 2.0)
    # =========================================================================
    def get_meta_auth_url(self, redirect_uri: str, state: Optional[str] = None, focus: str = "all", user_id: Optional[str] = None) -> str:
        app_id, _ = self.get_meta_credentials()
        if not app_id:
            raise ValueError("Meta App ID is missing. Please set META_APP_ID in .env or Settings.")

        if not state:
            prefix = "meta_ig" if focus == "instagram" else ("meta_fb" if focus == "facebook" else "meta")
            u_part = f"_u_{user_id}" if user_id else ""
            state = f"{prefix}{u_part}_{uuid.uuid4().hex[:8]}"

        # Support Meta 'Facebook Login for Business' / 'Unified Login' Configuration ID
        ig_config_id = (os.getenv("META_IG_CONFIG_ID") or "").strip()
        fb_config_id = (os.getenv("META_LOGIN_CONFIG_ID") or "").strip()
        active_config_id = (ig_config_id or fb_config_id) if focus == "instagram" else fb_config_id

        if active_config_id:
            params = {
                "client_id": app_id,
                "config_id": active_config_id,
                "display": "popup",
                "override_default_response_type": "true",
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "state": state,
                "prompt": "login",
            }
            return f"https://www.facebook.com/dialog/oauth?{urllib.parse.urlencode(params)}"

        # Optional custom scope overrides via env vars
        custom_ig_scopes = (os.getenv("META_IG_SCOPES") or "").strip()

        # Clean Facebook & Meta scopes
        if focus == "facebook":
            scopes = [
                "pages_show_list",
                "pages_read_engagement",
                "pages_manage_posts",
                "public_profile"
            ]
        elif focus == "instagram":
            if custom_ig_scopes:
                scopes = [s.strip() for s in custom_ig_scopes.split(",") if s.strip()]
            else:
                scopes = [
                    "pages_show_list",
                    "pages_read_engagement",
                    "pages_manage_posts",
                    "instagram_basic",
                    "instagram_content_publish",
                    "public_profile"
                ]
        else:
            scopes = [
                "pages_show_list",
                "pages_read_engagement",
                "pages_manage_posts",
                "public_profile"
            ]

        params = {
            "client_id": app_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": ",".join(scopes),
            "state": state
        }
        return f"https://www.facebook.com/{META_GRAPH_API_VERSION}/dialog/oauth?{urllib.parse.urlencode(params)}"

    def handle_meta_callback(self, code: str, redirect_uri: str, user_id: Optional[str] = None) -> Dict[str, Any]:
        app_id, app_secret = self.get_meta_credentials()
        if not app_id or not app_secret:
            raise ValueError("Meta App ID or Secret missing.")

        # 1. Exchange code for short-lived User Access Token
        token_url = f"{META_BASE_URL}/oauth/access_token"
        params = {
            "client_id": app_id,
            "client_secret": app_secret,
            "redirect_uri": redirect_uri,
            "code": code
        }
        res = requests.get(token_url, params=params, timeout=15)
        data = res.json()
        if (not res.ok or "error" in data) and "redirect_uri" in str(data.get("error", "")):
            fallback_params = {k: v for k, v in params.items() if k != "redirect_uri"}
            res = requests.get(token_url, params=fallback_params, timeout=15)
            data = res.json()
        if not res.ok or "error" in data:
            err_msg = data.get("error", {}).get("message") if isinstance(data.get("error"), dict) else str(data.get("error"))
            raise RuntimeError(f"Meta Token Exchange Error: {err_msg}")

        short_user_token = data.get("access_token")

        # 2. Exchange for 60-day Long-Lived User Access Token (without overwriting global .env)
        long_lived_token = self.accounts_mgr.exchange_for_long_lived_token(short_user_token, persist_to_env=False)

        # 3. Synchronize Facebook Pages and linked Instagram accounts for this specific user
        sync_result = self.accounts_mgr.sync_meta_accounts(user_access_token=long_lived_token, user_id=user_id)

        return {
            "success": True,
            "platform": "meta",
            "facebook_pages_count": sync_result.get("synced_facebook_pages", 0),
            "instagram_accounts_count": sync_result.get("synced_instagram_accounts", 0),
            "granted_permissions": sync_result.get("granted_permissions", []),
            "accounts": sync_result.get("accounts", {})
        }

    # =========================================================================
    # DIRECT INSTAGRAM API WITH INSTAGRAM LOGIN (graph.instagram.com)
    # =========================================================================
    def get_instagram_auth_url(self, redirect_uri: str, state: Optional[str] = None, user_id: Optional[str] = None) -> str:
        ig_app_id, _ = self.get_instagram_login_credentials()
        if not ig_app_id:
            raise ValueError("INSTAGRAM_APP_ID is not configured.")

        if not state:
            u_part = f"_u_{user_id}" if user_id else ""
            state = f"igdirect{u_part}_{uuid.uuid4().hex[:8]}"

        params = {
            "enable_fb_login": "0",
            "force_authentication": "1",
            "client_id": ig_app_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "instagram_business_basic,instagram_business_content_publish",
            "state": state
        }
        return f"https://www.instagram.com/oauth/authorize?{urllib.parse.urlencode(params)}"

    def handle_instagram_callback(self, code: str, redirect_uri: str, user_id: Optional[str] = None) -> Dict[str, Any]:
        ig_app_id, ig_app_secret = self.get_instagram_login_credentials()
        if not ig_app_id or not ig_app_secret:
            raise ValueError("INSTAGRAM_APP_ID or INSTAGRAM_APP_SECRET missing.")

        # 1. Exchange code for short-lived Instagram User Access Token (POST form-encoded)
        clean_code = code.rstrip("#_")
        token_resp = requests.post(
            "https://api.instagram.com/oauth/access_token",
            data={
                "client_id": ig_app_id,
                "client_secret": ig_app_secret,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
                "code": clean_code
            },
            timeout=15
        )
        token_data = token_resp.json()
        if not token_resp.ok or "error_type" in token_data or "error_message" in token_data:
            err_msg = token_data.get("error_message") or str(token_data)
            raise RuntimeError(f"Instagram Token Exchange Error: {err_msg}")

        short_token = token_data.get("access_token")
        ig_user_id = str(token_data.get("user_id", ""))

        # 2. Exchange for 60-day Long-Lived Instagram Token
        long_token = short_token
        try:
            ll_resp = requests.get(
                "https://graph.instagram.com/access_token",
                params={
                    "grant_type": "ig_exchange_token",
                    "client_secret": ig_app_secret,
                    "access_token": short_token
                },
                timeout=15
            )
            ll_data = ll_resp.json()
            if ll_resp.ok and ll_data.get("access_token"):
                long_token = ll_data["access_token"]
        except Exception:
            pass

        # 3. Fetch profile details from graph.instagram.com
        profile_resp = requests.get(
            "https://graph.instagram.com/v21.0/me",
            params={
                "fields": "user_id,id,username,name,profile_picture_url,followers_count,account_type",
                "access_token": long_token
            },
            timeout=15
        )
        prof = profile_resp.json()
        final_ig_id = str(prof.get("user_id") or prof.get("id") or ig_user_id)
        username = prof.get("username") or f"ig_{final_ig_id}"
        avatar_url = prof.get("profile_picture_url", "")
        followers = int(prof.get("followers_count", 0) or 0)

        ig_account_data = {
            "id": final_ig_id,
            "name": f"@{username}",
            "access_token": long_token,
            "avatar": avatar_url,
            "subscriber_count": followers,
            "is_active": True,
            "metadata": {
                "auth_type": "instagram_login",
                "api_host": "https://graph.instagram.com/v21.0",
                "account_type": prof.get("account_type", "")
            }
        }
        self.accounts_mgr.add_or_update_account("instagram", ig_account_data, user_id=user_id)

        save_account_analytics(
            platform="instagram",
            account_id=final_ig_id,
            account_name=f"@{username}",
            total_views=0,
            total_likes=0,
            total_comments=0,
            subscribers_or_followers=followers,
            user_id=user_id or ""
        )

        return {
            "success": True,
            "platform": "instagram",
            "ig_id": final_ig_id,
            "username": f"@{username}",
            "followers": followers
        }


# Global Singleton instance
oauth_manager = OAuthManager()
