"""
OmniPost - Cloudflare R2 Object Storage Manager
Offloads uploaded videos & media assets from Render's ephemeral local disk to
Cloudflare R2 (S3-compatible API), with automatic local-disk fallback when R2
credentials are not configured.
"""
import os
import re
import mimetypes
from pathlib import Path
from typing import Optional, Tuple

try:
    import boto3
    from botocore.config import Config as BotoConfig
    from botocore.exceptions import ClientError
except ImportError:  # pragma: no cover - optional at import before pip install
    boto3 = None
    BotoConfig = None
    ClientError = Exception

from backend.config import UPLOAD_DIR

R2_URI_PREFIX = "r2://"
_SAFE_OBJECT_KEY_RE = re.compile(r"^uploads/[A-Za-z0-9._-]+$")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class R2StorageManager:
    """Thread-safe wrapper around Cloudflare R2 (S3-compatible object storage)."""

    def __init__(self):
        self._client = None
        self._client_sig: Optional[Tuple[str, str, str]] = None

    @staticmethod
    def _clean(val: Optional[str]) -> str:
        return (val or "").strip().strip('"').strip("'").strip()

    @property
    def account_id(self) -> str:
        return self._clean(os.getenv("R2_ACCOUNT_ID") or os.getenv("CLOUDFLARE_ACCOUNT_ID"))

    @property
    def access_key_id(self) -> str:
        return self._clean(os.getenv("R2_ACCESS_KEY_ID") or os.getenv("S3_ACCESS_KEY_ID"))

    @property
    def secret_access_key(self) -> str:
        return self._clean(os.getenv("R2_SECRET_ACCESS_KEY") or os.getenv("S3_SECRET_ACCESS_KEY"))

    @property
    def bucket_name(self) -> str:
        return self._clean(os.getenv("R2_BUCKET_NAME") or os.getenv("S3_BUCKET_NAME"))

    @property
    def endpoint_url(self) -> str:
        explicit = self._clean(os.getenv("R2_ENDPOINT_URL") or os.getenv("S3_ENDPOINT_URL")).rstrip("/")
        if explicit:
            if not explicit.startswith(("http://", "https://")):
                explicit = f"https://{explicit}"
            return explicit
        if self.account_id:
            return f"https://{self.account_id}.r2.cloudflarestorage.com"
        return ""

    @property
    def region_name(self) -> str:
        explicit = self._clean(os.getenv("R2_REGION") or os.getenv("S3_REGION"))
        if explicit:
            return explicit
        m = re.search(r"s3\.([a-z0-9-]+)\.backblazeb2\.com", self.endpoint_url, re.IGNORECASE)
        if m:
            return m.group(1)
        return "auto"

    @property
    def public_url(self) -> str:
        url = self._clean(os.getenv("R2_PUBLIC_URL") or os.getenv("S3_PUBLIC_URL")).rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        return url

    def is_enabled(self) -> bool:
        return bool(
            boto3 is not None
            and self.endpoint_url
            and self.access_key_id
            and self.secret_access_key
            and self.bucket_name
        )

    def _get_client(self):
        if not self.is_enabled():
            raise RuntimeError("Object storage is not configured.")
        sig = (self.endpoint_url, self.region_name, self.access_key_id, self.secret_access_key)
        if self._client is None or self._client_sig != sig:
            cfg = BotoConfig(signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"})
            self._client = boto3.client(
                "s3",
                endpoint_url=self.endpoint_url,
                aws_access_key_id=self.access_key_id,
                aws_secret_access_key=self.secret_access_key,
                region_name=self.region_name,
                config=cfg,
            )
            self._client_sig = sig
        return self._client

    @staticmethod
    def is_r2_uri(value: Optional[str]) -> bool:
        raw = (value or "").strip()
        if not raw.startswith(R2_URI_PREFIX):
            return False
        key = raw[len(R2_URI_PREFIX):]
        return bool(_SAFE_OBJECT_KEY_RE.match(key)) and ".." not in key

    @staticmethod
    def build_r2_uri(object_key: str) -> str:
        clean_key = object_key.lstrip("/")
        if not _SAFE_OBJECT_KEY_RE.match(clean_key) or ".." in clean_key:
            raise ValueError(f"Unsafe R2 object key: {object_key}")
        return f"{R2_URI_PREFIX}{clean_key}"

    @classmethod
    def extract_object_key(cls, path_or_uri: Optional[str]) -> Optional[str]:
        raw = (path_or_uri or "").strip()
        if not raw:
            return None
        if raw.startswith(R2_URI_PREFIX):
            key = raw[len(R2_URI_PREFIX):]
            return key if (_SAFE_OBJECT_KEY_RE.match(key) and ".." not in key) else None
        if _SAFE_OBJECT_KEY_RE.match(raw.lstrip("/")) and ".." not in raw:
            return raw.lstrip("/")
        name = Path(raw).name
        if name and _SAFE_FILENAME_RE.match(name) and ".." not in name:
            return f"uploads/{name}"
        return None

    def build_relative_url(self, unique_filename: str) -> str:
        clean_name = Path(unique_filename).name
        if not _SAFE_FILENAME_RE.match(clean_name):
            raise ValueError("Invalid media filename.")
        if self.is_enabled() and self.public_url:
            return f"{self.public_url}/uploads/{clean_name}"
        return f"uploads/{clean_name}"

    def upload_local_file(self, local_path: Path, object_key: str) -> str:
        client = self._get_client()
        if not _SAFE_OBJECT_KEY_RE.match(object_key) or ".." in object_key:
            raise ValueError(f"Invalid R2 object key: {object_key}")
        content_type, _ = mimetypes.guess_type(str(local_path))
        extra_args = {"ContentType": content_type} if content_type else None
        if extra_args:
            client.upload_file(str(local_path), self.bucket_name, object_key, ExtraArgs=extra_args)
        else:
            client.upload_file(str(local_path), self.bucket_name, object_key)
        return self.build_r2_uri(object_key)

    def persist_uploaded_file(
        self,
        local_path: Path,
        unique_filename: str,
        cleanup_local: bool = True
    ) -> Tuple[str, str]:
        """
        If R2 is enabled, uploads local_path to Cloudflare R2 and optionally removes the
        local Render copy immediately to keep server disk usage near zero.
        Returns (stored_video_path, relative_or_public_url).
        """
        rel_url = self.build_relative_url(unique_filename)
        if not self.is_enabled():
            return str(local_path), rel_url

        object_key = f"uploads/{Path(unique_filename).name}"
        r2_uri = self.upload_local_file(local_path, object_key)

        if cleanup_local:
            self.cleanup_temp_local(local_path)
            return r2_uri, rel_url

        return str(local_path), rel_url

    def object_exists(self, path_or_uri: Optional[str]) -> bool:
        if not self.is_enabled():
            return False
        object_key = self.extract_object_key(path_or_uri)
        if not object_key:
            return False
        try:
            self._get_client().head_object(Bucket=self.bucket_name, Key=object_key)
            return True
        except Exception:
            return False

    def ensure_local_file(self, video_path: Path | str) -> Tuple[Path, bool]:
        """
        Returns (local_file_path, downloaded_from_r2).
        If the file exists inside UPLOAD_DIR (or directly on disk), returns it as-is.
        Otherwise downloads it from Cloudflare R2 to a temporary file inside UPLOAD_DIR.
        """
        raw = str(video_path or "").strip()
        if not raw:
            raise FileNotFoundError("Video path is empty.")

        if not self.is_r2_uri(raw):
            direct = Path(raw)
            if direct.is_file():
                return direct, False
            fallback = UPLOAD_DIR / direct.name
            if fallback.is_file():
                return fallback, False

        object_key = self.extract_object_key(raw)
        if not self.is_enabled() or not object_key:
            raise FileNotFoundError(f"Video file not found on disk: {raw}")

        dest_path = (UPLOAD_DIR / Path(object_key).name).resolve()
        if not dest_path.is_relative_to(UPLOAD_DIR.resolve()):
            raise ValueError("Resolved destination outside UPLOAD_DIR.")

        if dest_path.is_file():
            return dest_path, False

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = dest_path.with_suffix(dest_path.suffix + ".r2tmp")
        try:
            self._get_client().download_file(self.bucket_name, object_key, str(tmp_path))
            tmp_path.replace(dest_path)
        except Exception as e:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise FileNotFoundError(f"Failed to fetch media '{object_key}' from Cloudflare R2: {e}")

        return dest_path, True

    def cleanup_temp_local(self, local_path: Path | str) -> bool:
        """Removes a temporary file inside UPLOAD_DIR only when R2 is active."""
        if not self.is_enabled() or not local_path:
            return False
        raw = str(local_path).strip()
        if self.is_r2_uri(raw):
            return False
        try:
            p = Path(raw).resolve()
            if p.is_relative_to(UPLOAD_DIR.resolve()) and p.is_file():
                p.unlink()
                return True
        except Exception:
            pass
        return False

    def get_presigned_url(self, object_key: str, expires_in: int = 3600) -> Optional[str]:
        if not self.is_enabled() or not object_key:
            return None
        if not _SAFE_OBJECT_KEY_RE.match(object_key) or ".." in object_key:
            return None
        try:
            return self._get_client().generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket_name, "Key": object_key},
                ExpiresIn=expires_in,
            )
        except Exception:
            return None

    def get_delivery_url(
        self,
        relative_url: Optional[str] = None,
        video_path: Optional[str] = None,
        expires_in: int = 3600
    ) -> Optional[str]:
        """Returns a directly fetchable HTTPS URL (R2 Public URL or Presigned URL) if configured."""
        rel = (relative_url or "").strip()
        if rel.startswith(("http://", "https://")):
            return rel
        if not self.is_enabled():
            return None
        key = self.extract_object_key(video_path or rel)
        if not key:
            return None
        if self.public_url:
            return f"{self.public_url}/{key}"
        return self.get_presigned_url(key, expires_in=expires_in)

    def delete_media(self, path_or_uri: Optional[str]) -> bool:
        deleted_any = False
        if self.is_enabled():
            object_key = self.extract_object_key(path_or_uri)
            if object_key:
                try:
                    self._get_client().delete_object(Bucket=self.bucket_name, Key=object_key)
                    deleted_any = True
                except Exception:
                    pass
        if path_or_uri and not self.is_r2_uri(str(path_or_uri)):
            try:
                p = Path(str(path_or_uri)).resolve()
                if p.is_relative_to(UPLOAD_DIR.resolve()) and p.exists():
                    p.unlink()
                    deleted_any = True
            except Exception:
                pass
        return deleted_any


r2_storage = R2StorageManager()
