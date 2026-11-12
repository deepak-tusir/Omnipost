import json
import os
import re
from pathlib import Path
from typing import Dict, List, Any, Optional
import requests

from backend.config import (
    BASE_DIR,
    ENV_PATH,
    META_BASE_URL,
    META_APP_ID,
    META_APP_SECRET,
    META_USER_ACCESS_TOKEN,
    FACEBOOK_PAGE_ID,
    FACEBOOK_PAGE_ACCESS_TOKEN,
    INSTAGRAM_BUSINESS_ACCOUNT_ID,
    CREATOR_HANDLE
)
from dotenv import set_key

CONFIG_DIR = BASE_DIR / "config"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
ACCOUNTS_FILE = CONFIG_DIR / "accounts.json"
TOKENS_DIR = BASE_DIR / "tokens"
TOKENS_DIR.mkdir(parents=True, exist_ok=True)


def _init_default_accounts() -> Dict[str, List[Dict[str, Any]]]:
    """
    Initializes accounts from existing .env variables if available.
    """
    accounts = {
        "youtube": [],
        "facebook": [],
        "instagram": []
    }

    # Seed initial YouTube channel if token/secrets exist
    token_file = BASE_DIR / "token.json"
    accounts["youtube"].append({
        "id": "yt_default",
        "name": f"{CREATOR_HANDLE} (Main Channel)",
        "token_file": str(token_file.relative_to(BASE_DIR)) if token_file.exists() else "token.json",
        "is_active": True
    })

    # Seed initial Facebook Page if in .env
    if FACEBOOK_PAGE_ID and FACEBOOK_PAGE_ACCESS_TOKEN:
        accounts["facebook"].append({
            "id": FACEBOOK_PAGE_ID,
            "name": f"{CREATOR_HANDLE} (Facebook Page)",
            "access_token": FACEBOOK_PAGE_ACCESS_TOKEN,
            "is_active": True
        })

    # Seed initial Instagram Account if in .env
    if INSTAGRAM_BUSINESS_ACCOUNT_ID:
        token = FACEBOOK_PAGE_ACCESS_TOKEN or META_USER_ACCESS_TOKEN
        accounts["instagram"].append({
            "id": INSTAGRAM_BUSINESS_ACCOUNT_ID,
            "name": f"{CREATOR_HANDLE} (Instagram)",
            "access_token": token,
            "is_active": True
        })

    return accounts


class AccountsManager:
    def __init__(self):
        self.file_path = ACCOUNTS_FILE
        if not self.file_path.exists():
            default_data = _init_default_accounts()
            self.save_accounts(default_data)

    def load_accounts(self) -> Dict[str, List[Dict[str, Any]]]:
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return {
                    "youtube": data.get("youtube", []),
                    "facebook": data.get("facebook", []),
                    "instagram": data.get("instagram", [])
                }
        except Exception as e:
            print(f"[AccountsManager] Error loading accounts.json: {e}")
            return _init_default_accounts()

    def save_accounts(self, data: Dict[str, List[Dict[str, Any]]]):
        with open(self.file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def get_account(self, platform: str, account_id: str) -> Optional[Dict[str, Any]]:
        accounts = self.load_accounts()
        for item in accounts.get(platform, []):
            if item.get("id") == account_id:
                return item
        return None

    def add_or_update_account(self, platform: str, account_data: Dict[str, Any]):
        accounts = self.load_accounts()
        platform_list = accounts.setdefault(platform, [])
        
        # Check if already exists
        exists = False
        for i, acc in enumerate(platform_list):
            if acc.get("id") == account_data.get("id"):
                platform_list[i] = account_data
                exists = True
                break

        if not exists:
            platform_list.append(account_data)

        self.save_accounts(accounts)

    def delete_account(self, platform: str, account_id: str) -> bool:
        accounts = self.load_accounts()
        platform_list = accounts.get(platform, [])
        initial_len = len(platform_list)
        accounts[platform] = [acc for acc in platform_list if acc.get("id") != account_id]
        if len(accounts[platform]) != initial_len:
            self.save_accounts(accounts)
            return True
        return False

    def exchange_for_long_lived_token(self, short_token: str) -> str:
        app_id = os.getenv("META_APP_ID") or META_APP_ID
        app_secret = os.getenv("META_APP_SECRET") or META_APP_SECRET
        if not app_id or not app_secret:
            return short_token
        try:
            url = f"{META_BASE_URL}/oauth/access_token"
            params = {
                "grant_type": "fb_exchange_token",
                "client_id": app_id,
                "client_secret": app_secret,
                "fb_exchange_token": short_token
            }
            res = requests.get(url, params=params, timeout=15)
            data = res.json()
            if "access_token" in data:
                long_lived = data["access_token"]
                set_key(str(ENV_PATH), "META_USER_ACCESS_TOKEN", long_lived)
                os.environ["META_USER_ACCESS_TOKEN"] = long_lived
                print("[AccountsManager] Successfully exchanged short-lived token for 60-day Long-Lived Token!")
                return long_lived
        except Exception as e:
            print(f"[AccountsManager] Token exchange warning: {e}")
        return short_token

    def sync_meta_accounts(self, user_access_token: Optional[str] = None) -> Dict[str, Any]:
        """
        Auto-discovers ALL Facebook Pages and ALL connected Instagram Business
        accounts from Meta Graph API using the user/system token.
        Automatically converts to Long-Lived Token if META_APP_SECRET is set!
        """
        raw_token = user_access_token or os.getenv("META_USER_ACCESS_TOKEN") or META_USER_ACCESS_TOKEN or FACEBOOK_PAGE_ACCESS_TOKEN
        if not raw_token:
            raise ValueError(
                "No Meta User Access Token found. Provide one in .env or pass it to sync."
            )

        token = self.exchange_for_long_lived_token(raw_token)

        url = f"{META_BASE_URL}/me/accounts"
        params = {
            "fields": "id,name,access_token,instagram_business_account{id,username}",
            "access_token": token,
            "limit": 100
        }

        res = requests.get(url, params=params, timeout=30)
        data = res.json()

        if "error" in data:
            raise RuntimeError(f"Meta Sync Error: {data['error'].get('message', data['error'])}")

        pages_found = data.get("data", [])
        synced_fb = 0
        synced_ig = 0

        accounts = self.load_accounts()
        fb_list = accounts.setdefault("facebook", [])
        ig_list = accounts.setdefault("instagram", [])

        for page in pages_found:
            page_id = page.get("id")
            page_name = page.get("name")
            page_token = page.get("access_token")

            # Update or Add Facebook Page
            fb_item = next((item for item in fb_list if item.get("id") == page_id), None)
            if fb_item:
                fb_item["name"] = page_name
                fb_item["access_token"] = page_token
            else:
                fb_list.append({
                    "id": page_id,
                    "name": page_name,
                    "access_token": page_token,
                    "is_active": True
                })
            synced_fb += 1

            # Check for linked Instagram Account
            ig_data = page.get("instagram_business_account")
            if ig_data:
                ig_id = ig_data.get("id")
                ig_username = ig_data.get("username", f"ig_{ig_id}")
                
                ig_item = next((item for item in ig_list if item.get("id") == ig_id), None)
                if ig_item:
                    ig_item["name"] = f"@{ig_username}"
                    ig_item["access_token"] = page_token
                else:
                    ig_list.append({
                        "id": ig_id,
                        "name": f"@{ig_username}",
                        "access_token": page_token,
                        "is_active": True
                    })
                synced_ig += 1

        # Also auto-refresh any business-owned pages not directly listed in /me/accounts
        found_page_ids = {str(p.get("id")) for p in pages_found}
        for fb_item in fb_list:
            p_id = str(fb_item.get("id"))
            if p_id not in found_page_ids:
                try:
                    p_res = requests.get(
                        f"{META_BASE_URL}/{p_id}?fields=id,name,access_token,instagram_business_account&access_token={token}",
                        timeout=15
                    )
                    if p_res.ok:
                        p_data = p_res.json()
                        if p_data.get("access_token"):
                            fb_item["access_token"] = p_data["access_token"]
                            if p_data.get("name"):
                                fb_item["name"] = p_data["name"]
                            synced_fb += 1
                except Exception as pe:
                    print(f"[AccountsManager] Refresh warning for business page {p_id}: {pe}")

        self.save_accounts(accounts)
        return {
            "success": True,
            "synced_facebook_pages": synced_fb,
            "synced_instagram_accounts": synced_ig,
            "accounts": accounts
        }

    def add_facebook_page_by_id(self, page_id: str) -> Dict[str, Any]:
        """
        Directly fetches access token and details for a specific Page ID
        (crucial for Business Portfolio-owned pages that aren't listed in /me/accounts).
        """
        raw_token = os.getenv("META_USER_ACCESS_TOKEN") or META_USER_ACCESS_TOKEN
        if not raw_token:
            raise ValueError("No Meta User Access Token configured in Settings.")

        token = self.exchange_for_long_lived_token(raw_token)
        clean_id = page_id.strip()
        url = f"{META_BASE_URL}/{clean_id}"
        params = {
            "fields": "id,name,access_token,instagram_business_account{id,username}",
            "access_token": token
        }
        res = requests.get(url, params=params, timeout=15)
        data = res.json()

        if "error" in data:
            raise RuntimeError(f"Meta Page Error: {data['error'].get('message', data['error'])}")

        page_name = data.get("name", f"Page {clean_id}")
        page_token = data.get("access_token")
        if not page_token:
            raise RuntimeError(f"Could not retrieve Page Access Token for '{page_name}'. Ensure your user profile has 'Manage Page' or 'Full control' access.")

        page_data = {
            "id": str(data.get("id")),
            "name": page_name,
            "access_token": page_token,
            "is_active": True
        }
        self.add_or_update_account("facebook", page_data)

        # Also register Instagram account if linked to this Page
        ig_data = data.get("instagram_business_account")
        if ig_data:
            self.add_or_update_account("instagram", {
                "id": str(ig_data.get("id")),
                "name": f"@{ig_data.get('username')}",
                "access_token": page_token,
                "is_active": True
            })

        return {"success": True, "page": page_data}
