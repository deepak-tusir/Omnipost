import json
import uuid
import time
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

from backend.config import BASE_DIR, CREATOR_HANDLE
from backend.video_validator import get_video_metadata, validate_for_short_form
from backend.youtube_uploader import YouTubeUploader
from backend.meta_uploader import MetaUploader
from backend.accounts_manager import AccountsManager
from backend.database import create_post, update_post
from backend.r2_storage import r2_storage

# In-memory store for active background publish jobs
_JOBS: Dict[str, Dict[str, Any]] = {}
_LOCK = threading.Lock()


class Orchestrator:
    def __init__(self):
        self.youtube = YouTubeUploader()
        self.meta = MetaUploader()
        self.accounts_mgr = AccountsManager()

    @staticmethod
    def create_job(
        video_path: str,
        title: str,
        caption: str,
        tags: List[str],
        targets: List[Dict[str, Any]] | List[str],
        platform_metadata: Optional[Dict[str, Any]] = None,
        relative_video_url: Optional[str] = None,
        privacy: str = "public",
        user_id: str = ""
    ) -> str:
        job_id = str(uuid.uuid4())
        
        # Normalize targets
        normalized_targets = []
        for t in targets:
            if isinstance(t, str):
                normalized_targets.append({"platform": t, "account_id": "default", "name": t.capitalize()})
            else:
                normalized_targets.append(t)

        target_names = [t.get("name", t.get("platform", "target")) for t in normalized_targets]
        initial_log = f"[{time.strftime('%H:%M:%S')}] Job created. Targets ({len(normalized_targets)}): {', '.join(target_names)}"

        with _LOCK:
            # Prune finished jobs older than 1 hour when memory cache grows beyond 100 entries
            if len(_JOBS) >= 100:
                cutoff = time.time() - 3600
                stale_ids = [
                    jid for jid, jval in _JOBS.items()
                    if jval.get("status") in ("SUCCESS", "PARTIAL_SUCCESS", "FAILED")
                    and float(jval.get("created_at") or 0) < cutoff
                ]
                for sid in stale_ids:
                    _JOBS.pop(sid, None)
            _JOBS[job_id] = {
                "id": job_id,
                "user_id": user_id or "",
                "status": "QUEUED",
                "progress": 0,
                "created_at": time.time(),
                "video_path": video_path,
                "title": title,
                "caption": caption,
                "tags": tags,
                "platform_metadata": platform_metadata or {},
                "targets": normalized_targets,
                "logs": [initial_log],
                "results": {},
                "errors": {}
            }

        # Persist to SQLite Database
        try:
            create_post(
                job_id=job_id,
                title=title,
                caption=caption,
                tags=", ".join(tags) if isinstance(tags, list) else str(tags),
                video_path=video_path,
                relative_video_url=relative_video_url or "",
                platform_metadata=platform_metadata or {},
                targets=normalized_targets,
                privacy=privacy,
                status="PUBLISHING",
                user_id=user_id or ""
            )
        except Exception as pe:
            print(f"[Orchestrator] Warning creating DB post: {pe}")

        return job_id

    @staticmethod
    def get_job(job_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with _LOCK:
            job = _JOBS.get(job_id)
            if not job:
                return None
            if user_id and job.get("user_id") != user_id:
                return None
            return job

    @staticmethod
    def append_log(job_id: str, message: str, progress: Optional[float] = None):
        with _LOCK:
            job = _JOBS.get(job_id)
            if job:
                timestamp = time.strftime("%H:%M:%S")
                job["logs"].append(f"[{timestamp}] {message}")
                if progress is not None:
                    job["progress"] = min(100.0, max(job["progress"], round(progress, 1)))

    @staticmethod
    def set_job_completed(job_id: str, results: Dict[str, Any], errors: Dict[str, Any]):
        final_status = "SUCCESS"
        with _LOCK:
            job = _JOBS.get(job_id)
            if job:
                job["results"] = results
                job["errors"] = errors
                job["progress"] = 100.0
                if errors and not results:
                    final_status = "FAILED"
                    job["status"] = "FAILED"
                    job["logs"].append(f"[{time.strftime('%H:%M:%S')}] Job failed across all targets.")
                elif errors:
                    final_status = "PARTIAL_SUCCESS"
                    job["status"] = "PARTIAL_SUCCESS"
                    job["logs"].append(f"[{time.strftime('%H:%M:%S')}] Finished with some platform warnings/errors.")
                else:
                    final_status = "PUBLISHED"
                    job["status"] = "SUCCESS"
                    job["logs"].append(f"[{time.strftime('%H:%M:%S')}] 🚀 Successfully published to all target accounts!")

        # Update in database
        try:
            update_post(job_id, {
                "status": final_status,
                "results": results,
                "errors": errors,
                "logs": job.get("logs", []) if job else [],
                "published_time": datetime.now(timezone.utc).isoformat()
            })
        except Exception as de:
            print(f"[Orchestrator] Warning updating DB status: {de}")

        # Dispatch in-app notification (Module 05)
        try:
            from backend.notification_manager import notification_manager
            post_title = (job.get("title") if job else "") or "Post"
            uid_scope = (job.get("user_id") if job else "") or ""
            if final_status == "FAILED":
                notification_manager.notify_publish_failure(job_id, post_title, errors, user_id=uid_scope)
            else:
                target_names = list(results.keys())
                notification_manager.notify_publish_success(job_id, post_title, target_names, user_id=uid_scope)
        except Exception as ne:
            print(f"[Orchestrator] Warning creating notification: {ne}")

    def format_content_for_platforms(
        self,
        title: str,
        caption: str,
        tags: List[str],
        platform_metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Dict[str, Any]]:
        meta = platform_metadata or {}

        # 1. YouTube Shorts formatting (with custom override support)
        yt_custom = meta.get("youtube") or {}
        yt_raw_title = yt_custom.get("title") or title
        yt_raw_desc = yt_custom.get("description") or caption
        yt_raw_tags = yt_custom.get("tags") or tags
        clean_yt_tags = [t.strip().lstrip("#") for t in (yt_raw_tags if isinstance(yt_raw_tags, list) else str(yt_raw_tags).split(",")) if str(t).strip()]
        hashtag_string_yt = " ".join([f"#{t}" for t in clean_yt_tags])

        yt_title = yt_raw_title.strip()
        if "#Shorts" not in yt_title and "#shorts" not in yt_title:
            if len(yt_title) + len(" #Shorts") <= 100:
                yt_title = f"{yt_title} #Shorts"
        
        yt_description = (
            f"{yt_raw_desc.strip()}\n\n"
            f"{hashtag_string_yt}\n\n"
            f"Created by {CREATOR_HANDLE}"
        ).strip()

        # 2. Instagram Reels formatting (with custom override support)
        ig_custom = meta.get("instagram") or {}
        ig_raw_caption = ig_custom.get("caption") or caption
        ig_raw_tags = ig_custom.get("tags") or tags
        clean_ig_tags = [t.strip().lstrip("#") for t in (ig_raw_tags if isinstance(ig_raw_tags, list) else str(ig_raw_tags).split(",")) if str(t).strip()]
        hashtag_string_ig = " ".join([f"#{t}" for t in clean_ig_tags])

        ig_caption = (
            f"{title.strip()}\n\n"
            f"{ig_raw_caption.strip()}\n\n"
            f"• • •\n"
            f"{hashtag_string_ig}\n\n"
            f"Follow {CREATOR_HANDLE} for more!"
        ).strip()

        # 3. Facebook Page formatting (with custom override support)
        fb_custom = meta.get("facebook") or {}
        fb_raw_desc = fb_custom.get("description") or caption
        fb_raw_tags = fb_custom.get("tags") or tags
        clean_fb_tags = [t.strip().lstrip("#") for t in (fb_raw_tags if isinstance(fb_raw_tags, list) else str(fb_raw_tags).split(",")) if str(t).strip()]
        hashtag_string_fb = " ".join([f"#{t}" for t in clean_fb_tags])

        fb_description = (
            f"{title.strip()}\n\n"
            f"{fb_raw_desc.strip()}\n\n"
            f"{hashtag_string_fb}\n\n"
            f"Via {CREATOR_HANDLE}"
        ).strip()

        return {
            "youtube": {
                "title": yt_title,
                "description": yt_description,
                "tags": clean_yt_tags
            },
            "instagram": {
                "caption": ig_caption
            },
            "facebook": {
                "description": fb_description
            }
        }

    def execute_publish_pipeline(
        self,
        job_id: str,
        video_path: Path | str,
        title: str,
        caption: str,
        tags: List[str],
        targets: List[Dict[str, Any]] | List[str],
        privacy_status: str = "public",
        scheduled_iso: Optional[str] = None,
        relative_web_url: Optional[str] = None,
        platform_metadata: Optional[Dict[str, Any]] = None,
        user_id: Optional[str] = None,
        defer_r2_upload_filename: Optional[str] = None,
    ):
        downloaded_from_r2 = False
        persisted_r2_ref: Optional[str] = None
        if defer_r2_upload_filename and r2_storage.is_enabled():
            try:
                self.append_log(job_id, "☁️ Syncing uploaded video to cloud storage...", progress=3.0)
                persisted_r2_ref, new_rel_url = r2_storage.persist_uploaded_file(
                    Path(video_path), defer_r2_upload_filename, cleanup_local=False
                )
                if new_rel_url:
                    relative_web_url = new_rel_url
                try:
                    update_post(job_id, {
                        "video_path": persisted_r2_ref,
                        "relative_video_url": relative_web_url or "",
                    })
                except Exception:
                    pass
            except Exception as r2_err:
                self.append_log(job_id, f"⚠️ Cloud storage backup skipped (continuing with local copy): {r2_err}")

        try:
            video_file, downloaded_from_r2 = r2_storage.ensure_local_file(video_path)
        except Exception as fnf:
            self.append_log(job_id, f"❌ Error: {fnf}")
            self.set_job_completed(job_id, {}, {"file": str(fnf)})
            return

        if downloaded_from_r2:
            self.append_log(job_id, f"☁️ Fetched media from Cloudflare R2: {video_file.name}", progress=4.0)

        try:
            self._run_publish_pipeline_body(
                job_id=job_id,
                video_file=video_file,
                raw_video_ref=persisted_r2_ref or str(video_path),
                title=title,
                caption=caption,
                tags=tags,
                targets=targets,
                privacy_status=privacy_status,
                scheduled_iso=scheduled_iso,
                relative_web_url=relative_web_url,
                platform_metadata=platform_metadata,
                user_id=user_id,
            )
        except Exception as unexpected_err:
            err_str = str(unexpected_err).strip() or repr(unexpected_err)
            self.append_log(job_id, f"❌ Unexpected pipeline error: {err_str}")
            self.set_job_completed(job_id, {}, {"pipeline": err_str})
        finally:
            if r2_storage.is_enabled() and (downloaded_from_r2 or persisted_r2_ref):
                r2_storage.cleanup_temp_local(video_file)

    def _run_publish_pipeline_body(
        self,
        job_id: str,
        video_file: Path,
        raw_video_ref: str,
        title: str,
        caption: str,
        tags: List[str],
        targets: List[Dict[str, Any]] | List[str],
        privacy_status: str = "public",
        scheduled_iso: Optional[str] = None,
        relative_web_url: Optional[str] = None,
        platform_metadata: Optional[Dict[str, Any]] = None,
        user_id: Optional[str] = None
    ):
        self.append_log(job_id, f"Validating video file: {video_file.name}", progress=5.0)

        # 1. Video Validation
        metadata = get_video_metadata(video_file)
        val = validate_for_short_form(metadata)

        for w in val.get("warnings", []):
            self.append_log(job_id, f"⚠️ Note: {w}")

        if not val["valid"]:
            for err in val.get("errors", []):
                self.append_log(job_id, f"❌ Error: {err}")
            self.set_job_completed(job_id, {}, {"validation": val["errors"]})
            return

        self.append_log(
            job_id,
            f"Video Verified: {metadata.get('width')}x{metadata.get('height')}, "
            f"duration {metadata.get('duration_str')}, size {metadata.get('size_mb')} MB",
            progress=15.0
        )

        formatted = self.format_content_for_platforms(title, caption, tags, platform_metadata=platform_metadata)

        # Normalize targets
        normalized_targets: List[Dict[str, Any]] = []
        for t in targets:
            if isinstance(t, str):
                normalized_targets.append({"platform": t, "account_id": "default", "name": t.capitalize()})
            else:
                normalized_targets.append(t)

        results = {}
        errors = {}
        results_lock = threading.Lock()
        total_targets = len(normalized_targets)
        progress_per_target = 80.0 / max(1, total_targets)

        def run_target(target: Dict[str, Any], base_prog: float):
            platform = target.get("platform", "").lower()
            acc_id = str(target.get("account_id") or target.get("id") or "default")
            acc_name = target.get("name") or acc_id
            result_key = f"{platform}_{acc_id}"

            try:
                if platform == "youtube":
                    self.append_log(job_id, f"▶ Starting YouTube Shorts upload for '{acc_name}'...", progress=base_prog)
                    yt_data = formatted["youtube"]

                    # Lookup custom token strictly scoped to user_id
                    account = self.accounts_mgr.get_account("youtube", acc_id, user_id=user_id)
                    if user_id and not account:
                        raise PermissionError(f"Unauthorized YouTube target account: {acc_id}")
                    token_file = account.get("token_file") if account else None
                    if token_file and account:
                        tf_path = BASE_DIR / token_file
                        if not tf_path.exists():
                            meta = account.get("metadata") or {}
                            tp = meta.get("token_payload") if isinstance(meta, dict) else None
                            if tp:
                                tf_path.parent.mkdir(parents=True, exist_ok=True)
                                with open(tf_path, "w", encoding="utf-8") as tf:
                                    json.dump(tp, tf, indent=2)

                    def yt_cb(pct, msg):
                        current = base_prog + (pct / 100.0) * progress_per_target
                        self.append_log(job_id, f"[YouTube: {acc_name}] {msg}", progress=current)

                    res = self.youtube.upload_short(
                        video_path=video_file,
                        title=yt_data["title"],
                        description=yt_data["description"],
                        tags=yt_data["tags"],
                        privacy_status=privacy_status,
                        publish_at_iso=scheduled_iso,
                        custom_token_path=token_file,
                        progress_callback=yt_cb
                    )
                    # Persist any refreshed token payload back to PostgreSQL/SQLite
                    if token_file and account:
                        try:
                            tf_path = BASE_DIR / token_file
                            if tf_path.exists():
                                refreshed_tp = json.loads(tf_path.read_text(encoding="utf-8"))
                                meta_up = dict(account.get("metadata") or {}) if isinstance(account.get("metadata"), dict) else {}
                                meta_up["token_payload"] = refreshed_tp
                                self.accounts_mgr.add_or_update_account(
                                    "youtube",
                                    {**account, "metadata": meta_up},
                                    user_id=user_id,
                                )
                        except Exception:
                            pass
                    with results_lock:
                        results[result_key] = {**res, "account_name": acc_name}
                    self.append_log(job_id, f"✅ YouTube [{acc_name}] Upload Complete: {res['url']}")

                elif platform == "facebook":
                    self.append_log(job_id, f"▶ Starting Facebook Reel upload for '{acc_name}'...", progress=base_prog)
                    fb_data = formatted["facebook"]

                    account = self.accounts_mgr.get_account("facebook", acc_id, user_id=user_id)
                    if user_id and not account:
                        raise PermissionError(f"Unauthorized Facebook target account: {acc_id}")
                    page_id = account.get("id") if account else acc_id
                    page_token = account.get("access_token") if account else None

                    def fb_cb(pct, msg):
                        current = base_prog + (pct / 100.0) * progress_per_target
                        self.append_log(job_id, f"[Facebook: {acc_name}] {msg}", progress=current)

                    res = self.meta.upload_facebook_reel(
                        video_path=video_file,
                        description=fb_data["description"],
                        page_id=page_id,
                        page_token=page_token,
                        progress_callback=fb_cb
                    )
                    with results_lock:
                        results[result_key] = {**res, "account_name": acc_name}
                    self.append_log(job_id, f"✅ Facebook [{acc_name}] Reel Upload Complete: {res['url']}")

                elif platform == "instagram":
                    self.append_log(job_id, f"▶ Starting Instagram Reel upload for '{acc_name}'...", progress=base_prog)
                    ig_data = formatted["instagram"]

                    account = self.accounts_mgr.get_account("instagram", acc_id, user_id=user_id)
                    if user_id and not account:
                        raise PermissionError(f"Unauthorized Instagram target account: {acc_id}")
                    ig_user_id = account.get("id") if account else acc_id
                    ig_token = account.get("access_token") if account else None
                    ig_meta = account.get("metadata") if account and isinstance(account.get("metadata"), dict) else {}
                    ig_api_host = ig_meta.get("api_host")

                    def ig_cb(pct, msg):
                        current = base_prog + (pct / 100.0) * progress_per_target
                        self.append_log(job_id, f"[Instagram: {acc_name}] {msg}", progress=current)

                    delivery_url = r2_storage.get_delivery_url(relative_web_url, raw_video_ref) or relative_web_url
                    res = self.meta.upload_instagram_reel(
                        video_path=video_file,
                        caption=ig_data["caption"],
                        ig_user_id=ig_user_id,
                        access_token=ig_token,
                        relative_video_url_path=delivery_url,
                        api_base_url=ig_api_host,
                        progress_callback=ig_cb
                    )
                    with results_lock:
                        results[result_key] = {**res, "account_name": acc_name}
                    self.append_log(job_id, f"✅ Instagram [{acc_name}] Reel Upload Complete: {res['url']}")

            except Exception as e:
                err_text = str(e).strip() or repr(e)
                with results_lock:
                    errors[result_key] = err_text
                self.append_log(job_id, f"❌ [{acc_name}] Upload Failed: {err_text}")

        # Prioritize YouTube first so its session and initial handshake register cleanly
        normalized_targets.sort(key=lambda x: 0 if str(x.get("platform", "")).lower() == "youtube" else 1)

        has_youtube = any(str(t.get("platform", "")).lower() == "youtube" for t in normalized_targets)

        # Execute target uploads (limit concurrency to 2 to avoid memory/socket pressure on Render)
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = []
            for i, target in enumerate(normalized_targets):
                base_p = 15.0 + (i * progress_per_target)
                # If YouTube is uploading, give it a 1.5-second head start before flooding with Meta binary uploads
                if has_youtube and str(target.get("platform", "")).lower() != "youtube" and i > 0:
                    time.sleep(1.5)
                futures.append(executor.submit(run_target, target, base_p))
            for f in as_completed(futures):
                pass

        self.set_job_completed(job_id, results, errors)
