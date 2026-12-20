import os
import ssl
import time
import json
import socket
import http.client
import re
from pathlib import Path
from typing import Optional, List, Dict, Any, Callable
import httplib2
import google_auth_httplib2
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

from backend.config import (
    BASE_DIR,
    YOUTUBE_CLIENT_SECRETS_FILE,
    YOUTUBE_TOKEN_FILE,
    YOUTUBE_DEFAULT_PRIVACY,
    YOUTUBE_CATEGORY_ID,
    CREATOR_HANDLE
)

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/userinfo.profile"
]

_RETRYABLE_HTTP_STATUSES = {500, 502, 503, 504}


def _sanitize_youtube_text(raw_text: Optional[str], max_len: int, fallback: str = "") -> str:
    """YouTube Data API v3 rejects '<' and '>' in snippet.title and snippet.description."""
    text = (raw_text or "").replace("<", "(").replace(">", ")").strip()
    if not text:
        text = fallback
    return text[:max_len].strip()


def _clean_tags_for_youtube(raw_tags: Optional[List[str]]) -> List[str]:
    """
    YouTube Data API strictly validates snippet.tags:
    - Keywords must NOT start with '#' (hashtags belong in title/description)
    - Keywords cannot contain angle brackets '<', '>', quotes, commas, newlines, or emojis
    - Combined total character count of all tags cannot exceed 450 chars
    """
    if not raw_tags:
        return ["Shorts"]

    clean_list = []
    total_chars = 0
    for item in raw_tags:
        if not item:
            continue
        # Strip hashtags, quotes, angle brackets, commas, newlines
        s = str(item).strip().lstrip("#")
        s = re.sub(r'[#<>"\r\n\t,]', '', s).strip()
        # Keep alphanumeric, spaces, hyphens, and underscores (removes emojis and weird punctuation)
        s = re.sub(r'[^\w\s\-]', '', s).strip()
        if not s:
            continue
        # Max 40 chars per keyword
        s = s[:40]
        if total_chars + len(s) + 1 > 450:
            break
        if s.lower() not in [x.lower() for x in clean_list]:
            clean_list.append(s)
            total_chars += len(s) + 1

    if not any(x.lower() == "shorts" for x in clean_list):
        clean_list.append("Shorts")

    return clean_list


class YouTubeUploader:
    def __init__(
        self,
        client_secrets_file: Optional[Path] = None,
        token_file: Optional[Path] = None
    ):
        self.client_secrets_file = client_secrets_file or YOUTUBE_CLIENT_SECRETS_FILE
        self.token_file = token_file or YOUTUBE_TOKEN_FILE

    def get_credentials(
        self,
        custom_token_path: Optional[Path | str] = None,
        force_refresh: bool = False
    ) -> Credentials:
        """
        Loads saved user credentials from token file and refreshes via refresh_token cleanly.
        Never attempts interactive local browser OAuth on headless/cloud servers.
        """
        target_token_file = Path(custom_token_path) if custom_token_path else self.token_file
        if not target_token_file.is_absolute():
            target_token_file = BASE_DIR / target_token_file

        creds = None
        token_data: Dict[str, Any] = {}
        if target_token_file.exists():
            try:
                token_data = json.loads(target_token_file.read_text(encoding="utf-8"))
                # Inject env client credentials if missing from legacy token files
                if not token_data.get("client_id") and os.getenv("GOOGLE_CLIENT_ID"):
                    token_data["client_id"] = os.getenv("GOOGLE_CLIENT_ID").strip()
                if not token_data.get("client_secret") and os.getenv("GOOGLE_CLIENT_SECRET"):
                    token_data["client_secret"] = os.getenv("GOOGLE_CLIENT_SECRET").strip()
                # Preserve exact scopes granted at OAuth consent time to avoid invalid_scope on refresh
                file_scopes = token_data.get("scopes") or None
                creds = Credentials.from_authorized_user_info(token_data, scopes=file_scopes)
            except Exception as e:
                print(f"[YouTube] Error reading token file {target_token_file}: {e}")

        if not creds:
            raise RuntimeError(
                "YouTube credentials not found. Please open Social Accounts and click 'Connect YouTube' to authorize your channel."
            )

        if force_refresh or not creds.valid or not creds.token:
            if creds.refresh_token:
                try:
                    creds.refresh(Request())
                    target_token_file.parent.mkdir(parents=True, exist_ok=True)
                    with open(target_token_file, "w", encoding="utf-8") as token:
                        token.write(creds.to_json())
                except Exception as e:
                    err_str = str(e)
                    if "invalid_grant" in err_str.lower():
                        raise RuntimeError(
                            "YouTube authorization expired or revoked (invalid_grant). "
                            "Please open Social Accounts and click 'Connect YouTube' again."
                        )
                    raise RuntimeError(f"YouTube token refresh failed: {err_str}")
            else:
                if not os.getenv("RENDER") and self.client_secrets_file.exists():
                    flow = InstalledAppFlow.from_client_secrets_file(
                        str(self.client_secrets_file), SCOPES
                    )
                    creds = flow.run_local_server(port=0, prompt="consent")
                    target_token_file.parent.mkdir(parents=True, exist_ok=True)
                    with open(target_token_file, "w", encoding="utf-8") as token:
                        token.write(creds.to_json())
                else:
                    raise RuntimeError(
                        "YouTube refresh_token missing. Please reconnect YouTube in Social Accounts."
                    )

        return creds

    def get_channel_profile(self, custom_token_path: Optional[Path | str] = None) -> Dict[str, Any]:
        """
        Fetches the authenticated YouTube channel's title, custom URL, and thumbnail.
        """
        creds = self.get_credentials(custom_token_path)
        youtube = build("youtube", "v3", credentials=creds)
        res = youtube.channels().list(part="snippet", mine=True).execute()
        items = res.get("items", [])
        if items:
            snippet = items[0].get("snippet", {})
            return {
                "id": items[0].get("id"),
                "title": snippet.get("title"),
                "customUrl": snippet.get("customUrl"),
                "description": snippet.get("description", "")[:100]
            }
        return {"id": "unknown", "title": "YouTube Channel"}

    def upload_short(
        self,
        video_path: Path | str,
        title: str,
        description: str = "",
        tags: Optional[List[str]] = None,
        privacy_status: Optional[str] = None,
        category_id: Optional[str] = None,
        publish_at_iso: Optional[str] = None,
        custom_token_path: Optional[Path | str] = None,
        progress_callback: Optional[Callable[[float, str], None]] = None
    ) -> Dict[str, Any]:
        """
        Uploads a short-form vertical video to YouTube Shorts with optional scheduled publish time.
        """
        video_file = Path(video_path)
        if not video_file.exists():
            raise FileNotFoundError(f"Video file not found at: {video_file}")

        creds = self.get_credentials(custom_token_path)
        youtube = build("youtube", "v3", credentials=creds)

        # Prepare title & description for Shorts (strictly sanitized for YouTube Data API)
        clean_title = _sanitize_youtube_text(title, 100, fallback="OmniPost Short")
        if "#Shorts" not in clean_title and "#shorts" not in clean_title:
            if len(clean_title) + len(" #Shorts") <= 100:
                clean_title = f"{clean_title} #Shorts"

        clean_description = _sanitize_youtube_text(description, 4900, fallback=clean_title)
        if "#Shorts" not in clean_description and "#shorts" not in clean_description:
            clean_description = f"{clean_description}\n\n#Shorts\nUploaded by {CREATOR_HANDLE}"
        else:
            clean_description = f"{clean_description}\n\nUploaded by {CREATOR_HANDLE}"

        tags_list = _clean_tags_for_youtube(tags)

        category = category_id or YOUTUBE_CATEGORY_ID

        status_dict: Dict[str, Any] = {
            "selfDeclaredMadeForKids": False
        }

        # Handle scheduled publish
        if publish_at_iso:
            # YouTube requires privacyStatus to be "private" when publishAt is set
            status_dict["privacyStatus"] = "private"
            status_dict["publishAt"] = publish_at_iso
        else:
            status_dict["privacyStatus"] = privacy_status or YOUTUBE_DEFAULT_PRIVACY

        body = {
            "snippet": {
                "title": clean_title[:100],
                "description": clean_description[:5000],
                "tags": tags_list[:500],
                "categoryId": str(category)
            },
            "status": status_dict
        }

        chunk_size = 2 * 1024 * 1024  # 2MB safer chunks for cloud RAM & connection stability
        if progress_callback:
            progress_callback(5.0, "Initiating YouTube chunked upload...")

        def _execute_resumable(active_creds: Credentials) -> Dict[str, Any]:
            # Enforce 60s socket timeout per chunk so stalled sockets trigger retry instead of hanging 5-7 mins.
            # Also exclude HTTP 308 (YouTube Resumable Upload "Resume Incomplete") from httplib2 redirects,
            # matching googleapiclient.http.build_http() so chunked uploads don't fail with RedirectMissingLocation.
            raw_http = httplib2.Http(timeout=60)
            try:
                raw_http.redirect_codes = raw_http.redirect_codes - {308}
            except (AttributeError, TypeError):
                pass
            authed_http = google_auth_httplib2.AuthorizedHttp(active_creds, http=raw_http)
            yt_client = build("youtube", "v3", http=authed_http, cache_discovery=False)
            media = MediaFileUpload(
                str(video_file),
                chunksize=chunk_size,
                resumable=True,
                mimetype="video/*"
            )
            try:
                req = yt_client.videos().insert(
                    part=",".join(body.keys()),
                    body=body,
                    media_body=media
                )
                resp = None
                retries = 0
                max_retries = 6
                while resp is None:
                    try:
                        status, resp = req.next_chunk()
                        if status:
                            progress = float(status.progress()) * 100
                            if progress_callback:
                                progress_callback(
                                    progress,
                                    f"Uploading to YouTube: {int(progress)}%"
                                )
                        retries = 0
                    except HttpError as he:
                        if he.resp is not None and he.resp.status in _RETRYABLE_HTTP_STATUSES and retries < max_retries:
                            retries += 1
                            if progress_callback:
                                progress_callback(5.0, f"YouTube server busy (HTTP {he.resp.status}), retrying chunk ({retries}/{max_retries})...")
                            time.sleep(min(10, 2 * retries))
                            continue
                        raise
                    except (
                        TimeoutError,
                        socket.timeout,
                        ConnectionResetError,
                        BrokenPipeError,
                        ConnectionError,
                        ssl.SSLError,
                        http.client.HTTPException,
                        OSError,
                    ) as net_err:
                        retries += 1
                        err_name = type(net_err).__name__
                        if retries > max_retries:
                            raise RuntimeError(f"Network Timeout: YouTube connection failed after {max_retries} retries ({err_name})")
                        if progress_callback:
                            progress_callback(5.0, f"Network busy ({err_name}), retrying chunk ({retries}/{max_retries})...")
                        time.sleep(min(10, 2 * retries))
                return resp
            finally:
                try:
                    stream = media.stream()
                    if stream and not stream.closed:
                        stream.close()
                except Exception:
                    pass

        try:
            try:
                response = _execute_resumable(creds)
            except HttpError as he:
                if he.resp is not None and he.resp.status == 401 and creds.refresh_token:
                    if progress_callback:
                        progress_callback(5.0, "YouTube access token expired, refreshing and retrying...")
                    creds = self.get_credentials(custom_token_path, force_refresh=True)
                    response = _execute_resumable(creds)
                else:
                    raise
        except HttpError as he:
            err_details = ""
            err_reason = ""
            try:
                raw_json = json.loads(he.content.decode("utf-8"))
                err_obj = raw_json.get("error", {})
                err_details = err_obj.get("message", "")
                errs = err_obj.get("errors", [])
                if errs and isinstance(errs, list):
                    err_reason = errs[0].get("reason", "")
            except Exception:
                err_details = str(he)
            clean_err = (err_details or str(he)).replace("<", "[").replace(">", "]")
            reason_suffix = f" [{err_reason}]" if err_reason else ""
            raise RuntimeError(f"YouTube API Error (HTTP {he.resp.status}{reason_suffix}): {clean_err}")
        except Exception as e:
            clean_err = str(e).replace("<", "[").replace(">", "]") or repr(e)
            raise RuntimeError(f"YouTube Upload Failed: {clean_err}")

        video_id = response.get("id")
        shorts_url = f"https://youtube.com/shorts/{video_id}"
        watch_url = f"https://www.youtube.com/watch?v={video_id}"

        status_msg = f"Scheduled for {publish_at_iso}" if publish_at_iso else "Published"
        if progress_callback:
            progress_callback(100.0, f"YouTube Shorts ({status_msg}): {shorts_url}")

        return {
            "platform": "youtube",
            "success": True,
            "video_id": video_id,
            "url": shorts_url,
            "watch_url": watch_url,
            "title": clean_title,
            "privacy": status_dict.get("privacyStatus"),
            "publish_at": publish_at_iso
        }
