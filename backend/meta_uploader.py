import time
from pathlib import Path
from typing import Optional, Dict, Any, Callable
import requests

from backend.config import (
    META_BASE_URL,
    META_USER_ACCESS_TOKEN,
    FACEBOOK_PAGE_ID,
    FACEBOOK_PAGE_ACCESS_TOKEN,
    INSTAGRAM_BUSINESS_ACCOUNT_ID,
    PUBLIC_BASE_URL
)


class MetaUploader:
    def __init__(
        self,
        fb_page_id: Optional[str] = None,
        fb_page_token: Optional[str] = None,
        ig_user_id: Optional[str] = None,
        user_token: Optional[str] = None,
        public_base_url: Optional[str] = None
    ):
        self.default_fb_page_id = fb_page_id or FACEBOOK_PAGE_ID
        self.default_fb_page_token = fb_page_token or FACEBOOK_PAGE_ACCESS_TOKEN
        self.default_ig_user_id = ig_user_id or INSTAGRAM_BUSINESS_ACCOUNT_ID
        self.default_user_token = user_token or META_USER_ACCESS_TOKEN or self.default_fb_page_token
        raw_pub = (public_base_url or PUBLIC_BASE_URL or "").strip()
        if raw_pub and not raw_pub.startswith("http://") and not raw_pub.startswith("https://"):
            raw_pub = f"https://{raw_pub}"
        self.public_base_url = raw_pub.rstrip("/")

    def _upload_binary_with_retries(
        self,
        upload_url: str,
        headers: Dict[str, str],
        video_file: Path,
        platform_label: str,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        base_progress: float = 30.0,
        max_retries: int = 2
    ) -> requests.Response:
        """
        Streams video bytes to Meta rupload endpoints using bounded (connect, read)
        socket timeouts and exponential backoff on transient failures instead of
        hanging indefinitely until a 5-7 minute timeout fires.
        """
        last_error: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            try:
                if attempt > 0 and progress_callback:
                    progress_callback(
                        base_progress,
                        f"[{platform_label}] Retrying binary upload ({attempt}/{max_retries})..."
                    )
                with open(video_file, "rb") as f:
                    upload_res = requests.post(
                        upload_url,
                        headers=headers,
                        data=f,
                        timeout=(25, 120)
                    )

                if upload_res.status_code >= 500 and attempt < max_retries:
                    last_error = RuntimeError(
                        f"{platform_label} Binary Upload HTTP {upload_res.status_code}: {upload_res.text[:300]}"
                    )
                    time.sleep(min(8, 2 ** attempt))
                    continue

                if upload_res.status_code not in (200, 201):
                    raise RuntimeError(
                        f"{platform_label} Binary Upload Failed ({upload_res.status_code}): {upload_res.text[:300]}"
                    )

                try:
                    up_json = upload_res.json()
                    if isinstance(up_json, dict) and (up_json.get("success") is False or "error" in up_json):
                        raise RuntimeError(f"{platform_label} Binary Upload API Error: {up_json}")
                except ValueError:
                    pass

                return upload_res

            except (
                requests.exceptions.Timeout,
                requests.exceptions.ConnectionError,
                requests.exceptions.ChunkedEncodingError,
            ) as net_err:
                last_error = net_err
                if attempt >= max_retries:
                    break
                time.sleep(min(8, 2 ** attempt))

        raise RuntimeError(
            f"{platform_label} Binary Upload timed out or failed after {max_retries + 1} attempts: {last_error}"
        )

    def _post_meta_form_with_retries(
        self,
        url: str,
        payload: Dict[str, Any],
        step_label: str,
        timeout: tuple[int, int] = (15, 60),
        max_retries: int = 2
    ) -> Dict[str, Any]:
        """Posts form/JSON API steps to Meta Graph API with retry + non-JSON gateway guard."""
        last_error: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            try:
                res = requests.post(url, data=payload, timeout=timeout)
                if res.status_code >= 500 and attempt < max_retries:
                    last_error = RuntimeError(f"{step_label} HTTP {res.status_code}: {res.text[:300]}")
                    time.sleep(min(6, 2 ** attempt))
                    continue
                try:
                    data = res.json()
                except ValueError:
                    raise RuntimeError(f"{step_label} returned non-JSON response (HTTP {res.status_code}): {res.text[:300]}")
                if not isinstance(data, dict):
                    raise RuntimeError(f"{step_label} returned unexpected response: {str(data)[:300]}")
                return data
            except (
                requests.exceptions.Timeout,
                requests.exceptions.ConnectionError,
                requests.exceptions.ChunkedEncodingError,
            ) as net_err:
                last_error = net_err
                if attempt >= max_retries:
                    break
                time.sleep(min(6, 2 ** attempt))
        raise RuntimeError(f"{step_label} failed after {max_retries + 1} attempts: {last_error}")

    # --------------------------------------------------------------------------
    # FACEBOOK PAGE REELS UPLOAD (Multi-Page & Scheduling Support)
    # --------------------------------------------------------------------------
    def upload_facebook_reel(
        self,
        video_path: Path | str,
        description: str,
        page_id: Optional[str] = None,
        page_token: Optional[str] = None,
        scheduled_publish_time: Optional[int] = None,  # Unix timestamp
        progress_callback: Optional[Callable[[float, str], None]] = None
    ) -> Dict[str, Any]:
        video_file = Path(video_path)
        if not video_file.exists():
            raise FileNotFoundError(f"Video file not found: {video_file}")

        target_page_id = page_id or self.default_fb_page_id
        target_page_token = page_token or self.default_fb_page_token

        if not target_page_id or not target_page_token:
            raise ValueError(
                f"Facebook Page ID or Token is missing for target '{target_page_id}'."
            )

        file_size = video_file.stat().st_size

        if progress_callback:
            progress_callback(10.0, f"[Facebook: {target_page_id}] Initializing upload session...")

        # Phase 1: Initialize upload session
        init_url = f"{META_BASE_URL}/{target_page_id}/video_reels"
        init_payload = {
            "upload_phase": "start",
            "access_token": target_page_token
        }
        data = self._post_meta_form_with_retries(init_url, init_payload, "Meta FB Init", timeout=(15, 30))

        if "error" in data:
            raise RuntimeError(f"Meta FB Init Error: {data['error'].get('message', data['error'])}")

        video_id = data.get("video_id")
        upload_url = data.get("upload_url")

        if not video_id or not upload_url:
            raise RuntimeError(f"Failed to obtain upload session from Facebook: {data}")

        if progress_callback:
            progress_callback(30.0, f"[Facebook] Uploading binary ({round(file_size/(1024*1024), 2)} MB)...")

        # Phase 2: Upload binary bytes to upload_url with chunk/socket timeout + retry
        headers = {
            "Authorization": f"OAuth {target_page_token}",
            "offset": "0",
            "file_size": str(file_size),
            "Content-Type": "application/octet-stream",
        }
        upload_res = self._upload_binary_with_retries(
            upload_url=upload_url,
            headers=headers,
            video_file=video_file,
            platform_label="Facebook",
            progress_callback=progress_callback,
            base_progress=30.0,
        )

        if progress_callback:
            progress_callback(75.0, "[Facebook] Finalizing publication...")

        # Phase 3: Finish upload & publish / schedule Reel
        finish_payload = {
            "upload_phase": "finish",
            "access_token": target_page_token,
            "video_id": video_id,
            "description": description
        }

        if scheduled_publish_time:
            finish_payload["video_state"] = "SCHEDULED"
            finish_payload["scheduled_publish_time"] = str(scheduled_publish_time)
        else:
            finish_payload["video_state"] = "PUBLISHED"

        finish_data = self._post_meta_form_with_retries(init_url, finish_payload, "Facebook Finish", timeout=(15, 45))

        if "error" in finish_data or finish_data.get("success") is False:
            err_detail = finish_data.get("error", {}).get("message") if isinstance(finish_data.get("error"), dict) else finish_data
            raise RuntimeError(f"Facebook Finish Error: {err_detail}")

        # Phase 4: Poll Meta video status so silent async transcode/processing failures are caught
        if progress_callback:
            progress_callback(82.0, f"[Facebook] Verifying Reel processing ({video_id})...")

        status_url = f"{META_BASE_URL}/{video_id}"
        max_poll_attempts = 20  # up to ~60s
        for attempt in range(1, max_poll_attempts + 1):
            try:
                st_res = requests.get(
                    status_url,
                    params={"fields": "status", "access_token": target_page_token},
                    timeout=15
                )
                if st_res.ok:
                    st_obj = st_res.json().get("status") or {}
                    v_status = str(st_obj.get("video_status") or "").lower()
                    up_phase = str((st_obj.get("uploading_phase") or {}).get("status") or "").lower()
                    proc_phase = str((st_obj.get("processing_phase") or {}).get("status") or "").lower()
                    pub_phase = str((st_obj.get("publishing_phase") or {}).get("status") or "").lower()

                    for phase_name, phase_dict in (
                        ("uploading_phase", st_obj.get("uploading_phase")),
                        ("processing_phase", st_obj.get("processing_phase")),
                        ("publishing_phase", st_obj.get("publishing_phase")),
                    ):
                        if isinstance(phase_dict, dict) and (
                            str(phase_dict.get("status") or "").lower() == "error" or phase_dict.get("errors")
                        ):
                            errs = phase_dict.get("errors") or phase_dict
                            raise RuntimeError(f"Facebook {phase_name} failed: {errs}")

                    if v_status == "error":
                        raise RuntimeError(f"Facebook video processing failed: {st_obj}")

                    if pub_phase == "complete" or (
                        scheduled_publish_time and (v_status in ("ready", "complete") or proc_phase == "complete")
                    ) or (
                        v_status in ("ready", "complete") and proc_phase == "complete" and pub_phase != "in_progress"
                    ):
                        break

                    if progress_callback:
                        progress_callback(
                            82.0 + min(15.0, attempt * 0.75),
                            f"[Facebook] Processing Reel ({v_status or proc_phase or 'in_progress'})..."
                        )
            except RuntimeError:
                raise
            except Exception:
                pass
            time.sleep(3)

        post_url = f"https://www.facebook.com/watch/?v={video_id}"

        status_label = f"Scheduled for {scheduled_publish_time}" if scheduled_publish_time else "Published"
        if progress_callback:
            progress_callback(100.0, f"[Facebook] Reel {status_label}: {post_url}")

        return {
            "platform": "facebook",
            "success": True,
            "page_id": target_page_id,
            "video_id": video_id,
            "url": post_url,
            "scheduled": bool(scheduled_publish_time),
            "response": finish_data
        }

    # --------------------------------------------------------------------------
    # INSTAGRAM REELS UPLOAD (Multi-Account Support)
    # --------------------------------------------------------------------------
    def upload_instagram_reel(
        self,
        video_path: Path | str,
        caption: str,
        ig_user_id: Optional[str] = None,
        access_token: Optional[str] = None,
        relative_video_url_path: Optional[str] = None,
        api_base_url: Optional[str] = None,
        progress_callback: Optional[Callable[[float, str], None]] = None
    ) -> Dict[str, Any]:
        video_file = Path(video_path)
        if not video_file.exists():
            raise FileNotFoundError(f"Video file not found: {video_file}")

        target_ig_id = ig_user_id or self.default_ig_user_id
        target_token = access_token or self.default_fb_page_token or self.default_user_token
        ig_api_base = (api_base_url or META_BASE_URL).rstrip("/")

        if not target_ig_id:
            raise ValueError("Target Instagram Business Account ID is missing.")
        if not target_token:
            raise ValueError("Meta access token is missing.")

        video_url = None
        if relative_video_url_path:
            if str(relative_video_url_path).startswith(("http://", "https://")):
                video_url = str(relative_video_url_path)
            elif self.public_base_url:
                video_url = f"{self.public_base_url}/{relative_video_url_path.lstrip('/')}"

        if progress_callback:
            progress_callback(10.0, f"[Instagram: {target_ig_id}] Creating media container...")

        container_url = f"{ig_api_base}/{target_ig_id}/media"
        container_payload = {
            "media_type": "REELS",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": target_token
        }

        if video_url:
            container_payload["video_url"] = video_url
            data = self._post_meta_form_with_retries(container_url, container_payload, "Instagram Container Init", timeout=(15, 60))
        else:
            container_payload["upload_type"] = "resumable"
            data = self._post_meta_form_with_retries(container_url, container_payload, "Instagram Container Init", timeout=(15, 60))

            if "uri" in data:
                upload_uri = data["uri"]
                file_size = video_file.stat().st_size
                headers = {
                    "Authorization": f"OAuth {target_token}",
                    "offset": "0",
                    "file_size": str(file_size),
                    "Content-Type": "application/octet-stream",
                }
                if progress_callback:
                    progress_callback(30.0, "[Instagram] Uploading video binary chunks...")
                self._upload_binary_with_retries(
                    upload_url=upload_uri,
                    headers=headers,
                    video_file=video_file,
                    platform_label="Instagram",
                    progress_callback=progress_callback,
                    base_progress=30.0,
                )

        if "error" in data:
            error_msg = data["error"].get("message", str(data["error"]))
            if "video_url" in error_msg or "upload_type" in error_msg:
                raise RuntimeError(
                    f"Instagram API Error: {error_msg}. "
                    "Note: Set PUBLIC_BASE_URL in your .env or run ngrok http 8000!"
                )
            raise RuntimeError(f"Instagram Container Error: {error_msg}")

        container_id = data.get("id")
        if not container_id:
            raise RuntimeError(f"Failed to create Instagram container: {data}")

        # Poll status
        if progress_callback:
            progress_callback(50.0, f"[Instagram] Container created ({container_id}). Processing...")

        status_url = f"{ig_api_base}/{container_id}"
        max_attempts = 45
        attempt = 0
        container_ready = False

        while attempt < max_attempts:
            time.sleep(3)
            attempt += 1
            try:
                check_res = requests.get(
                    status_url,
                    params={"fields": "status_code,status", "access_token": target_token},
                    timeout=(15, 25)
                )
                if not check_res.ok:
                    continue
                check_data = check_res.json()
            except Exception:
                continue
            status_code = str(check_data.get("status_code", "")).upper()

            if progress_callback:
                progress_callback(
                    50.0 + min(35.0, attempt * 1.2),
                    f"[Instagram] Processing: {status_code or 'IN_PROGRESS'} ({attempt}/{max_attempts})..."
                )

            if status_code == "FINISHED":
                container_ready = True
                break
            elif status_code in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram media processing failed: {check_data}")

        if not container_ready:
            raise TimeoutError("Instagram video processing timed out after 135 seconds.")

        # Publish container
        if progress_callback:
            progress_callback(90.0, "[Instagram] Publishing Reel...")

        publish_url = f"{ig_api_base}/{target_ig_id}/media_publish"
        publish_payload = {
            "creation_id": container_id,
            "access_token": target_token
        }
        pub_data = self._post_meta_form_with_retries(publish_url, publish_payload, "Instagram Publish", timeout=(15, 60))

        if "error" in pub_data:
            raise RuntimeError(f"Instagram Publish Error: {pub_data['error'].get('message', pub_data['error'])}")

        media_id = pub_data.get("id")
        permalink = None
        try:
            media_info_url = f"{META_BASE_URL}/{media_id}"
            info_res = requests.get(
                media_info_url,
                params={"fields": "permalink", "access_token": target_token},
                timeout=15
            )
            info_data = info_res.json()
            permalink = info_data.get("permalink")
        except Exception:
            permalink = f"https://www.instagram.com/reel/{media_id}"

        display_url = permalink or f"https://www.instagram.com/p/{media_id}/"

        if progress_callback:
            progress_callback(100.0, f"[Instagram] Reel published: {display_url}")

        return {
            "platform": "instagram",
            "success": True,
            "account_id": target_ig_id,
            "media_id": media_id,
            "url": display_url,
            "response": pub_data
        }
