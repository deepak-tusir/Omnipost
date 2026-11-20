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
from backend.video_validator import get_video_metadata


class MediaManager:
    STORAGE_QUOTA_BYTES = 5 * 1024 * 1024 * 1024  # 5 GB default local quota

    def list_folders(self) -> List[Dict[str, Any]]:
        return list_media_folders()

    def create_folder(self, name: str, parent_id: Optional[str] = None) -> Dict[str, Any]:
        if not name or not name.strip():
            raise ValueError("Folder name cannot be empty.")
        return create_media_folder(name=name.strip(), parent_id=parent_id)

    def delete_folder(self, folder_id: str) -> bool:
        return delete_media_folder(folder_id=folder_id)

    def list_assets(
        self,
        folder_id: Optional[str] = None,
        file_type: Optional[str] = None,
        search: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        return list_media_files(folder_id=folder_id, file_type=file_type, search=search)

    def upload_asset(self, file: UploadFile, folder_id: Optional[str] = None) -> Dict[str, Any]:
        ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
        is_video = ext in ("mp4", "mov", "webm", "avi", "mkv")
        file_type = "video" if is_video else "image"

        unique_name = f"{uuid.uuid4().hex[:10]}_{file.filename.replace(' ', '_')}"
        saved_path = UPLOAD_DIR / unique_name

        with open(saved_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        file_size = saved_path.stat().st_size
        rel_url = f"uploads/{unique_name}"
        duration = 0.0

        if is_video:
            try:
                meta = get_video_metadata(str(saved_path))
                duration = meta.get("duration", 0.0)
            except Exception:
                pass

        return add_media_file(
            file_name=file.filename,
            file_path=str(saved_path),
            relative_url=rel_url,
            folder_id=folder_id,
            file_type=file_type,
            file_size=file_size,
            duration=duration
        )

    def delete_asset(self, file_id: str) -> bool:
        files = list_media_files(limit=1000)
        target = next((f for f in files if f["id"] == file_id), None)
        if target:
            try:
                p = Path(target["file_path"])
                if p.exists():
                    p.unlink()
            except Exception:
                pass
        return delete_media_file(file_id=file_id)

    def get_storage_quota_overview(self) -> Dict[str, Any]:
        stats = get_media_stats()
        used_bytes = stats.get("total_size_bytes", 0)
        used_mb = round(used_bytes / (1024 * 1024), 2)
        used_gb = round(used_bytes / (1024 * 1024 * 1024), 2)
        quota_gb = round(self.STORAGE_QUOTA_BYTES / (1024 * 1024 * 1024), 1)
        used_percent = min(100.0, round((used_bytes / self.STORAGE_QUOTA_BYTES) * 100, 1))

        return {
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
