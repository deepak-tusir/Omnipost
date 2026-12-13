"""
OmniPost - Media Library & Asset Manager (Module 04)
Organizes videos and creative assets into custom folders.
Tracks storage quotas, handles uploads, detects asset metadata, and provides reuse in Create Post.
"""
import os
import uuid
import shutil
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List, Optional
from fastapi import UploadFile

from backend.database import (
    create_media_folder,
    list_media_folders,
    delete_media_folder,
    add_media_file,
    list_media_files,
    get_media_stats,
    delete_media_file
)
from backend.config import UPLOAD_DIR
from backend.security import (
    MEDIA_EXTENSIONS,
    VIDEO_EXTENSIONS,
    DEFAULT_MAX_UPLOAD_BYTES,
    validate_and_save_upload,
)
from backend.video_validator import get_video_metadata
from backend.r2_storage import r2_storage


class MediaManager:
    STORAGE_QUOTA_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB per-user quota

    def list_folders(self, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return list_media_folders(user_id=user_id)

    def create_folder(self, name: str, parent_id: Optional[str] = None, user_id: str = "") -> Dict[str, Any]:
        if not name or not name.strip():
            raise ValueError("Folder name cannot be empty.")
        return create_media_folder(name=name.strip(), parent_id=parent_id, user_id=user_id)

    def delete_folder(self, folder_id: str, user_id: Optional[str] = None) -> bool:
        return delete_media_folder(folder_id=folder_id, user_id=user_id)

    def list_assets(
        self,
        folder_id: Optional[str] = None,
        file_type: Optional[str] = None,
        search: Optional[str] = None,
        user_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        return list_media_files(folder_id=folder_id, file_type=file_type, search=search, user_id=user_id)

    def upload_asset(self, file: UploadFile, folder_id: Optional[str] = None, user_id: str = "") -> Dict[str, Any]:
        stats = get_media_stats(user_id=user_id)
        used_bytes = int(stats.get("total_size_bytes", 0) or 0)
        remaining_bytes = self.STORAGE_QUOTA_BYTES - used_bytes
        if remaining_bytes <= 0:
            raise ValueError("Media Library storage quota (2.0 GB) is full. Delete old files to upload more.")

        saved_path, unique_name, file_size, safe_orig_name = validate_and_save_upload(
            file,
            allowed_extensions=MEDIA_EXTENSIONS,
            prefix_len=10,
            max_bytes=min(DEFAULT_MAX_UPLOAD_BYTES, remaining_bytes),
        )
        ext = os.path.splitext(safe_orig_name)[1].lower()
        is_video = ext in VIDEO_EXTENSIONS
        file_type = "video" if is_video else "image"

        duration = 0.0
        if is_video:
            try:
                meta = get_video_metadata(str(saved_path))
                duration = meta.get("duration", 0.0)
            except Exception:
                pass

        stored_path, rel_url = r2_storage.persist_uploaded_file(
            saved_path, unique_name, cleanup_local=True
        )

        return add_media_file(
            file_name=safe_orig_name,
            file_path=stored_path,
            relative_url=rel_url,
            folder_id=folder_id,
            file_type=file_type,
            file_size=file_size,
            duration=duration,
            user_id=user_id
        )

    def delete_asset(self, file_id: str, user_id: Optional[str] = None) -> bool:
        files = list_media_files(limit=1000, user_id=user_id)
        target = next((f for f in files if f["id"] == file_id), None)
        if not target:
            return False
        try:
            r2_storage.delete_media(target.get("file_path") or target.get("relative_url"))
        except Exception:
            pass
        return delete_media_file(file_id=file_id, user_id=user_id)

    def get_storage_quota_overview(self, user_id: Optional[str] = None) -> Dict[str, Any]:
        stats = get_media_stats(user_id=user_id)
        used_bytes = stats.get("total_size_bytes", 0)
        used_mb = round(used_bytes / (1024 * 1024), 2)
        used_gb = round(used_bytes / (1024 * 1024 * 1024), 2)
        quota_gb = round(self.STORAGE_QUOTA_BYTES / (1024 * 1024 * 1024), 1)
        used_percent = min(100.0, round((used_bytes / self.STORAGE_QUOTA_BYTES) * 100, 1))

        return {
            "storage_backend": "cloudflare_r2" if r2_storage.is_enabled() else "local",
            "total_files": stats.get("total_files", 0),
            "video_count": stats.get("video_count", 0),
            "image_count": stats.get("image_count", 0),
            "used_bytes": used_bytes,
            "used_mb": used_mb,
            "used_gb": used_gb,
            "quota_gb": quota_gb,
            "used_percent": used_percent
        }


# Global Singleton instance
media_manager = MediaManager()
