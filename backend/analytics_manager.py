"""
OmniPost - Analytics Manager & Insights Engine (Module 03)
Aggregates real live performance metrics across YouTube Shorts, Facebook Reels, and Instagram Reels.
Handles social API syncing, engagement rates, top/lowest performers, and cross-platform comparisons.
"""
import io
import os
import csv
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional
import requests

from backend.config import BASE_DIR, META_BASE_URL
from backend.database import (
    list_posts,
    record_post_analytics,
    save_account_analytics,
    list_account_analytics,
    get_analytics_overview,
    get_top_posts_analytics,
    get_lowest_posts_analytics,
    get_cross_platform_comparison,
    save_analytics_snapshot,
    get_analytics_snapshots
)
from backend.accounts_manager import AccountsManager

logger = logging.getLogger(__name__)


class AnalyticsManager:
    def __init__(self):
        self.accounts_mgr = AccountsManager()

    def _get_youtube_access_token(self, yt_account: Dict[str, Any]) -> Optional[str]:
        """Reads or refreshes Google OAuth access token from token file or DB metadata backup."""
        token_rel = yt_account.get("token_file") or ""
        token_path = (BASE_DIR / token_rel) if token_rel else None
        td: Optional[Dict[str, Any]] = None

        if token_path and token_path.exists():
            try:
                with open(token_path, "r", encoding="utf-8") as f:
                    td = json.load(f)
            except Exception:
                td = None

        # Restore from DB metadata if container restarted on ephemeral disk
        if not td:
            meta = yt_account.get("metadata") or {}
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta)
                except Exception:
                    meta = {}
            td = meta.get("token_payload")
            if td and token_path:
                try:
                    token_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(token_path, "w", encoding="utf-8") as f:
                        json.dump(td, f, indent=2)
                except Exception:
                    pass

        if not td:
            return None

        refresh_token = td.get("refresh_token")
        client_id = td.get("client_id") or os.getenv("GOOGLE_CLIENT_ID")
        client_secret = td.get("client_secret") or os.getenv("GOOGLE_CLIENT_SECRET")

        if refresh_token and client_id and client_secret:
            try:
                r = requests.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "refresh_token": refresh_token,
                        "grant_type": "refresh_token"
                    },
                    timeout=10
                )
                if r.ok:
                    new_tok = r.json().get("access_token")
                    if new_tok:
                        td["token"] = new_tok
                        if token_path:
                            try:
                                with open(token_path, "w", encoding="utf-8") as f:
                                    json.dump(td, f, indent=2)
                            except Exception:
                                pass
                        return new_tok
            except Exception:
                pass

        return td.get("token")

    def sync_social_analytics(self, user_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Polls YouTube Data API and Meta Graph API to refresh real subscriber/follower counts,
        channel/page views, likes, comments, and per-video performance metrics for the active user.
        """
        uid_scope = user_id or ""
        accounts = self.accounts_mgr.load_accounts(user_id=user_id)
        sync_results = {
            "synced_at": datetime.now().isoformat(),
            "accounts_synced": 0,
            "posts_synced": 0,
            "errors": []
        }
        sync_lock = threading.Lock()

        def _sync_youtube_account(yt: Dict[str, Any]):
            try:
                ch_id = str(yt.get("id", ""))
                ch_name = yt.get("name", "YouTube Channel")
                subscribers = int(yt.get("subscriber_count", 0) or 0)
                channel_views = int(yt.get("view_count", 0) or 0)
                yt_total_likes = 0
                yt_total_comments = 0
                local_posts_synced = 0

                access_token = self._get_youtube_access_token(yt)
                if access_token:
                    headers = {"Authorization": f"Bearer {access_token}"}
                    ch_resp = requests.get(
                        "https://www.googleapis.com/youtube/v3/channels",
                        headers=headers,
                        params={"part": "snippet,statistics,contentDetails", "mine": "true"},
                        timeout=6
                    )
                    if ch_resp.ok:
                        items = ch_resp.json().get("items", [])
                        if items:
                            stats = items[0].get("statistics", {})
                            subscribers = int(stats.get("subscriberCount", subscribers) or 0)
                            channel_views = int(stats.get("viewCount", channel_views) or 0)
                            uploads_pl = (
                                items[0]
                                .get("contentDetails", {})
                                .get("relatedPlaylists", {})
                                .get("uploads")
                            )

                            if uploads_pl:
                                pl_resp = requests.get(
                                    "https://www.googleapis.com/youtube/v3/playlistItems",
                                    headers=headers,
                                    params={"part": "contentDetails", "playlistId": uploads_pl, "maxResults": 20},
                                    timeout=6
                                )
                                if pl_resp.ok:
                                    vid_ids = [
                                        it.get("contentDetails", {}).get("videoId")
                                        for it in pl_resp.json().get("items", [])
                                        if it.get("contentDetails", {}).get("videoId")
                                    ]
                                    if vid_ids:
                                        v_resp = requests.get(
                                            "https://www.googleapis.com/youtube/v3/videos",
                                            headers=headers,
                                            params={"part": "snippet,statistics", "id": ",".join(vid_ids[:20])},
                                            timeout=6
                                        )
                                        if v_resp.ok:
                                            for vid in v_resp.json().get("items", []):
                                                vid_id = str(vid.get("id", ""))
                                                v_title = vid.get("snippet", {}).get("title", "YouTube Video")
                                                v_stats = vid.get("statistics", {})
                                                v_views = int(v_stats.get("viewCount", 0) or 0)
                                                v_likes = int(v_stats.get("likeCount", 0) or 0)
                                                v_comments = int(v_stats.get("commentCount", 0) or 0)

                                                yt_total_likes += v_likes
                                                yt_total_comments += v_comments

                                                record_post_analytics(
                                                    post_id=f"ext_yt_{vid_id}",
                                                    platform="youtube",
                                                    account_id=ch_id,
                                                    external_video_id=vid_id,
                                                    views=v_views,
                                                    likes=v_likes,
                                                    comments=v_comments,
                                                    shares=0,
                                                    user_id=uid_scope,
                                                    title=v_title
                                                )
                                                local_posts_synced += 1

                save_account_analytics(
                    platform="youtube",
                    account_id=ch_id,
                    account_name=ch_name,
                    total_views=channel_views,
                    total_likes=yt_total_likes,
                    total_comments=yt_total_comments,
                    subscribers_or_followers=subscribers,
                    user_id=uid_scope
                )
                with sync_lock:
                    sync_results["accounts_synced"] += 1
                    sync_results["posts_synced"] += local_posts_synced
            except Exception as e:
                with sync_lock:
                    sync_results["errors"].append(f"YouTube account {yt.get('name')}: {str(e)}")

        def _sync_facebook_account(fb: Dict[str, Any]):
            try:
                page_id = str(fb.get("id", ""))
                page_name = fb.get("name", "Facebook Page")
                token = fb.get("access_token")
                followers = 0
                fb_total_views = 0
                fb_total_likes = 0
                fb_total_comments = 0
                local_posts_synced = 0

                if token and page_id:
                    def _fetch_fb_page():
                        return requests.get(
                            f"{META_BASE_URL}/{page_id}",
                            params={"fields": "followers_count,fan_count", "access_token": token},
                            timeout=6
                        )

                    def _fetch_fb_videos():
                        return requests.get(
                            f"{META_BASE_URL}/{page_id}/videos",
                            params={
                                "fields": "id,title,description,views,likes.summary(true),comments.summary(true),created_time",
                                "limit": 20,
                                "access_token": token
                            },
                            timeout=7
                        )

                    def _fetch_fb_posts():
                        return requests.get(
                            f"{META_BASE_URL}/{page_id}/published_posts",
                            params={
                                "fields": "id,message,shares,likes.summary(true),comments.summary(true),created_time",
                                "limit": 15,
                                "access_token": token
                            },
                            timeout=7
                        )

                    with ThreadPoolExecutor(max_workers=3) as fb_pool:
                        f_page = fb_pool.submit(_fetch_fb_page)
                        f_vids = fb_pool.submit(_fetch_fb_videos)
                        f_posts = fb_pool.submit(_fetch_fb_posts)

                        try:
                            resp = f_page.result()
                            if resp.ok:
                                fb_data = resp.json()
                                followers = int(fb_data.get("followers_count") or fb_data.get("fan_count") or 0)
                        except Exception as fe:
                            logger.warning(f"FB follower sync error for {page_name}: {fe}")

                        synced_ext_ids = set()
                        try:
                            v_resp = f_vids.result()
                            if v_resp.ok:
                                for vid in v_resp.json().get("data", []):
                                    vid_id = str(vid.get("id", ""))
                                    synced_ext_ids.add(vid_id)
                                    v_title = (
                                        vid.get("title")
                                        or (vid.get("description") or "").split("\n")[0][:60]
                                        or f"Facebook Video ({page_name})"
                                    )
                                    v_views = int(vid.get("views", 0) or 0)
                                    v_likes = int(vid.get("likes", {}).get("summary", {}).get("total_count", 0) or 0)
                                    v_comments = int(vid.get("comments", {}).get("summary", {}).get("total_count", 0) or 0)

                                    fb_total_views += v_views
                                    fb_total_likes += v_likes
                                    fb_total_comments += v_comments

                                    record_post_analytics(
                                        post_id=f"ext_fb_{vid_id}",
                                        platform="facebook",
                                        account_id=page_id,
                                        external_video_id=vid_id,
                                        views=v_views,
                                        likes=v_likes,
                                        comments=v_comments,
                                        shares=0,
                                        user_id=uid_scope,
                                        title=v_title
                                    )
                                    local_posts_synced += 1
                        except Exception as ve:
                            logger.warning(f"FB videos sync error for {page_name}: {ve}")

                        try:
                            p_resp = f_posts.result()
                            if p_resp.ok:
                                for fp in p_resp.json().get("data", []):
                                    fp_id = str(fp.get("id", ""))
                                    if fp_id in synced_ext_ids:
                                        continue
                                    fp_title = (fp.get("message") or "").split("\n")[0][:60] or f"Facebook Post ({page_name})"
                                    fp_likes = int(fp.get("likes", {}).get("summary", {}).get("total_count", 0) or 0)
                                    fp_comments = int(fp.get("comments", {}).get("summary", {}).get("total_count", 0) or 0)
                                    fp_shares = int((fp.get("shares") or {}).get("count", 0) or 0)

                                    fb_total_likes += fp_likes
                                    fb_total_comments += fp_comments

                                    record_post_analytics(
                                        post_id=f"ext_fbp_{fp_id}",
                                        platform="facebook",
                                        account_id=page_id,
                                        external_video_id=fp_id,
                                        views=0,
                                        likes=fp_likes,
                                        comments=fp_comments,
                                        shares=fp_shares,
                                        user_id=uid_scope,
                                        title=fp_title
                                    )
                                    local_posts_synced += 1
                        except Exception:
                            pass

                save_account_analytics(
                    platform="facebook",
                    account_id=page_id,
                    account_name=page_name,
                    total_views=fb_total_views,
                    total_likes=fb_total_likes,
                    total_comments=fb_total_comments,
                    subscribers_or_followers=followers,
                    user_id=uid_scope
                )
                with sync_lock:
                    sync_results["accounts_synced"] += 1
                    sync_results["posts_synced"] += local_posts_synced
            except Exception as e:
                with sync_lock:
                    sync_results["errors"].append(f"Facebook page {fb.get('name')}: {str(e)}")

        def _sync_instagram_account(ig: Dict[str, Any]):
            ig_name = ig.get("name") or ig.get("username") or "Instagram Account"
            try:
                ig_id = str(ig.get("id", ""))
                token = ig.get("access_token")
                ig_meta = ig.get("metadata") if isinstance(ig.get("metadata"), dict) else {}
                ig_api_base = (ig_meta.get("api_host") or META_BASE_URL).rstrip("/")
                followers = int(ig.get("subscriber_count") or ig.get("followers_count") or 0)
                ig_total_views = 0
                ig_total_likes = 0
                ig_total_comments = 0
                local_posts_synced = 0

                if token and ig_id:
                    def _fetch_ig_profile():
                        return requests.get(
                            f"{ig_api_base}/{ig_id}",
                            params={"fields": "username,followers_count,media_count", "access_token": token},
                            timeout=6
                        )

                    def _fetch_ig_media():
                        return requests.get(
                            f"{ig_api_base}/{ig_id}/media",
                            params={
                                "fields": "id,caption,like_count,comments_count,media_type,timestamp",
                                "limit": 20,
                                "access_token": token
                            },
                            timeout=7
                        )

                    with ThreadPoolExecutor(max_workers=2) as ig_pool:
                        f_prof = ig_pool.submit(_fetch_ig_profile)
                        f_med = ig_pool.submit(_fetch_ig_media)

                        try:
                            ig_resp = f_prof.result()
                            if ig_resp.ok:
                                igd = ig_resp.json()
                                followers = int(igd.get("followers_count", followers) or 0)
                                if igd.get("username"):
                                    ig_name = f"@{igd['username']}"
                        except Exception:
                            pass

                        media_items = []
                        try:
                            m_resp = f_med.result()
                            if m_resp.ok:
                                media_items = m_resp.json().get("data", [])
                        except Exception:
                            media_items = []

                    # Fetch Reel/Video insights concurrently instead of sequentially
                    insights_map: Dict[str, int] = {}
                    video_mids = [
                        str(med.get("id", ""))
                        for med in media_items
                        if med.get("id") and med.get("media_type") in ("VIDEO", "REELS")
                    ]

                    def _fetch_ig_insight(mid_val: str) -> tuple[str, int]:
                        views_val = 0
                        try:
                            ins_r = requests.get(
                                f"{ig_api_base}/{mid_val}/insights",
                                params={"metric": "plays,reach", "access_token": token},
                                timeout=4
                            )
                            if ins_r.ok:
                                for ins in ins_r.json().get("data", []):
                                    if ins.get("name") in ("plays", "reach"):
                                        vals = ins.get("values") or []
                                        if vals:
                                            views_val = max(views_val, int(vals[0].get("value", 0) or 0))
                        except Exception:
                            pass
                        return mid_val, views_val

                    if video_mids:
                        with ThreadPoolExecutor(max_workers=8) as ins_pool:
                            for mid_val, v_cnt in ins_pool.map(_fetch_ig_insight, video_mids):
                                insights_map[mid_val] = v_cnt

                    for med in media_items:
                        mid = str(med.get("id", ""))
                        cap = (med.get("caption") or "").split("\n")[0][:60] or f"Instagram {med.get('media_type', 'Post')}"
                        m_likes = int(med.get("like_count", 0) or 0)
                        m_comments = int(med.get("comments_count", 0) or 0)
                        m_views = insights_map.get(mid, 0)

                        ig_total_views += m_views
                        ig_total_likes += m_likes
                        ig_total_comments += m_comments

                        record_post_analytics(
                            post_id=f"ext_ig_{mid}",
                            platform="instagram",
                            account_id=ig_id,
                            external_video_id=mid,
                            views=m_views,
                            likes=m_likes,
                            comments=m_comments,
                            shares=0,
                            user_id=uid_scope,
                            title=cap
                        )
                        local_posts_synced += 1

                save_account_analytics(
                    platform="instagram",
                    account_id=ig_id,
                    account_name=ig_name,
                    total_views=ig_total_views,
                    total_likes=ig_total_likes,
                    total_comments=ig_total_comments,
                    subscribers_or_followers=followers,
                    user_id=uid_scope
                )
                with sync_lock:
                    sync_results["accounts_synced"] += 1
                    sync_results["posts_synced"] += local_posts_synced
            except Exception as e:
                with sync_lock:
                    sync_results["errors"].append(f"Instagram {ig_name}: {str(e)}")

        # Run all YouTube, Facebook, and Instagram account syncs concurrently
        tasks = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            for yt in accounts.get("youtube", []):
                tasks.append(pool.submit(_sync_youtube_account, yt))
            for fb in accounts.get("facebook", []):
                tasks.append(pool.submit(_sync_facebook_account, fb))
            for ig in accounts.get("instagram", []):
                tasks.append(pool.submit(_sync_instagram_account, ig))
            for fut in as_completed(tasks):
                pass

        # =====================================================================
        # 4. UPDATE LOCAL OMNIPOST PUBLISHED POSTS TOO
        # =====================================================================
        posts = list_posts(limit=100, user_id=user_id)
        user_account_ids = {
            str(a.get("id"))
            for plist in accounts.values()
            for a in plist
        }
        for p in posts:
            post_id = p["id"]
            results = p.get("results") or {}
            if not isinstance(results, dict):
                continue

            for target_key, res_val in results.items():
                if not isinstance(res_val, dict):
                    continue

                platform = "youtube" if "youtube" in target_key.lower() else ("facebook" if "facebook" in target_key.lower() else "instagram")
                ext_video_id = str(res_val.get("video_id") or res_val.get("id") or "")
                account_id = str(res_val.get("account_id") or "")
                if not account_id and "_" in target_key:
                    account_id = target_key.split("_", 1)[1]
                if user_id and (not account_id or account_id not in user_account_ids):
                    continue

                views = int(res_val.get("views", 0) or 0)
                likes = int(res_val.get("likes", 0) or 0)
                comments = int(res_val.get("comments", 0) or 0)
                shares = int(res_val.get("shares", 0) or 0)

                if platform == "facebook" and ext_video_id:
                    try:
                        page_token = next(
                            (fb.get("access_token") for fb in accounts.get("facebook", []) if str(fb.get("id")) == account_id),
                            None
                        )
                        if page_token:
                            v_resp = requests.get(
                                f"{META_BASE_URL}/{ext_video_id}",
                                params={"fields": "views,likes.summary(true),comments.summary(true)", "access_token": page_token},
                                timeout=5
                            )
                            if v_resp.ok:
                                vd = v_resp.json()
                                views = int(vd.get("views", views) or 0)
                                likes = int(vd.get("likes", {}).get("summary", {}).get("total_count", likes) or 0)
                                comments = int(vd.get("comments", {}).get("summary", {}).get("total_count", comments) or 0)
                    except Exception:
                        pass

                record_post_analytics(
                    post_id=post_id,
                    platform=platform,
                    account_id=account_id,
                    external_video_id=ext_video_id,
                    views=views,
                    likes=likes,
                    comments=comments,
                    shares=shares,
                    user_id=uid_scope,
                    title=p.get("title") or "OmniPost Video"
                )
                sync_results["posts_synced"] += 1

        # 5. Historical Trend Snapshot
        today_str = datetime.now().strftime("%Y-%m-%d")
        overview = get_analytics_overview(user_id=user_id)
        save_analytics_snapshot(
            snapshot_date=today_str,
            platform="all",
            total_views=overview["total_views"],
            total_likes=overview["total_likes"],
            user_id=uid_scope
        )

        return sync_results

    def get_summary(self, days: int = 30, user_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Gathers full dashboard analytics summary scoped to the active user.
        """
        safe_days = max(1, min(3650, int(days or 30)))
        overview = get_analytics_overview(user_id=user_id)
        accounts = list_account_analytics(user_id=user_id)
        top_posts = get_top_posts_analytics(limit=5, user_id=user_id)
        lowest_posts = get_lowest_posts_analytics(limit=5, user_id=user_id)
        cross_platform = get_cross_platform_comparison(user_id=user_id)
        snapshots = get_analytics_snapshots(limit=safe_days, user_id=user_id)

        return {
            "overview": overview,
            "accounts": accounts,
            "top_posts": top_posts,
            "lowest_posts": lowest_posts,
            "cross_platform": cross_platform,
            "snapshots": snapshots
        }

    def generate_csv_report(self, user_id: Optional[str] = None) -> str:
        """
        Exports a CSV spreadsheet containing all post analytics for the active user.
        """
        top_posts = get_top_posts_analytics(limit=200, user_id=user_id)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Post ID", "Title", "Platform", "External Video ID", "Views", "Likes", "Comments", "Shares", "Published Date"])

        for p in top_posts:
            writer.writerow([
                p.get("post_id", ""),
                p.get("title", ""),
                p.get("platform", "").upper(),
                p.get("external_video_id", ""),
                p.get("views", 0),
                p.get("likes", 0),
                p.get("comments", 0),
                p.get("shares", 0),
                p.get("published_time", "")
            ])

        return output.getvalue()


# Global Singleton instance
analytics_manager = AnalyticsManager()
