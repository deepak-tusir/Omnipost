import json
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger

from backend.config import BASE_DIR
from backend.database import create_post, update_post, delete_post

CONFIG_DIR = BASE_DIR / "config"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
SCHEDULE_FILE = CONFIG_DIR / "scheduled_jobs.json"

_scheduler: Optional[BackgroundScheduler] = None


def get_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler(daemon=True)
        _scheduler.start()
    return _scheduler


def _load_jobs() -> List[Dict[str, Any]]:
    if not SCHEDULE_FILE.exists():
        return []
    try:
        with open(SCHEDULE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[Scheduler] Error loading {SCHEDULE_FILE}: {e}")
        return []


def _save_jobs(jobs: List[Dict[str, Any]]):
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
    run_date = datetime.fromisoformat(scheduled_time_iso)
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
        "created_at": datetime.now().isoformat()
    }

    # Save to disk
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
    scheduler.add_job(
        func=_execute_scheduled_task,
        trigger=DateTrigger(run_date=run_date),
        args=[job_id],
        id=job_id,
        name=f"Publish: {title[:30]}",
        replace_existing=True
    )

    # Dispatch in-app notification (Module 05)
    try:
        from backend.notification_manager import notification_manager
        notification_manager.notify_schedule_created(job_id, title, scheduled_time_iso, user_id=user_id or "")
    except Exception:
        pass

    return job_record


def _execute_scheduled_task(job_id: str):
    """
    Called by APScheduler when target time arrives.
    """
    jobs = _load_jobs()
    job = next((j for j in jobs if j.get("id") == job_id), None)
    if not job:
        print(f"[Scheduler] Job {job_id} not found.")
        return

    from backend.orchestrator import Orchestrator
    orchestrator = Orchestrator()
    uid_scope = job.get("user_id") or ""

    job["status"] = "RUNNING"
    _save_jobs(jobs)

    # Create run job in orchestrator
    run_job_id = orchestrator.create_job(
        video_path=job["video_path"],
        title=job["title"],
        caption=job["caption"],
        tags=job["tags"],
        targets=job["targets"],
        platform_metadata=job.get("platform_metadata"),
        user_id=uid_scope
    )

    try:
        orchestrator.execute_publish_pipeline(
            job_id=run_job_id,
            video_path=job["video_path"],
            title=job["title"],
            caption=job["caption"],
            tags=job["tags"],
            targets=job["targets"],
            privacy_status=job.get("privacy", "public"),
            relative_web_url=job.get("relative_web_url"),
            platform_metadata=job.get("platform_metadata"),
            user_id=uid_scope or None
        )
        job["status"] = "COMPLETED"
        job["execution_job_id"] = run_job_id
    except Exception as e:
        job["status"] = "FAILED"
        job["error"] = str(e)

    _save_jobs(jobs)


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
    run_date = datetime.fromisoformat(new_scheduled_time_iso)
    if run_date.timestamp() <= time.time():
        raise ValueError("New scheduled time must be in the future.")

    jobs = _load_jobs()
    job = next((j for j in jobs if j.get("id") == job_id), None)
    if job and user_id and job.get("user_id") != user_id:
        return False
    if not job:
        # Check if exists in DB scoped to user_id
        from backend.database import get_post
        db_post = get_post(job_id, user_id=user_id)
        if not db_post:
            return False
        job = {
            "id": db_post["id"],
            "user_id": db_post.get("user_id", user_id or ""),
            "video_path": db_post["video_path"],
            "title": db_post["title"],
            "caption": db_post["caption"],
            "tags": db_post["tags"].split(",") if isinstance(db_post["tags"], str) else db_post["tags"],
            "targets": db_post["targets"],
            "privacy": db_post["privacy"],
            "relative_web_url": db_post["relative_video_url"],
            "scheduled_time": new_scheduled_time_iso,
            "status": "PENDING"
        }
        jobs.append(job)

    job["scheduled_time"] = new_scheduled_time_iso
    job["status"] = "PENDING"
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
    scheduler.add_job(
        func=_execute_scheduled_task,
        trigger=DateTrigger(run_date=run_date),
        args=[job_id],
        id=job_id,
        name=f"Publish: {job['title'][:30]}",
        replace_existing=True
    )
    return True


def restore_scheduled_jobs_on_startup():
    """
    Restores any future scheduled jobs from scheduled_jobs.json when the server starts.
    """
    scheduler = get_scheduler()
    jobs = _load_jobs()
    now_ts = time.time()
    active_count = 0

    for job in jobs:
        if job.get("status") == "PENDING":
            try:
                run_date = datetime.fromisoformat(job["scheduled_time"])
                if run_date.timestamp() > now_ts:
                    scheduler.add_job(
                        func=_execute_scheduled_task,
                        trigger=DateTrigger(run_date=run_date),
                        args=[job["id"]],
                        id=job["id"],
                        name=f"Publish: {job['title'][:30]}",
                        replace_existing=True
                    )
                    active_count += 1
                else:
                    job["status"] = "MISSED"
            except Exception as e:
                print(f"[Scheduler] Error restoring job {job.get('id')}: {e}")

    _save_jobs(jobs)
    if active_count > 0:
        print(f"[Scheduler] Restored {active_count} pending scheduled jobs into scheduler.")
