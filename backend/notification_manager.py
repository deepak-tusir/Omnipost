"""
OmniPost - Notification Engine (Module 05)
Dispatches in-app alerts and notifications for publishing outcomes, schedule reminders,
and platform error alerts with 1-click retry actions.
"""
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime

from backend.database import (
    create_notification,
    list_notifications,
    mark_notification_as_read,
    mark_all_notifications_as_read,
    delete_notification,
    get_unread_notifications_count,
    get_notification_preferences,
    update_notification_preferences
)

logger = logging.getLogger(__name__)


class NotificationManager:
    def notify_publish_success(self, post_id: str, title: str, targets: List[str], user_id: str = ""):
        target_str = ", ".join(targets) if targets else "Connected Channels"
        create_notification(
            type="SUCCESS",
            title="Post Published Successfully! 🚀",
            message=f"'{title}' went live on {target_str}.",
            link="#history",
            metadata={"post_id": post_id, "targets": targets},
            user_id=user_id
        )

    def notify_publish_failure(self, post_id: str, title: str, errors: Dict[str, Any], user_id: str = ""):
        err_msg = ""
        if isinstance(errors, dict) and errors:
            first_err = list(errors.values())[0]
            err_msg = f": {str(first_err)[:80]}"
        create_notification(
            type="ERROR",
            title="Upload Failed ⚠️",
            message=f"'{title}' encountered an error{err_msg}. Click to review and retry.",
            link="#history",
            metadata={"post_id": post_id, "errors": errors, "retryable": True},
            user_id=user_id
        )

    def notify_schedule_created(self, post_id: str, title: str, scheduled_time_iso: str, user_id: str = ""):
        create_notification(
            type="INFO",
            title="Post Scheduled 📅",
            message=f"'{title}' is queued for {scheduled_time_iso.replace('T', ' ')[:16]}.",
            link="#queue",
            metadata={"post_id": post_id, "scheduled_time": scheduled_time_iso},
            user_id=user_id
        )

    def get_notifications(self, unread_only: bool = False, limit: int = 40, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return list_notifications(unread_only=unread_only, limit=limit, user_id=user_id)

    def get_unread_count(self, user_id: Optional[str] = None) -> int:
        return get_unread_notifications_count(user_id=user_id)

    def mark_read(self, notif_id: str, user_id: Optional[str] = None) -> bool:
        return mark_notification_as_read(notif_id=notif_id, user_id=user_id)

    def mark_all_read(self, user_id: Optional[str] = None) -> bool:
        return mark_all_notifications_as_read(user_id=user_id)

    def remove(self, notif_id: str, user_id: Optional[str] = None) -> bool:
        return delete_notification(notif_id=notif_id, user_id=user_id)

    def get_preferences(self) -> Dict[str, Any]:
        return get_notification_preferences()

    def update_preferences(self, in_app: bool, email_enabled: bool, email_recipient: str = "") -> bool:
        return update_notification_preferences(
            in_app=in_app,
            email_enabled=email_enabled,
            email_recipient=email_recipient
        )


# Global Singleton instance
notification_manager = NotificationManager()
