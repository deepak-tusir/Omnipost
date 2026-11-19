import os
import time
import json
import socket
import re
from pathlib import Path
from typing import Optional, List, Dict, Any, Callable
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
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.readonly"
]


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

    def get_credentials(self, custom_token_path: Optional[Path | str] = None) -> Credentials:
        """
        Loads saved user credentials from token file or runs local OAuth consent flow.
        """
        target_token_file = Path(custom_token_path) if custom_token_path else self.token_file
        if not target_token_file.is_absolute():
            target_token_file = BASE_DIR / target_token_file

        creds = None
        if target_token_file.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(target_token_file), SCOPES)
            except Exception as e:
                print(f"[YouTube] Error reading token file {target_token_file}: {e}")

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except Exception as e:
                    print(f"[YouTube] Refresh failed: {e}. Re-authenticating...")
                    creds = None

            if not creds:
                if not self.client_secrets_file.exists():
                    raise FileNotFoundError(
                        f"YouTube client_secrets.json not found at '{self.client_secrets_file}'. "
                        "Download it from Google Cloud Console as instructed in credentials_guide.md"
                    )

                flow = InstalledAppFlow.from_client_secrets_file(
                    str(self.client_secrets_file), SCOPES
                )
                creds = flow.run_local_server(port=0, prompt="consent")

            # Ensure parent directories exist
            target_token_file.parent.mkdir(parents=True, exist_ok=True)
            with open(target_token_file, "w") as token:
                token.write(creds.to_json())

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

        # Prepare title & description for Shorts
        clean_title = title.strip()
        if "#Shorts" not in clean_title and "#shorts" not in clean_title:
            if len(clean_title) + len(" #Shorts") <= 100:
                clean_title = f"{clean_title} #Shorts"

        clean_description = description.strip()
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

        chunk_size = 5 * 1024 * 1024  # 5MB
        media = MediaFileUpload(
            str(video_file),
            chunksize=chunk_size,
            resumable=True,
            mimetype="video/*"
        )

        request = youtube.videos().insert(
            part=",".join(body.keys()),
            body=body,
            media_body=media
        )

        response = None
        if progress_callback:
            progress_callback(5.0, "Initiating YouTube chunked upload...")

        try:
            retries = 0
            max_retries = 5
            while response is None:
                try:
                    status, response = request.next_chunk()
                    if status:
                        progress = float(status.progress()) * 100
                        if progress_callback:
                            progress_callback(
                                progress,
                                f"Uploading to YouTube: {int(progress)}%"
                            )
                    retries = 0
                except (TimeoutError, socket.timeout, ConnectionResetError, BrokenPipeError, ConnectionError) as net_err:
                    retries += 1
                    err_name = type(net_err).__name__
                    if retries > max_retries:
                        raise RuntimeError(f"Network Timeout: YouTube connection failed after multiple retries ({err_name})")
                    if progress_callback:
                        progress_callback(5.0, f"Network busy, retrying upload chunk (Attempt {retries}/{max_retries})...")
                    time.sleep(2)
        except HttpError as he:
            err_details = ""
            try:
                raw_json = json.loads(he.content.decode("utf-8"))
                err_details = raw_json.get("error", {}).get("message", "")
            except Exception:
                err_details = str(he)
            clean_err = (err_details or str(he)).replace("<", "[").replace(">", "]")
            raise RuntimeError(f"YouTube API Error (HTTP {he.resp.status}): {clean_err}")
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
