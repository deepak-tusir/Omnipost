import os
import json
import time
import uuid
import threading
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Dict, List, Any, Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger

from backend.config import BASE_DIR, UPLOAD_DIR
from backend.database import (
    create_post,
    update_post,
    delete_post,
    list_posts,
    get_post,
    get_protected_media_paths,
)
from backend.r2_storage import r2_storage

CONFIG_DIR = BASE_DIR / "config"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
SCHEDULE_FILE = CONFIG_DIR / "scheduled_jobs.json"

DEFAULT_TIMEZONE = (os.getenv("APP_TIMEZONE") or "Asia/Kolkata").strip()
OVERDUE_GRACE_SECONDS = 12 * 3600
PUBLISHED_MEDIA_RETENTION_HOURS = max(1, int(os.getenv("PUBLISHED_MEDIA_RETENTION_HOURS", "24")))
_SWEEPER_JOB_ID = "__due_job_sweeper__"
_SWEEP_THROTTLE_SECONDS = 45.0
_MEDIA_CLEANUP_INTERVAL_SECONDS = 900.0

_scheduler: Optional[BackgroundScheduler] = None
_jobs_lock = threading.RLock()
_cleanup_lock = threading.Lock()
_last_sweep_ts: float = 0.0
_last_media_cleanup_ts: float = 0.0


def get_timezone(tz_name: Optional[str] = None) -> tzinfo:
    """Returns a tzinfo object for tz_name, falling back cleanly if OS tzdata is absent."""
    name = (tz_name or DEFAULT_TIMEZONE or "Asia/Kolkata").strip()
    try:
        return ZoneInfo(name)
    except Exception:
        if name in ("Asia/Kolkata", "Asia/Calcutta", "IST"):
            return timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata")
        return timezone.utc


def parse_iso_datetime(iso_str: str, default_tz_name: Optional[str] = None) -> datetime:
    """Parses an ISO-8601 string (with Z, offset, or naive) into a timezone-aware datetime."""
    raw = (iso_str or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=get_timezone(default_tz_name))
    return dt


def _resolve_existing_video_path(video_path: str) -> Optional[str]:
    raw = (video_path or "").strip()
    if not raw:
        return None
    if r2_storage.is_r2_uri(raw):
        return raw if (r2_storage.is_enabled() and r2_storage.object_exists(raw)) else None
    p = Path(raw)
    if p.is_file():
        return str(p)
    fallback = UPLOAD_DIR / p.name
    if fallback.is_file():
        return str(fallback)
    if r2_storage.is_enabled() and r2_storage.object_exists(raw):
        key = r2_storage.extract_object_key(raw)
        if key:
            return r2_storage.build_r2_uri(key)
    return None


def _post_row_to_job(row: Dict[str, Any]) -> Dict[str, Any]:
    tags_val = row.get("tags") or []
    if isinstance(tags_val, str):
        tags_list = [t.strip() for t in tags_val.split(",") if t.strip()]
    elif isinstance(tags_val, list):
        tags_list = tags_val
    else:
        tags_list = []

    vpath = row.get("video_path") or ""
    return {
        "id": row["id"],
        "user_id": row.get("user_id") or "",
        "status": "PENDING",
        "video_path": vpath,
        "video_name": Path(vpath).name if vpath else "",
        "title": row.get("title") or "Untitled Scheduled Post",
        "caption": row.get("caption") or "",
        "tags": tags_list,
        "targets": row.get("targets") or [],
        "platform_metadata": row.get("platform_metadata") or {},
        "scheduled_time": row.get("scheduled_time") or "",
        "privacy": row.get("privacy") or "public",
        "relative_web_url": row.get("relative_video_url") or "",
        "created_at": row.get("created_at") or datetime.now(timezone.utc).isoformat()
    }


def _register_scheduler_job(scheduler: BackgroundScheduler, job: Dict[str, Any], run_date: datetime):
    scheduler.add_job(
        func=_execute_scheduled_task,
        trigger=DateTrigger(run_date=run_date),
        args=[job["id"]],
        id=job["id"],
        name=f"Publish: {(job.get('title') or 'Untitled')[:30]}",
        misfire_grace_time=OVERDUE_GRACE_SECONDS,
        coalesce=True,
        replace_existing=True
    )


def get_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler(daemon=True)
        _scheduler.start()
        _scheduler.add_job(
            func=run_due_scheduled_jobs,
            trigger=IntervalTrigger(seconds=60),
            id=_SWEEPER_JOB_ID,
            name="OmniPost Due Scheduled Job Sweeper",
            max_instances=1,
            coalesce=True,
            replace_existing=True
        )
    elif not _scheduler.running:
        _scheduler.start()
    return _scheduler


def _load_jobs() -> List[Dict[str, Any]]:
    with _jobs_lock:
        if not SCHEDULE_FILE.exists():
            return []
        try:
            with open(SCHEDULE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[Scheduler] Error loading {SCHEDULE_FILE}: {e}")
            return []


def _save_jobs(jobs: List[Dict[str, Any]]):
    with _jobs_lock:
        with open(SCHEDULE_FILE, "w", encoding="utf-8") as f:
            json.dump(jobs, f, indent=2, ensure_ascii=False)


def schedule_post(
    video_path: str,
    title: str,
    caption: str,
    tags: List[str],
    targets: List[Dict[str, str]],
    scheduled_time_iso: str,
    privacy_status: str = "public",
    relative_web_url: Optional[str] = None,
    platform_metadata: Optional[Dict[str, Any]] = None,
    user_id: str = ""
) -> Dict[str, Any]:
    """
    Schedules a post to be published at a future ISO timestamp.
    Persists to disk and database so it survives server restarts.
    """
    run_date = parse_iso_datetime(scheduled_time_iso)
    if run_date.timestamp() <= time.time():
        raise ValueError("Scheduled time must be in the future.")

    job_id = str(uuid.uuid4())
    job_record = {
        "id": job_id,
        "user_id": user_id or "",
        "status": "PENDING",
        "video_path": video_path,
        "video_name": Path(video_path).name,
        "title": title,
        "caption": caption,
        "tags": tags,
        "targets": targets,
        "platform_metadata": platform_metadata or {},
        "scheduled_time": scheduled_time_iso,
        "privacy": privacy_status,
        "relative_web_url": relative_web_url,
        "created_at": datetime.now(timezone.utc).isoformat()
    }

    # Save to disk
    with _jobs_lock:
        jobs = _load_jobs()
        jobs.append(job_record)
        _save_jobs(jobs)

    # Save to Database
    try:
        create_post(
            job_id=job_id,
            title=title,
            caption=caption,
            tags=", ".join(tags) if isinstance(tags, list) else str(tags),
            video_path=video_path,
            relative_video_url=relative_web_url,
            platform_metadata=platform_metadata or {},
            targets=targets,
            privacy=privacy_status,
            status="SCHEDULED",
            scheduled_time=scheduled_time_iso,
            user_id=user_id or ""
        )
    except Exception as de:
        print(f"[Scheduler] Warning creating DB scheduled post: {de}")

    # Register in APScheduler
    scheduler = get_scheduler()
    _register_scheduler_job(scheduler, job_record, run_date)

    # Dispatch in-app notification (Module 05)
    try:
        from backend.notification_manager import notification_manager
        notification_manager.notify_schedule_created(job_id, title, scheduled_time_iso, user_id=user_id or "")
    except Exception:
        pass

    return job_record


def _mark_job_state(job_id: str, status: str, extra: Optional[Dict[str, Any]] = None):
    with _jobs_lock:
        jobs = _load_jobs()
        for j in jobs:
            if j.get("id") == job_id:
                j["status"] = status
                if extra:
                    j.update(extra)
                break
        _save_jobs(jobs)


def _execute_scheduled_task(job_id: str):
    """
    Called by APScheduler or the periodic/keep-alive sweeper when target time arrives.
    Guarded by _jobs_lock so overlapping triggers never double-publish the same job.
    """
    with _jobs_lock:
        jobs = _load_jobs()
        job = next((j for j in jobs if j.get("id") == job_id), None)
        if not job:
            db_post = get_post(job_id)
            if not db_post or (db_post.get("status") or "").upper() != "SCHEDULED":
                print(f"[Scheduler] Job {job_id} not found.")
                return
            job = _post_row_to_job(db_post)
            jobs.append(job)

        if job.get("status") in ("RUNNING", "COMPLETED", "CANCELLED"):
            return

        uid_scope = job.get("user_id") or ""
        job["status"] = "RUNNING"
        _save_jobs(jobs)

    resolved_video = _resolve_existing_video_path(job.get("video_path", ""))
    if not resolved_video:
        err_msg = "Video file missing on disk (ephemeral Render storage may have restarted before publish)."
        print(f"[Scheduler] Job {job_id} aborted: {err_msg}")
        _mark_job_state(job_id, "FAILED", {"error": err_msg})
        try:
            update_post(job_id, {"status": "FAILED", "errors": {"scheduler": err_msg}}, user_id=uid_scope or None)
        except Exception:
            pass
        return

    try:
        update_post(job_id, {"status": "PUBLISHING"}, user_id=uid_scope or None)
    except Exception:
        pass

    from backend.orchestrator import Orchestrator
    orchestrator = Orchestrator()

    # Create run job in orchestrator
    run_job_id = orchestrator.create_job(
        video_path=resolved_video,
        title=job["title"],
        caption=job["caption"],
        tags=job["tags"],
        targets=job["targets"],
        platform_metadata=job.get("platform_metadata"),
        relative_video_url=job.get("relative_web_url"),
        privacy=job.get("privacy", "public"),
        user_id=uid_scope
    )

    try:
        orchestrator.execute_publish_pipeline(
            job_id=run_job_id,
            video_path=resolved_video,
            title=job["title"],
            caption=job["caption"],
            tags=job["tags"],
            targets=job["targets"],
            privacy_status=job.get("privacy", "public"),
            relative_web_url=job.get("relative_web_url"),
            platform_metadata=job.get("platform_metadata"),
            user_id=uid_scope or None
        )
        executed = orchestrator.get_job(run_job_id) or {}
        exec_status = str(executed.get("status") or "SUCCESS").upper()
        exec_results = executed.get("results") or {}
        exec_errors = executed.get("errors") or {}
        exec_logs = executed.get("logs") or []

        if exec_status == "FAILED":
            _mark_job_state(job_id, "FAILED", {"execution_job_id": run_job_id, "errors": exec_errors})
            db_updates = {"status": "FAILED", "results": exec_results, "errors": exec_errors, "logs": exec_logs}
        elif exec_status in ("PARTIAL_SUCCESS", "PARTIAL"):
            _mark_job_state(job_id, "COMPLETED", {"execution_job_id": run_job_id, "results": exec_results, "errors": exec_errors})
            db_updates = {
                "status": "PARTIAL_SUCCESS",
                "results": exec_results,
                "errors": exec_errors,
                "logs": exec_logs,
                "published_time": datetime.now(timezone.utc).isoformat()
            }
        else:
            _mark_job_state(job_id, "COMPLETED", {"execution_job_id": run_job_id})
            db_updates = {
                "status": "PUBLISHED",
                "results": exec_results,
                "errors": exec_errors,
                "logs": exec_logs,
                "published_time": datetime.now(timezone.utc).isoformat()
            }

        try:
            update_post(job_id, db_updates, user_id=uid_scope or None)
        except Exception:
            pass
    except Exception as e:
        _mark_job_state(job_id, "FAILED", {"error": str(e)})
        try:
            update_post(job_id, {"status": "FAILED", "errors": {"scheduler": str(e)}}, user_id=uid_scope or None)
        except Exception:
            pass


def list_scheduled_jobs(user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    jobs = _load_jobs()
    if user_id:
        return [j for j in jobs if j.get("user_id") == user_id]
    return jobs


def cancel_scheduled_job(job_id: str, user_id: Optional[str] = None) -> bool:
    jobs = _load_jobs()
    target = next((j for j in jobs if j.get("id") == job_id), None)
    if not target:
        return False
    if user_id and target.get("user_id") != user_id:
        return False

    scheduler = get_scheduler()
    try:
        scheduler.remove_job(job_id)
    except Exception:
        pass

    jobs = [j for j in jobs if j.get("id") != job_id]
    _save_jobs(jobs)
    try:
        update_post(job_id, {"status": "CANCELLED"}, user_id=user_id)
    except Exception:
        pass
    return True


def reschedule_job(job_id: str, new_scheduled_time_iso: str, user_id: Optional[str] = None) -> bool:
    run_date = parse_iso_datetime(new_scheduled_time_iso)
    if run_date.timestamp() <= time.time():
        raise ValueError("New scheduled time must be in the future.")

    with _jobs_lock:
        jobs = _load_jobs()
        job = next((j for j in jobs if j.get("id") == job_id), None)
        if job and user_id and job.get("user_id") != user_id:
            return False
        if not job:
            db_post = get_post(job_id, user_id=user_id)
            if not db_post:
                return False
            job = _post_row_to_job(db_post)
            jobs.append(job)

        job["scheduled_time"] = new_scheduled_time_iso
        job["status"] = "PENDING"
        job.pop("error", None)
        _save_jobs(jobs)

    # Update in Database
    try:
        update_post(job_id, {
            "scheduled_time": new_scheduled_time_iso,
            "status": "SCHEDULED"
        }, user_id=user_id)
    except Exception as e:
        print(f"[Scheduler] DB reschedule error: {e}")

    # Re-register in APScheduler
    scheduler = get_scheduler()
    _register_scheduler_job(scheduler, job, run_date)
    return True


def _dispatch_job_async(job_id: str):
    threading.Thread(
        target=_execute_scheduled_task,
        args=(job_id,),
        name=f"sched-exec-{job_id[:8]}",
        daemon=True
    ).start()


def run_due_scheduled_jobs() -> int:
    """
    Sweeps scheduled jobs and launches any PENDING job whose scheduled_time <= now
    within the overdue grace window; marks older stale jobs as MISSED.
    """
    global _last_sweep_ts
    _last_sweep_ts = time.time()
    now_ts = _last_sweep_ts
    to_dispatch: List[str] = []
    dirty = False

    with _jobs_lock:
        jobs = _load_jobs()
        for job in jobs:
            if job.get("status") != "PENDING":
                continue
            try:
                run_date = parse_iso_datetime(job.get("scheduled_time") or "")
                due_ts = run_date.timestamp()
            except Exception:
                continue

            if due_ts <= now_ts:
                if (now_ts - due_ts) <= OVERDUE_GRACE_SECONDS:
                    to_dispatch.append(job["id"])
                else:
                    job["status"] = "MISSED"
                    dirty = True
                    try:
                        update_post(
                            job["id"],
                            {"status": "MISSED"},
                            user_id=(job.get("user_id") or None)
                        )
                    except Exception:
                        pass
        if dirty:
            _save_jobs(jobs)

    for jid in to_dispatch:
        _dispatch_job_async(jid)

    if (now_ts - _last_media_cleanup_ts) >= _MEDIA_CLEANUP_INTERVAL_SECONDS:
        _trigger_media_cleanup_async()

    return len(to_dispatch)


def _trigger_media_cleanup_async():
    threading.Thread(
        target=cleanup_expired_published_media,
        name="media-retention-cleanup",
        daemon=True
    ).start()


def cleanup_expired_published_media(retention_hours: Optional[int] = None) -> int:
    """
    Deletes uploaded video objects (from Backblaze B2 / Cloudflare R2 and local UPLOAD_DIR)
    for posts that have been PUBLISHED for at least `retention_hours` (default 24h),
    unless the file is still referenced by Media Library, pending Bulk items,
    unpublished/failed/retryable posts, or a recently published (<24h) post.
    Returns count of deleted media objects.
    """
    global _last_media_cleanup_ts
    if not _cleanup_lock.acquire(blocking=False):
        return 0
    try:
        _last_media_cleanup_ts = time.time()
        hours = retention_hours if retention_hours is not None else PUBLISHED_MEDIA_RETENTION_HOURS
        retention_seconds = max(0, hours) * 3600
        now_ts = time.time()

        protected_keys = set()
        for ref in get_protected_media_paths():
            key = r2_storage.extract_object_key(ref)
            if key:
                protected_keys.add(key)

        all_posts = list_posts(limit=1000)
        expired_by_key: Dict[str, List[Dict[str, Any]]] = {}

        for post in all_posts:
            vref = (post.get("video_path") or post.get("relative_video_url") or "").strip()
            if not vref:
                continue
            obj_key = r2_storage.extract_object_key(vref)
            if not obj_key:
                continue

            status = (post.get("status") or "").upper()
            pub_iso = (post.get("published_time") or "").strip()

            if status in ("CANCELLED", "DELETED"):
                continue

            if status != "PUBLISHED" or not pub_iso:
                # Protect drafts, scheduled posts, in-progress jobs, failed/partial retryable posts
                protected_keys.add(obj_key)
                continue

            try:
                pub_ts = parse_iso_datetime(pub_iso).timestamp()
            except Exception:
                protected_keys.add(obj_key)
                continue

            if (now_ts - pub_ts) < retention_seconds:
                protected_keys.add(obj_key)
            else:
                expired_by_key.setdefault(obj_key, []).append(post)

        deleted_count = 0
        for obj_key, posts_list in expired_by_key.items():
            if obj_key in protected_keys:
                continue

            sample_ref = (posts_list[0].get("video_path") or posts_list[0].get("relative_video_url") or obj_key).strip()
            r2_storage.delete_media(sample_ref)
            # Also ensure local fallback filename inside UPLOAD_DIR is cleaned up if stored as r2://
            r2_storage.delete_media(str(UPLOAD_DIR / Path(obj_key).name))

            for p in posts_list:
                try:
                    update_post(p["id"], {"video_path": "", "relative_video_url": ""})
                except Exception:
                    pass
            deleted_count += 1

        if deleted_count > 0:
            print(f"[RetentionCleanup] Auto-deleted {deleted_count} published media file(s) older than {hours}h.")
        return deleted_count
    except Exception as e:
        print(f"[RetentionCleanup] Warning during auto-cleanup: {e}")
        return 0
    finally:
        _cleanup_lock.release()


def trigger_due_sweep_if_needed() -> int:
    """Throttled due-job sweep intended for external /health keep-alive pings."""
    if (time.time() - _last_sweep_ts) < _SWEEP_THROTTLE_SECONDS:
        return 0
    return run_due_scheduled_jobs()


def restore_scheduled_jobs_on_startup():
    """
    Restores pending scheduled jobs from both scheduled_jobs.json and the persistent
    database posts table (status='SCHEDULED'), scheduling future jobs and executing
    recently overdue jobs within OVERDUE_GRACE_SECONDS.
    """
    scheduler = get_scheduler()
    now_ts = time.time()
    active_count = 0
    overdue_to_run: List[str] = []

    with _jobs_lock:
        jobs = _load_jobs()
        known_ids = {j.get("id") for j in jobs if j.get("id")}

        # Recover any SCHEDULED posts stored in PostgreSQL/SQLite when local JSON was wiped
        try:
            db_scheduled = list_posts(status_filter="SCHEDULED", limit=500)
            for row in db_scheduled:
                if row.get("id") and row["id"] not in known_ids and row.get("scheduled_time"):
                    jobs.append(_post_row_to_job(row))
                    known_ids.add(row["id"])
        except Exception as de:
            print(f"[Scheduler] Warning restoring DB scheduled posts: {de}")

        for job in jobs:
            j_status = str(job.get("status") or "").upper()
            if j_status == "RUNNING":
                # Previous worker terminated mid-execution; recover or mark missed
                j_status = "PENDING"
                job["status"] = "PENDING"
            if j_status != "PENDING":
                continue
            try:
                run_date = parse_iso_datetime(job.get("scheduled_time") or "")
                due_ts = run_date.timestamp()
                if due_ts > now_ts:
                    _register_scheduler_job(scheduler, job, run_date)
                    active_count += 1
                elif (now_ts - due_ts) <= OVERDUE_GRACE_SECONDS:
                    overdue_to_run.append(job["id"])
                else:
                    job["status"] = "MISSED"
                    try:
                        update_post(
                            job["id"],
                            {"status": "MISSED"},
                            user_id=(job.get("user_id") or None)
                        )
                    except Exception:
                        pass
            except Exception as e:
                print(f"[Scheduler] Error restoring job {job.get('id')}: {e}")

        _save_jobs(jobs)

    for jid in overdue_to_run:
        _dispatch_job_async(jid)

    _trigger_media_cleanup_async()

    if active_count > 0 or overdue_to_run:
        print(
            f"[Scheduler] Restored {active_count} future scheduled job(s) and dispatched "
            f"{len(overdue_to_run)} overdue job(s) within grace window."
        )
