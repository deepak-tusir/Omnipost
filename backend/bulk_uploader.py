"""
OmniPost - Bulk Uploader & Scheduling Engine (Module 02)
Manages multi-video upload batches, queue slot assignments, interval calculations,
and automated scheduling pipeline integration.
"""
import json
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional

from backend.database import (
    get_queue_settings,
    get_bulk_batch_items,
    update_bulk_item,
    get_connection
)
from backend.scheduler import schedule_post, get_timezone, parse_iso_datetime


def calculate_schedule_times(
    count: int,
    mode: str = "queue",
    start_time_iso: Optional[str] = None,
    interval_hours: float = 2.0
) -> List[str]:
    """
    Computes timezone-aware ISO 8601 timestamps for 'count' items based on the chosen mode.
    - 'queue': Distributes videos into daily auto-post slots (e.g. 09:00, 14:00, 19:00) in configured timezone.
    - 'interval': Spaces videos evenly every N hours.
    - 'custom': Defaults to spaced times, editable per-video.
    """
    settings = get_queue_settings()
    tz_name = settings.get("timezone", "Asia/Kolkata")
    tz = get_timezone(tz_name)
    now = datetime.now(tz)
    scheduled_times = []

    if mode == "interval":
        base_time = parse_iso_datetime(start_time_iso, tz_name) if start_time_iso else (now + timedelta(hours=1))
        for i in range(count):
            target_dt = base_time + timedelta(hours=i * interval_hours)
            scheduled_times.append(target_dt.isoformat())
        return scheduled_times

    elif mode == "queue":
        raw_slots = settings.get("slots", ["09:00", "14:00", "19:00"])
        # Sort slots ascending (e.g. 09:00, 14:00, 19:00)
        parsed_slots = []
        for s in raw_slots:
            try:
                parts = s.split(":")
                parsed_slots.append((int(parts[0]), int(parts[1])))
            except Exception:
                continue
        if not parsed_slots:
            parsed_slots = [(9, 0), (14, 0), (19, 0)]
        parsed_slots.sort()

        current_date = now.date()
        slot_idx = 0
        
        # Advance slot_idx past already elapsed slots today
        for idx, (sh, sm) in enumerate(parsed_slots):
            slot_dt = datetime.combine(current_date, datetime.min.time(), tzinfo=tz).replace(hour=sh, minute=sm)
            if slot_dt > (now + timedelta(minutes=20)):
                slot_idx = idx
                break
        else:
            # If all slots today have passed, start tomorrow at first slot
            current_date += timedelta(days=1)
            slot_idx = 0

        for _ in range(count):
            sh, sm = parsed_slots[slot_idx]
            slot_dt = datetime.combine(current_date, datetime.min.time(), tzinfo=tz).replace(hour=sh, minute=sm)
            scheduled_times.append(slot_dt.isoformat())
            slot_idx += 1
            if slot_idx >= len(parsed_slots):
                slot_idx = 0
                current_date += timedelta(days=1)

        return scheduled_times

    else: # custom fallback
        base_time = parse_iso_datetime(start_time_iso, tz_name) if start_time_iso else (now + timedelta(hours=1))
        for i in range(count):
            scheduled_times.append((base_time + timedelta(days=i)).isoformat())
        return scheduled_times


def execute_bulk_scheduling(
    batch_id: str,
    global_targets: Optional[List[Dict[str, Any]]] = None,
    global_privacy: str = "public",
    user_id: Optional[str] = None
) -> Dict[str, Any]:
    """
    Takes all items in a batch belonging to user_id and registers them with APScheduler & Database.
    """
    items = get_bulk_batch_items(batch_id, user_id=user_id)
    if not items:
        raise ValueError("Batch has no items to schedule.")

    scheduled_count = 0
    errors = []

    for item in items:
        try:
            targets = item.get("targets") or global_targets or []
            if not targets:
                errors.append(f"Item '{item['file_name']}': No targets selected")
                continue

            target_time = item.get("scheduled_time")
            if not target_time:
                # Default to next hour if unset
                tz = get_timezone(get_queue_settings().get("timezone", "Asia/Kolkata"))
                target_time = (datetime.now(tz) + timedelta(hours=1)).isoformat()

            tag_list = [t.strip() for t in (item.get("tags") or "").split(",") if t.strip()]

            job_record = schedule_post(
                video_path=item["video_path"],
                title=item["title"] or item["file_name"],
                caption=item.get("caption", ""),
                tags=tag_list,
                targets=targets,
                scheduled_time_iso=target_time,
                privacy_status=global_privacy,
                relative_web_url=item.get("relative_video_url"),
                platform_metadata=item.get("platform_metadata"),
                user_id=user_id or ""
            )

            update_bulk_item(item["id"], {
                "status": "SCHEDULED",
                "job_id": job_record["id"],
                "scheduled_time": target_time
            }, user_id=user_id)
            scheduled_count += 1
        except Exception as e:
            errors.append(f"Error scheduling '{item['file_name']}': {str(e)}")

    # Update batch status in database
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("UPDATE bulk_upload_batches SET status = 'SCHEDULED' WHERE id = ? AND user_id = ?", (batch_id, user_id))
        else:
            cursor.execute("UPDATE bulk_upload_batches SET status = 'SCHEDULED' WHERE id = ?", (batch_id,))
        conn.commit()

    return {
        "batch_id": batch_id,
        "scheduled_count": scheduled_count,
        "total_items": len(items),
        "errors": errors
    }
