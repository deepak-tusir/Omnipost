import json
import os
import re
import urllib.parse
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
import requests
from dotenv import set_key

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
from backend.database import (
    db_save_social_account,
    db_get_user_social_accounts,
    db_get_social_account,
    db_delete_user_social_account,
    db_count_social_accounts,
    db_save_user_meta_token,
    db_get_user_meta_token,
    list_users
)

CONFIG_DIR = BASE_DIR / "config"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
ACCOUNTS_FILE = CONFIG_DIR / "accounts.json"
TOKENS_DIR = BASE_DIR / "tokens"
TOKENS_DIR.mkdir(parents=True, exist_ok=True)


def _init_default_accounts() -> Dict[str, List[Dict[str, Any]]]:
    """Initializes default placeholder accounts if needed."""
    accounts = {
        "youtube": [],
        "facebook": [],
        "instagram": []
    }
    return accounts


class AccountsManager:
    def __init__(self):
        self.file_path = ACCOUNTS_FILE

    def _get_default_admin_id(self) -> Optional[str]:
        """Returns the primary user/admin ID from the users table."""
        try:
            users = list_users()
            if users:
                for u in users:
                    if u.get("role") == "admin":
                        return u["id"]
                return users[0]["id"]
        except Exception:
            pass
        return None

    def _migrate_legacy_to_admin(self, admin_id: str):
        """Migrates legacy config/accounts.json into SQLite for the primary admin."""
        if not self.file_path.exists():
            return
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            
            for platform in ["youtube", "facebook", "instagram"]:
                for acc in data.get(platform, []):
                    if acc.get("id"):
                        db_save_social_account(user_id=admin_id, platform=platform, account_data=acc)
            print(f"[AccountsManager] Successfully migrated legacy accounts to admin user '{admin_id}'.")
        except Exception as e:
            print(f"[AccountsManager] Legacy migration warning: {e}")

    def load_accounts(self, user_id: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
        """
        Loads connected social accounts.
        If user_id is provided, returns ONLY that user's private social accounts.
        If no user_id is provided, falls back to default admin or empty list.
        """
        effective_user_id = user_id or self._get_default_admin_id()

        if effective_user_id:
            # Check if this user has any accounts
            user_accs = db_get_user_social_accounts(effective_user_id)
            total_user_accs = sum(len(lst) for lst in user_accs.values())

            # Check if we need to auto-migrate legacy accounts to the primary admin
            if total_user_accs == 0 and db_count_social_accounts() == 0:
                admin_id = self._get_default_admin_id()
                if effective_user_id == admin_id:
                    self._migrate_legacy_to_admin(admin_id)
                    user_accs = db_get_user_social_accounts(effective_user_id)

            return user_accs

        # Fallback if no user exists at all in the system yet
        return {"youtube": [], "facebook": [], "instagram": []}

    def save_accounts(self, data: Dict[str, List[Dict[str, Any]]], user_id: Optional[str] = None):
        """Saves accounts for a specific user into SQLite."""
        effective_user_id = user_id or self._get_default_admin_id()
        if not effective_user_id:
            return

        for platform, items in data.items():
            for item in items:
                db_save_social_account(user_id=effective_user_id, platform=platform, account_data=item)

    def get_account(self, platform: str, account_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieves a specific connected social account by ID and platform (optionally scoped to user)."""
        return db_get_social_account(platform=platform, account_id=account_id, user_id=user_id)

    def add_or_update_account(self, platform: str, account_data: Dict[str, Any], user_id: Optional[str] = None):
        """Adds or updates a social account scoped strictly to a specific user."""
        effective_user_id = user_id or self._get_default_admin_id()
        if not effective_user_id:
            raise ValueError("Cannot register social account without an authenticated user.")

        db_save_social_account(user_id=effective_user_id, platform=platform, account_data=account_data)

    def delete_account(self, platform: str, account_id: str, user_id: Optional[str] = None) -> bool:
        """Deletes a social account belonging to a specific user."""
        effective_user_id = user_id or self._get_default_admin_id()
        if not effective_user_id:
            return False

        return db_delete_user_social_account(user_id=effective_user_id, platform=platform, account_id=account_id)

    def exchange_for_long_lived_token(self, short_token: str, persist_to_env: bool = True) -> str:
        """Exchanges short-lived Meta user access token for a 60-day long-lived token."""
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
                if persist_to_env:
                    try:
                        if ENV_PATH.exists():
                            set_key(str(ENV_PATH), "META_USER_ACCESS_TOKEN", long_lived)
                        os.environ["META_USER_ACCESS_TOKEN"] = long_lived
                    except Exception:
                        pass
                print("[AccountsManager] Successfully exchanged short-lived token for 60-day Long-Lived Token!")
                return long_lived
        except Exception as e:
            print(f"[AccountsManager] Token exchange warning: {e}")
        return short_token

    @staticmethod
    def _normalize_page_identifier(raw_input: str) -> str:
        """Extracts a Facebook Page numeric ID or username slug from a raw ID or facebook.com URL."""
        val = (raw_input or "").strip()
        if not val:
            return ""
        if "facebook.com" in val.lower() or "fb.com" in val.lower():
            if not val.startswith(("http://", "https://")):
                val = f"https://{val}"
            parsed = urllib.parse.urlparse(val)
            qs = urllib.parse.parse_qs(parsed.query)
            if qs.get("id"):
                return qs["id"][0].strip()
            parts = [p for p in parsed.path.split("/") if p and p.lower() not in ("pages", "p", "pg")]
            if parts:
                # URLs like /pages/PageName/1234567890 -> prefer trailing numeric ID if present
                for seg in reversed(parts):
                    if seg.isdigit():
                        return seg
                return parts[0].strip()
        return val.strip("/")

    def _fetch_paginated_graph_list(
        self,
        url: str,
        params: Dict[str, Any],
        timeout: int = 15,
        max_pages: int = 10
    ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        """Follows Graph API paging.next links so large or sparse page lists are never truncated."""
        items: List[Dict[str, Any]] = []
        next_url: Optional[str] = url
        next_params: Optional[Dict[str, Any]] = dict(params or {})

        for _ in range(max_pages):
            if not next_url:
                break
            res = requests.get(next_url, params=next_params, timeout=timeout)
            data = res.json()
            if "error" in data:
                err_obj = data["error"]
                err_msg = err_obj.get("message", str(err_obj)) if isinstance(err_obj, dict) else str(err_obj)
                if not items:
                    return items, err_msg
                break
            items.extend(data.get("data", []) or [])
            next_url = (data.get("paging") or {}).get("next")
            next_params = None  # paging.next already includes cursor & access_token
        return items, None

    def _discover_business_portfolio_pages(self, token: str, page_fields: str) -> List[Dict[str, Any]]:
        """Fetches Facebook Pages held inside Business Portfolios (/me/businesses -> owned_pages/client_pages)."""
        discovered: List[Dict[str, Any]] = []
        try:
            biz_items, _ = self._fetch_paginated_graph_list(
                f"{META_BASE_URL}/me/businesses",
                {"fields": "id,name", "access_token": token, "limit": 50},
                timeout=12,
                max_pages=5
            )
            for biz in biz_items:
                biz_id = biz.get("id")
                if not biz_id:
                    continue
                for edge in ("owned_pages", "client_pages"):
                    try:
                        edge_pages, _ = self._fetch_paginated_graph_list(
                            f"{META_BASE_URL}/{biz_id}/{edge}",
                            {"fields": page_fields, "access_token": token, "limit": 100},
                            timeout=12,
                            max_pages=5
                        )
                        discovered.extend(edge_pages)
                    except Exception:
                        pass
        except Exception:
            pass
        return discovered

    def sync_meta_accounts(self, user_access_token: Optional[str] = None, user_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Auto-discovers ALL Facebook Pages and ALL connected Instagram Business
        accounts from Meta Graph API using the user/system token.
        Associates discovered accounts strictly with user_id!
        """
        effective_user_id = user_id or self._get_default_admin_id()
        if not effective_user_id:
            raise ValueError("Cannot sync Meta accounts without an active user.")

        raw_token = (
            user_access_token
            or db_get_user_meta_token(effective_user_id)
            or os.getenv("META_USER_ACCESS_TOKEN")
            or META_USER_ACCESS_TOKEN
            or FACEBOOK_PAGE_ACCESS_TOKEN
        )
        if not raw_token:
            raise ValueError(
                "No Meta User Access Token found. Please click 'Connect Facebook Page' above first or add a token in Settings."
            )

        token = self.exchange_for_long_lived_token(raw_token, persist_to_env=(user_access_token is None))
        db_save_user_meta_token(effective_user_id, token)

        page_fields = "id,name,access_token,instagram_business_account{id,username},connected_instagram_account{id,username}"
        url = f"{META_BASE_URL}/me/accounts"
        pages_found, pages_error = self._fetch_paginated_graph_list(
            url,
            {"fields": page_fields, "access_token": token, "limit": 100},
            timeout=30
        )

        # Fallback if a Graph version or permission rejects connected_instagram_account
        if pages_error and "connected_instagram_account" in pages_error:
            page_fields = "id,name,access_token,instagram_business_account{id,username}"
            pages_found, pages_error = self._fetch_paginated_graph_list(
                url,
                {"fields": page_fields, "access_token": token, "limit": 100},
                timeout=30
            )
        synced_fb = 0
        synced_ig = 0
        discovered_fb_ids = set()
        discovered_ig_ids = set()

        def _save_page_and_linked_ig(page_obj: Dict[str, Any], fallback_token: Optional[str] = None):
            nonlocal synced_fb, synced_ig
            p_id = str(page_obj.get("id") or "")
            if not p_id:
                return
            p_name = page_obj.get("name") or f"Page {p_id}"
            p_token = page_obj.get("access_token") or fallback_token
            if not p_token:
                return

            if p_id not in discovered_fb_ids:
                db_save_social_account(
                    user_id=effective_user_id,
                    platform="facebook",
                    account_data={
                        "id": p_id,
                        "name": p_name,
                        "access_token": p_token,
                        "is_active": True
                    }
                )
                discovered_fb_ids.add(p_id)
                synced_fb += 1

            ig_data = page_obj.get("instagram_business_account") or page_obj.get("connected_instagram_account")
            if ig_data and ig_data.get("id"):
                ig_id = str(ig_data.get("id"))
                ig_username = ig_data.get("username") or f"ig_{ig_id}"
                if ig_id not in discovered_ig_ids:
                    db_save_social_account(
                        user_id=effective_user_id,
                        platform="instagram",
                        account_data={
                            "id": ig_id,
                            "name": f"@{ig_username}",
                            "access_token": p_token,
                            "is_active": True
                        }
                    )
                    discovered_ig_ids.add(ig_id)
                    synced_ig += 1

        for page in pages_found:
            _save_page_and_linked_ig(page)

        # 1b. Query Business Integration SUAT endpoints (Unified Login / Business Portfolio)
        try:
            aig_items, _ = self._fetch_paginated_graph_list(
                f"{META_BASE_URL}/me/assigned_instagram_accounts",
                {
                    "fields": "id,username,profile_picture_url,followers_count",
                    "access_token": token,
                    "limit": 100
                },
                timeout=15
            )
            for ig_obj in aig_items:
                ig_id = str(ig_obj.get("id") or "")
                if not ig_id or ig_id in discovered_ig_ids:
                    continue
                ig_uname = ig_obj.get("username") or f"ig_{ig_id}"
                db_save_social_account(
                    user_id=effective_user_id,
                    platform="instagram",
                    account_data={
                        "id": ig_id,
                        "name": f"@{ig_uname}",
                        "access_token": token,
                        "avatar": ig_obj.get("profile_picture_url", ""),
                        "subscriber_count": int(ig_obj.get("followers_count", 0) or 0),
                        "is_active": True
                    }
                )
                discovered_ig_ids.add(ig_id)
                synced_ig += 1
        except Exception:
            pass

        try:
            ap_items, _ = self._fetch_paginated_graph_list(
                f"{META_BASE_URL}/me/assigned_pages",
                {
                    "fields": page_fields,
                    "access_token": token,
                    "limit": 100
                },
                timeout=15
            )
            for ap_obj in ap_items:
                _save_page_and_linked_ig(ap_obj, fallback_token=token)
        except Exception:
            pass

        # 1c. Discover pages owned/managed inside Business Portfolios (/me/businesses)
        for biz_page in self._discover_business_portfolio_pages(token, page_fields):
            _save_page_and_linked_ig(biz_page)

        # 2. Inspect granted permissions & granular_scopes (discovers Business Portfolio Pages & IG IDs)
        granted_perms = set()
        extra_page_ids = set()
        extra_ig_ids = set()
        try:
            perm_res = requests.get(f"{META_BASE_URL}/me/permissions", params={"access_token": token}, timeout=10)
            if perm_res.ok:
                for p_entry in perm_res.json().get("data", []):
                    if p_entry.get("status") == "granted" and p_entry.get("permission"):
                        granted_perms.add(p_entry["permission"])
        except Exception:
            pass

        app_id = os.getenv("META_APP_ID") or META_APP_ID
        app_secret = os.getenv("META_APP_SECRET") or META_APP_SECRET
        if app_id and app_secret:
            try:
                dbg_res = requests.get(
                    f"{META_BASE_URL}/debug_token",
                    params={"input_token": token, "access_token": f"{app_id}|{app_secret}"},
                    timeout=10
                )
                if dbg_res.ok:
                    dbg_data = dbg_res.json().get("data", {})
                    for gs in dbg_data.get("granular_scopes", []):
                        sc = gs.get("scope", "")
                        t_ids = gs.get("target_ids") or []
                        if sc in ("pages_show_list", "pages_manage_posts", "pages_read_engagement"):
                            extra_page_ids.update(str(tid) for tid in t_ids if tid)
                        elif sc in ("instagram_basic", "instagram_content_publish"):
                            extra_ig_ids.update(str(tid) for tid in t_ids if tid)
            except Exception:
                pass

        # Also check existing Facebook pages in DB (like manually added Business Portfolio pages)
        existing_accs = self.load_accounts(user_id=effective_user_id)
        for ex_fb in existing_accs.get("facebook", []):
            if ex_fb.get("id"):
                extra_page_ids.add(str(ex_fb["id"]))

        for ep_id in sorted(extra_page_ids - discovered_fb_ids):
            try:
                p_res = requests.get(
                    f"{META_BASE_URL}/{ep_id}",
                    params={
                        "fields": "id,name,access_token,instagram_business_account{id,username},connected_instagram_account{id,username}",
                        "access_token": token
                    },
                    timeout=10
                )
                if p_res.ok:
                    p_json = p_res.json()
                    if "error" not in p_json and p_json.get("access_token"):
                        _save_page_and_linked_ig(p_json)
            except Exception:
                pass

        # Finally, resolve any direct IG IDs returned in granular_scopes
        for eig_id in sorted(extra_ig_ids - discovered_ig_ids):
            try:
                ig_res = requests.get(
                    f"{META_BASE_URL}/{eig_id}",
                    params={"fields": "id,username", "access_token": token},
                    timeout=10
                )
                if ig_res.ok:
                    ig_json = ig_res.json()
                    if "error" not in ig_json and ig_json.get("id"):
                        ig_uname = ig_json.get("username") or f"ig_{eig_id}"
                        db_save_social_account(
                            user_id=effective_user_id,
                            platform="instagram",
                            account_data={
                                "id": str(ig_json["id"]),
                                "name": f"@{ig_uname}",
                                "access_token": token,
                                "is_active": True
                            }
                        )
                        discovered_ig_ids.add(str(ig_json["id"]))
                        synced_ig += 1
            except Exception:
                pass

        if pages_error and synced_fb == 0 and synced_ig == 0 and not discovered_fb_ids and not discovered_ig_ids:
            raise RuntimeError(f"Meta Sync Error: {pages_error}")

        updated_accounts = self.load_accounts(user_id=effective_user_id)
        return {
            "success": True,
            "synced_facebook_pages": synced_fb,
            "synced_instagram_accounts": synced_ig,
            "granted_permissions": sorted(granted_perms),
            "accounts": updated_accounts
        }

    def add_facebook_page_by_id(self, page_id: str, user_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Directly fetches access token and details for a specific Page ID
        and binds it strictly to the current user.
        """
        effective_user_id = user_id or self._get_default_admin_id()
        if not effective_user_id:
            raise ValueError("Authentication required.")

        raw_token = (
            db_get_user_meta_token(effective_user_id)
            or os.getenv("META_USER_ACCESS_TOKEN")
            or META_USER_ACCESS_TOKEN
        )
        if not raw_token:
            raise ValueError(
                "Please click 'Connect Facebook Page' above first so your Meta session is authorized, or configure META_USER_ACCESS_TOKEN in Settings."
            )

        token = self.exchange_for_long_lived_token(raw_token, persist_to_env=False)
        clean_id = self._normalize_page_identifier(page_id)
        if not clean_id:
            raise ValueError("Please enter a valid Facebook Page ID or Facebook Page URL.")

        page_fields = "id,name,access_token,tasks,instagram_business_account{id,username},connected_instagram_account{id,username}"
        url = f"{META_BASE_URL}/{clean_id}"
        params = {"fields": page_fields, "access_token": token}
        res = requests.get(url, params=params, timeout=15)
        data = res.json()

        if "error" in data and "connected_instagram_account" in str(data.get("error", "")):
            page_fields = "id,name,access_token,tasks,instagram_business_account{id,username}"
            params["fields"] = page_fields
            res = requests.get(url, params=params, timeout=15)
            data = res.json()

        # Fallback: search paginated /me/accounts, /me/assigned_pages, and Business Portfolios
        resolved_id = str(data.get("id") or clean_id)
        if "error" in data or not data.get("access_token"):
            candidate_lists = []
            try:
                me_pages, _ = self._fetch_paginated_graph_list(
                    f"{META_BASE_URL}/me/accounts",
                    {"fields": page_fields, "access_token": token, "limit": 100},
                    timeout=15
                )
                candidate_lists.extend(me_pages)
            except Exception:
                pass
            try:
                assigned_pages, _ = self._fetch_paginated_graph_list(
                    f"{META_BASE_URL}/me/assigned_pages",
                    {"fields": page_fields, "access_token": token, "limit": 100},
                    timeout=15
                )
                for ap in assigned_pages:
                    if not ap.get("access_token"):
                        ap["access_token"] = token
                candidate_lists.extend(assigned_pages)
            except Exception:
                pass
            candidate_lists.extend(self._discover_business_portfolio_pages(token, page_fields))

            for cand in candidate_lists:
                cid = str(cand.get("id") or "")
                cname = str(cand.get("name") or "").strip().lower()
                if (cid and cid in (clean_id, resolved_id)) or (cname and cname == clean_id.lower()):
                    if cand.get("access_token"):
                        data = cand
                        break

        if "error" in data:
            err_msg = data["error"].get("message", data["error"]) if isinstance(data.get("error"), dict) else str(data.get("error"))
            raise RuntimeError(
                f"Meta Page Error: {err_msg}. "
                "Check that you pasted the Page ID (from Facebook Page -> About -> Page Transparency) "
                "AND ticked this Page inside Meta Login -> Edit settings."
            )

        page_name = data.get("name", f"Page {clean_id}")
        page_token = data.get("access_token")
        if not page_token:
            tasks = data.get("tasks") or []
            task_note = f" Current tasks: {', '.join(tasks)}." if tasks else ""
            raise RuntimeError(
                f"Meta did not grant a Page Access Token for '{page_name}' (ID: {data.get('id', clean_id)}).{task_note} "
                "Fix: 1) On Facebook Page -> Settings -> Page Access, confirm your profile has 'Facebook access with full control' (not just Task Access), "
                "and 2) Click 'Connect Facebook Page' above -> 'Edit previous settings' -> make sure '{page_name}' is ticked."
            )

        page_data = {
            "id": str(data.get("id")),
            "name": page_name,
            "access_token": page_token,
            "is_active": True
        }
        db_save_social_account(user_id=effective_user_id, platform="facebook", account_data=page_data)

        # Also register Instagram account if linked to this Page
        ig_data = data.get("instagram_business_account") or data.get("connected_instagram_account")
        ig_account_saved = None
        if ig_data:
            ig_id = str(ig_data.get("id"))
            ig_account_saved = {
                "id": ig_id,
                "name": f"@{ig_data.get('username') or f'ig_{ig_id}'}",
                "access_token": page_token,
                "is_active": True
            }
            db_save_social_account(user_id=effective_user_id, platform="instagram", account_data=ig_account_saved)

        return {"success": True, "page": page_data, "account": page_data, "instagram": ig_account_saved}
