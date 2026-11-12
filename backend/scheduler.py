import json
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger

from backend.config import BASE_DIR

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
    relative_web_url: Optional[str] = None
) -> Dict[str, Any]:
    """
    Schedules a post to be published at a future ISO timestamp.
    Persists to disk so it survives server restarts.
    """
    run_date = datetime.fromisoformat(scheduled_time_iso)
    if run_date.timestamp() <= time.time():
        raise ValueError("Scheduled time must be in the future.")

    job_id = str(uuid.uuid4())
    job_record = {
        "id": job_id,
        "status": "PENDING",
        "video_path": video_path,
        "video_name": Path(video_path).name,
        "title": title,
        "caption": caption,
        "tags": tags,
        "targets": targets,
        "scheduled_time": scheduled_time_iso,
        "privacy": privacy_status,
        "relative_web_url": relative_web_url,
        "created_at": datetime.now().isoformat()
    }

    # Save to disk
    jobs = _load_jobs()
    jobs.append(job_record)
    _save_jobs(jobs)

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

    job["status"] = "RUNNING"
    _save_jobs(jobs)

    # Create run job in orchestrator
    run_job_id = orchestrator.create_job(
        video_path=job["video_path"],
        title=job["title"],
        caption=job["caption"],
        tags=job["tags"],
        targets=job["targets"]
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
            relative_web_url=job.get("relative_web_url")
        )
        job["status"] = "COMPLETED"
        job["execution_job_id"] = run_job_id
    except Exception as e:
        job["status"] = "FAILED"
        job["error"] = str(e)

    _save_jobs(jobs)


def list_scheduled_jobs() -> List[Dict[str, Any]]:
    return _load_jobs()


def cancel_scheduled_job(job_id: str) -> bool:
    scheduler = get_scheduler()
    try:
        scheduler.remove_job(job_id)
    except Exception:
        pass

    jobs = _load_jobs()
    initial_len = len(jobs)
    jobs = [j for j in jobs if j.get("id") != job_id]
    if len(jobs) != initial_len:
        _save_jobs(jobs)
        return True
    return False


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
