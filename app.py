import os
import re
import json
import shutil
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import List, Optional, Dict, Any
from contextlib import asynccontextmanager

import urllib.parse
from fastapi import FastAPI, File, UploadFile, Form, BackgroundTasks, HTTPException, Body, Query
from fastapi.responses import HTMLResponse, JSONResponse, Response, RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from backend.config import (
    BASE_DIR,
    UPLOAD_DIR,
    APP_HOST,
    APP_PORT,
    get_platform_statuses,
    CREATOR_HANDLE
)
from backend.orchestrator import Orchestrator
from backend.accounts_manager import AccountsManager
from backend.settings_manager import (
    get_current_settings,
    update_env_settings,
    save_uploaded_client_secrets
)
from backend.scheduler import (
    get_scheduler,
    schedule_post,
    list_scheduled_jobs,
    cancel_scheduled_job,
    reschedule_job,
    parse_iso_datetime,
    restore_scheduled_jobs_on_startup,
    trigger_due_sweep_if_needed
)
from backend.database import (
    get_dashboard_stats,
    list_posts,
    get_post,
    create_post,
    update_post,
    delete_post,
    get_calendar_events,
    reschedule_post,
    list_templates,
    create_template,
    delete_template,
    get_queue_settings,
    update_queue_settings,
    save_ai_generation,
    list_ai_generations,
    get_ai_generation,
    delete_ai_generation,
    get_ai_usage_stats,
    create_bulk_batch,
    add_bulk_item,
    get_bulk_batch,
    get_bulk_batch_items,
    list_bulk_batches,
    update_bulk_item,
    delete_bulk_batch,
    delete_bulk_item,
    backfill_legacy_user_ownership
)
from backend.ai_assistant import AIAssistant
from backend.bulk_uploader import calculate_schedule_times, execute_bulk_scheduling
from backend.analytics_manager import analytics_manager
from backend.media_manager import media_manager
from backend.notification_manager import notification_manager
from backend.oauth_manager import oauth_manager
from backend.security import (
    MEDIA_EXTENSIONS,
    VIDEO_EXTENSIONS,
    check_rate_limit,
    validate_and_save_upload,
    resolve_upload_path,
    is_safe_media_reference,
    sanitize_account_for_client,
    sanitize_accounts_map,
    parse_verified_oauth_state
)
from backend.r2_storage import r2_storage
from backend.auth_manager import (
    auth_manager,
    create_access_token,
    set_auth_cookie,
    clear_auth_cookie,
    revoke_request_token
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Optional: Auto-seed primary admin from Env Vars on ephemeral cloud hosts (like Render Free)
    admin_email = (os.getenv("ADMIN_EMAIL") or "").strip()
    admin_pwd = (os.getenv("ADMIN_PASSWORD") or "").strip()
    admin_name = (os.getenv("ADMIN_NAME") or "Admin").strip()
    if admin_email and admin_pwd and not auth_manager.has_any_users():
        try:
            auth_manager.register(name=admin_name, email=admin_email, password=admin_pwd)
        except Exception:
            pass

    # One-time backfill of any legacy unowned rows to the primary admin
    try:
        admin_id = accounts_mgr._get_default_admin_id()
        if admin_id:
            backfill_legacy_user_ownership(admin_id)
    except Exception:
        pass

    # Startup: Start scheduler & restore scheduled jobs
    get_scheduler()
    restore_scheduled_jobs_on_startup()
    yield
    # Shutdown
    scheduler = get_scheduler()
    if scheduler.running:
        scheduler.shutdown(wait=False)

app = FastAPI(
    title="OmniPost – Multi-Platform Cross-Poster & Scheduler",
    description="Automated posting & scheduling to multiple YouTube channels, Instagram accounts, and Facebook pages",
    version="2.0.0",
    lifespan=lifespan
)

STATIC_DIR = BASE_DIR / "web" / "static"
TEMPLATES_DIR = BASE_DIR / "web" / "templates"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/uploads/{file_name}")
async def serve_uploaded_media(file_name: str):
    """Serves local media or redirects to Cloudflare R2 if offloaded."""
    clean_name = Path(file_name).name
    ext = os.path.splitext(clean_name)[1].lower()
    if ext not in MEDIA_EXTENSIONS or clean_name != file_name or ".." in file_name:
        raise HTTPException(status_code=403, detail="Forbidden media type.")
    local_file = (UPLOAD_DIR / clean_name).resolve()
    if local_file.is_relative_to(UPLOAD_DIR.resolve()) and local_file.is_file():
        return FileResponse(path=str(local_file))
    if r2_storage.is_enabled():
        delivery_url = r2_storage.get_delivery_url(video_path=f"uploads/{clean_name}", expires_in=3600)
        if delivery_url:
            return RedirectResponse(url=delivery_url, status_code=307)
    raise HTTPException(status_code=404, detail="Media file not found")

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
orchestrator = Orchestrator()
accounts_mgr = AccountsManager()

# =============================================================================
# AUTHENTICATION & ACCESS CONTROL MIDDLEWARE
# =============================================================================
PUBLIC_EXACT_PATHS = {
    "/",
    "/health",
    "/api/health",
    "/login",
    "/signup",
    "/logout",
    "/api/user/login",
    "/api/user/signup",
    "/api/user/logout",
    "/api/auth/youtube/callback",
    "/api/auth/meta/callback",
    "/api/auth/instagram/callback",
    "/api/webhooks/meta",
    "/privacy",
    "/privacy-policy",
    "/terms",
    "/data-deletion",
    "/favicon.ico",
    "/robots.txt",
    "/llms.txt",
    "/security.txt",
    "/.well-known/security.txt",
}
PUBLIC_PREFIXES = ("/static",)


def _client_ip(request: Request) -> str:
    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if fwd:
        return fwd
    return request.client.host if request.client else "unknown"


def _apply_security_headers(response: Response, request: Request, path: str) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    proto = (request.headers.get("x-forwarded-proto") or "").lower()
    if proto == "https" or str(request.url).startswith("https://"):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if path.startswith("/uploads/"):
        response.headers["Content-Security-Policy"] = "default-src 'none'; media-src 'self'; img-src 'self'; sandbox"
    return response


def _get_user_id(request: Request) -> str:
    user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    if not user or not user.get("id"):
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user["id"]


def _require_admin(request: Request) -> Dict[str, Any]:
    user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    if not user or not user.get("id"):
        raise HTTPException(status_code=401, detail="Authentication required.")
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return user


def _validate_targets_ownership(target_list: List[Dict[str, Any]], user_id: str) -> None:
    """Verifies every target account in a publish/schedule request belongs to user_id."""
    for t in target_list:
        platform = str(t.get("platform", "")).lower().strip()
        acc_id = str(t.get("account_id") or t.get("id") or "").strip()
        if not platform or not acc_id:
            raise HTTPException(status_code=400, detail="Invalid target account specification.")
        if "account_id" not in t:
            t["account_id"] = acc_id
        owned = accounts_mgr.get_account(platform=platform, account_id=acc_id, user_id=user_id)
        if not owned:
            raise HTTPException(
                status_code=403,
                detail=f"Unauthorized target account ({platform}: {acc_id})."
            )


@app.middleware("http")
async def auth_session_middleware(request: Request, call_next):
    path = request.url.path

    # 0. Block unsafe non-media file serving under /uploads
    if path.startswith("/uploads/"):
        ext = os.path.splitext(path)[1].lower()
        if ext not in MEDIA_EXTENSIONS:
            return _apply_security_headers(
                JSONResponse(status_code=403, content={"detail": "Forbidden media type."}),
                request,
                path,
            )

    # 0b. Cross-site Origin check on state-changing API requests (CSRF defense-in-depth)
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and path.startswith("/api/") and path != "/api/webhooks/meta":
        origin = (request.headers.get("origin") or "").strip()
        if origin:
            origin_host = urllib.parse.urlparse(origin).netloc.lower()
            req_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip().lower()
            if origin_host and req_host and origin_host != req_host:
                return _apply_security_headers(
                    JSONResponse(status_code=403, content={"detail": "Cross-origin request blocked."}),
                    request,
                    path,
                )

    # 1. Allow public paths, assets, and OAuth callbacks
    if path in PUBLIC_EXACT_PATHS or any(path.startswith(prefix) for prefix in PUBLIC_PREFIXES):
        resp = await call_next(request)
        return _apply_security_headers(resp, request, path)

    # 2. Check authenticated user via JWT Cookie or Authorization header
    current_user = auth_manager.get_current_user(request)
    if current_user:
        request.state.user = current_user
        resp = await call_next(request)
        return _apply_security_headers(resp, request, path)

    # 3. Unauthenticated access handling
    has_users = auth_manager.has_any_users()

    # For API endpoints, return JSON 401
    if path.startswith("/api/"):
        if not has_users:
            return _apply_security_headers(
                JSONResponse(
                    status_code=401,
                    content={
                        "detail": "Setup required: No administrator account exists. Please sign up at /signup",
                        "setup_required": True
                    }
                ),
                request,
                path,
            )
        return _apply_security_headers(
            JSONResponse(
                status_code=401,
                content={"detail": "Authentication required. Please sign in to continue."}
            ),
            request,
            path,
        )

    # For HTML views, always direct cleanly to /login (never trap away from /login)
    next_param = urllib.parse.quote(path)
    resp = RedirectResponse(url=f"/login?next={next_param}", status_code=303)
    return _apply_security_headers(resp, request, path)


# =============================================================================
# AUTHENTICATION & USER MANAGEMENT VIEWS & APIs
# =============================================================================
def _render_legal_page(request: Request, section: str, page_title: str):
    contact_email = (os.getenv("CONTACT_EMAIL") or "dtusirr@gmail.com").strip()
    return templates.TemplateResponse(
        request=request,
        name="legal.html",
        context={
            "section": section,
            "page_title": page_title,
            "contact_email": contact_email,
        },
    )


@app.get("/privacy", response_class=HTMLResponse)
@app.get("/privacy-policy", response_class=HTMLResponse)
async def privacy_policy_page(request: Request):
    return _render_legal_page(request, "privacy", "Privacy Policy")


@app.get("/terms", response_class=HTMLResponse)
async def terms_of_service_page(request: Request):
    return _render_legal_page(request, "terms", "Terms of Service")


@app.get("/data-deletion", response_class=HTMLResponse)
async def data_deletion_page(request: Request):
    return _render_legal_page(request, "data_deletion", "User Data Deletion Instructions")


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return FileResponse(BASE_DIR / "web" / "static" / "img" / "omnipost-logo.svg", media_type="image/svg+xml")


@app.get("/robots.txt", include_in_schema=False)
async def robots_txt():
    content = (
        "User-agent: *\n"
        "Allow: /\n"
        "Allow: /privacy\n"
        "Allow: /privacy-policy\n"
        "Allow: /terms\n"
        "Allow: /data-deletion\n"
        "Allow: /llms.txt\n"
        "Allow: /.well-known/security.txt\n"
        "Disallow: /api/\n"
        "Disallow: /login\n"
        "Disallow: /signup\n"
        "Disallow: /uploads/\n"
    )
    return Response(content=content, media_type="text/plain; charset=utf-8")


@app.get("/llms.txt", include_in_schema=False)
async def llms_txt(request: Request):
    base_url = get_effective_base_url(request)
    content = (
        "# OmniPost\n\n"
        "> Multi-platform short-form video creator studio for publishing and scheduling YouTube Shorts, Facebook Reels, and Instagram Reels from a unified dashboard.\n\n"
        "## Public Pages\n"
        f"- [Home]({base_url}/)\n"
        f"- [Privacy Policy]({base_url}/privacy)\n"
        f"- [Terms of Service]({base_url}/terms)\n"
        f"- [User Data Deletion]({base_url}/data-deletion)\n"
        f"- [Security Policy]({base_url}/.well-known/security.txt)\n\n"
        "## Core Capabilities\n"
        "- Multi-channel YouTube Shorts publishing via Google OAuth 2.0\n"
        "- Multi-page Facebook Reels & Instagram Reels publishing via Meta Graph API\n"
        "- Scheduled publishing queues, bulk upload batches, media library (2 GB quota per user), and analytics\n"
    )
    return Response(content=content, media_type="text/plain; charset=utf-8")


@app.get("/.well-known/security.txt", include_in_schema=False)
@app.get("/security.txt", include_in_schema=False)
async def security_txt(request: Request):
    base_url = get_effective_base_url(request)
    contact_email = (os.getenv("CONTACT_EMAIL") or "dtusirr@gmail.com").strip()
    expires_iso = (datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    content = (
        f"Contact: mailto:{contact_email}\n"
        f"Canonical: {base_url}/.well-known/security.txt\n"
        f"Expires: {expires_iso}\n"
        "Preferred-Languages: en, hi\n"
        f"Policy: {base_url}/privacy\n"
    )
    return Response(content=content, media_type="text/plain; charset=utf-8")


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    user = auth_manager.get_current_user(request)
    if user:
        return RedirectResponse(url="/", status_code=303)
    no_users_yet = not auth_manager.has_any_users()
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"no_users_yet": no_users_yet}
    )


@app.get("/signup", response_class=HTMLResponse)
async def signup_page(request: Request):
    user = auth_manager.get_current_user(request)
    if user:
        return RedirectResponse(url="/", status_code=303)
    first_run = not auth_manager.has_any_users()
    return templates.TemplateResponse(
        request=request,
        name="signup.html",
        context={"first_run": first_run}
    )


@app.get("/logout")
async def logout_view(request: Request):
    revoke_request_token(request)
    response = RedirectResponse(url="/login", status_code=303)
    clear_auth_cookie(response)
    return response


@app.post("/api/user/login")
async def api_user_login(request: Request, payload: Dict[str, Any] = Body(...)):
    email = payload.get("email", "")
    password = payload.get("password", "")
    check_rate_limit("login", f"{_client_ip(request)}:{str(email).strip().lower()}", limit=10, window_seconds=300)
    success, msg, user = auth_manager.authenticate(email=email, password=password)
    if not success or not user:
        raise HTTPException(status_code=400, detail=msg)

    token = create_access_token(user)
    response = JSONResponse(content={"success": True, "message": msg, "user": user, "redirect": "/"})
    set_auth_cookie(response, token, request=request)
    return response


@app.post("/api/user/signup")
async def api_user_signup(request: Request, payload: Dict[str, Any] = Body(...)):
    check_rate_limit("signup", _client_ip(request), limit=10, window_seconds=600)
    name = payload.get("name", "")
    email = payload.get("email", "")
    password = payload.get("password", "")
    success, msg, user = auth_manager.register(name=name, email=email, password=password)
    if not success or not user:
        raise HTTPException(status_code=400, detail=msg)

    token = create_access_token(user)
    response = JSONResponse(content={"success": True, "message": msg, "user": user, "redirect": "/"})
    set_auth_cookie(response, token, request=request)
    return response


@app.post("/api/user/logout")
async def api_user_logout(request: Request):
    revoke_request_token(request)
    response = JSONResponse(content={"success": True, "message": "Logged out successfully"})
    clear_auth_cookie(response)
    return response


@app.get("/api/user/me")
async def api_user_me(request: Request):
    user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"success": True, "user": user}


# =============================================================================
# DASHBOARD STUDIO VIEW
# =============================================================================
@app.get("/", response_class=HTMLResponse)
async def index_view(request: Request):
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    if not current_user:
        return templates.TemplateResponse(
            request=request,
            name="landing.html",
            context={
                "contact_email": (os.getenv("CONTACT_EMAIL") or "dtusirr@gmail.com").strip(),
                "google_site_verification": (os.getenv("GOOGLE_SITE_VERIFICATION") or "").strip(),
            },
        )
    user_id = current_user["id"]
    platform_info = get_platform_statuses()
    all_accounts = sanitize_accounts_map(accounts_mgr.load_accounts(user_id=user_id))
    scheduled_jobs = list_scheduled_jobs(user_id=user_id)
    stats = get_dashboard_stats(user_id=user_id)
    queue_settings = get_queue_settings()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "current_user": current_user,
            "creator_handle": (current_user.get("name") if current_user else CREATOR_HANDLE),
            "platforms": platform_info,
            "accounts": all_accounts,
            "scheduled_count": len([j for j in scheduled_jobs if j.get("status") == "PENDING"]),
            "stats": stats,
            "queue_settings": queue_settings
        }
    )


# ------------------------------------------------------------------------------
# ACCOUNTS MANAGEMENT ENDPOINTS (USER-SCOPED)
# ------------------------------------------------------------------------------
@app.get("/api/accounts")
async def get_accounts_api(request: Request):
    user_id = _get_user_id(request)
    return sanitize_accounts_map(accounts_mgr.load_accounts(user_id=user_id))


@app.post("/api/accounts/sync-meta")
def sync_meta_api(request: Request, payload: Optional[Dict[str, str]] = Body(None)):
    user_id = _get_user_id(request)
    token = payload.get("user_token") if payload else None
    try:
        res = accounts_mgr.sync_meta_accounts(user_access_token=token, user_id=user_id)
        if isinstance(res, dict) and "accounts" in res:
            res["accounts"] = sanitize_accounts_map(res["accounts"])
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/accounts/add-facebook-page")
def add_facebook_page_api(request: Request, payload: Dict[str, str] = Body(...)):
    user_id = _get_user_id(request)
    page_id = payload.get("page_id", "").strip()
    if not page_id:
        raise HTTPException(status_code=400, detail="Page ID is required.")
    try:
        res = accounts_mgr.add_facebook_page_by_id(page_id, user_id=user_id)
        if isinstance(res, dict) and isinstance(res.get("page"), dict):
            res["page"] = sanitize_account_for_client(res["page"])
        if isinstance(res, dict) and isinstance(res.get("account"), dict):
            res["account"] = sanitize_account_for_client(res["account"])
        if isinstance(res, dict) and isinstance(res.get("instagram"), dict):
            res["instagram"] = sanitize_account_for_client(res["instagram"])
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/accounts/auth-youtube")
def auth_youtube_api(request: Request, payload: Dict[str, str] = Body(...)):
    user_id = _get_user_id(request)
    label = payload.get("label", "Channel").strip()
    safe_slug = "".join([c if c.isalnum() else "_" for c in label]).lower()
    token_filename = f"tokens/yt_{safe_slug}_{uuid.uuid4().hex[:6]}.json"

    try:
        profile = orchestrator.youtube.get_channel_profile(custom_token_path=token_filename)
        channel_name = profile.get("title") or label
        acc_data = {
            "id": profile.get("id", f"yt_{safe_slug}"),
            "name": f"{channel_name}",
            "token_file": token_filename,
            "is_active": True
        }
        accounts_mgr.add_or_update_account("youtube", acc_data, user_id=user_id)
        return {"success": True, "account": sanitize_account_for_client(acc_data)}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"YouTube Authorization Failed: {str(e)}")


@app.delete("/api/accounts/{platform}/{account_id}")
async def delete_account_api(request: Request, platform: str, account_id: str):
    user_id = _get_user_id(request)
    success = accounts_mgr.delete_account(platform, account_id, user_id=user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Account not found")
    return {"success": True}


# ------------------------------------------------------------------------------
# SETTINGS & CREDENTIALS ENDPOINTS (ADMIN ONLY)
# ------------------------------------------------------------------------------
@app.get("/api/settings")
async def get_settings_api(request: Request):
    _require_admin(request)
    return get_current_settings()


@app.post("/api/settings")
async def update_settings_api(request: Request, payload: Dict[str, Any] = Body(...)):
    admin_user = _require_admin(request)
    user_id = admin_user["id"]
    try:
        updated = update_env_settings(payload)
        sync_result = None
        if payload.get("META_USER_ACCESS_TOKEN"):
            try:
                sync_result = accounts_mgr.sync_meta_accounts(payload["META_USER_ACCESS_TOKEN"], user_id=user_id)
                if isinstance(sync_result, dict) and "accounts" in sync_result:
                    sync_result["accounts"] = sanitize_accounts_map(sync_result["accounts"])
            except Exception as se:
                sync_result = {"error": str(se)}
        return {"success": True, "settings": updated, "sync_result": sync_result}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/settings/upload-client-secrets")
async def upload_client_secrets_api(request: Request, file: UploadFile = File(...)):
    _require_admin(request)
    content = await file.read()
    if len(content) > 1024 * 1024:
        raise HTTPException(status_code=413, detail="Client secrets JSON exceeds 1 MB limit.")
    try:
        result = save_uploaded_client_secrets(content)
        return result
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# ------------------------------------------------------------------------------
# SCHEDULING ENDPOINTS
# ------------------------------------------------------------------------------
@app.get("/api/schedules")
async def list_schedules_api(request: Request):
    user_id = _get_user_id(request)
    return list_scheduled_jobs(user_id=user_id)


@app.delete("/api/schedules/{schedule_id}")
async def delete_schedule_api(request: Request, schedule_id: str):
    user_id = _get_user_id(request)
    success = cancel_scheduled_job(schedule_id, user_id=user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Scheduled job not found")
    return {"success": True}


# ------------------------------------------------------------------------------
# PUBLISH / SCHEDULE PIPELINE ENDPOINT
# ------------------------------------------------------------------------------
@app.post("/api/publish")
def api_publish_video(
    request: Request,
    video: Optional[UploadFile] = File(None),
    existing_video_path: Optional[str] = Form(None),
    existing_video_url: Optional[str] = Form(None),
    title: str = Form(...),
    caption: str = Form(""),
    tags: str = Form(""),
    privacy: str = Form("public"),
    targets: str = Form(...),  # JSON array string of target account objects
    platform_metadata: Optional[str] = Form(None),
    is_scheduled: str = Form("false"),
    schedule_time: Optional[str] = Form(None)
):
    user_id = _get_user_id(request)

    try:
        target_list = json.loads(targets)
    except Exception:
        target_list = [{"platform": p.strip(), "account_id": "default", "name": p.capitalize()} for p in targets.split(",") if p.strip()]

    if not target_list or not isinstance(target_list, list):
        raise HTTPException(status_code=400, detail="At least one target account must be selected")

    # Enforce strict ownership verification BEFORE saving upload or creating job
    _validate_targets_ownership(target_list, user_id)

    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    scheduled_mode = is_scheduled.lower() in ("true", "1", "yes")

    defer_r2_upload_filename: Optional[str] = None
    if video and video.filename:
        saved_path, unique_filename, _, _ = validate_and_save_upload(
            video, allowed_extensions=VIDEO_EXTENSIONS, prefix_len=12
        )
        if scheduled_mode:
            stored_video_path, relative_url = r2_storage.persist_uploaded_file(
                saved_path, unique_filename, cleanup_local=True
            )
        else:
            # Defer slow R2 backup into background publishing thread so /api/publish
            # returns immediately instead of timing out behind reverse proxies.
            stored_video_path = str(saved_path)
            relative_url = f"uploads/{unique_filename}"
            defer_r2_upload_filename = unique_filename
    elif existing_video_path:
        raw_existing = existing_video_path.strip()
        if not is_safe_media_reference(raw_existing):
            raise HTTPException(status_code=400, detail="Invalid media reference.")
        confined = resolve_upload_path(raw_existing)
        has_local = bool(confined and confined.exists())
        has_remote = r2_storage.is_enabled() and r2_storage.object_exists(raw_existing)
        if not has_local and not has_remote:
            raise HTTPException(status_code=400, detail="Selected media file was not found in storage.")
        stored_video_path = str(confined) if has_local else raw_existing
        clean_rel = (existing_video_url or "").strip()
        r2_pub = r2_storage.public_url
        if r2_pub and clean_rel.startswith(r2_pub + "/"):
            relative_url = clean_rel
        elif clean_rel.lstrip("/").startswith("uploads/") and ".." not in clean_rel:
            relative_url = clean_rel.lstrip("/")
        else:
            relative_url = f"uploads/{Path(stored_video_path).name}"
    else:
        raise HTTPException(status_code=400, detail="Please upload or select a video file.")

    meta_dict = {}
    if platform_metadata:
        try:
            meta_dict = json.loads(platform_metadata)
        except Exception:
            meta_dict = {}

    # If Scheduled
    if scheduled_mode:
        if not schedule_time:
            raise HTTPException(status_code=400, detail="Scheduled time is required when scheduling")
        
        try:
            job_record = schedule_post(
                video_path=stored_video_path,
                title=title,
                caption=caption,
                tags=tag_list,
                targets=target_list,
                scheduled_time_iso=schedule_time,
                privacy_status=privacy,
                relative_web_url=relative_url,
                platform_metadata=meta_dict,
                user_id=user_id
            )
            return {
                "scheduled": True,
                "job": job_record,
                "message": f"Successfully scheduled post for {schedule_time}!"
            }
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    # Immediate Publishing
    job_id = orchestrator.create_job(
        video_path=stored_video_path,
        title=title,
        caption=caption,
        tags=tag_list,
        targets=target_list,
        platform_metadata=meta_dict,
        relative_video_url=relative_url,
        privacy=privacy,
        user_id=user_id
    )

    threading.Thread(
        target=orchestrator.execute_publish_pipeline,
        kwargs={
            "job_id": job_id,
            "video_path": stored_video_path,
            "title": title,
            "caption": caption,
            "tags": tag_list,
            "targets": target_list,
            "privacy_status": privacy,
            "relative_web_url": relative_url,
            "platform_metadata": meta_dict,
            "user_id": user_id,
            "defer_r2_upload_filename": defer_r2_upload_filename,
        },
        daemon=True
    ).start()

    return {
        "scheduled": False,
        "job_id": job_id,
        "status": "QUEUED",
        "message": "Upload received. Publishing immediately in background."
    }


@app.get("/api/jobs/{job_id}")
async def api_job_status(request: Request, job_id: str):
    user_id = _get_user_id(request)
    job = orchestrator.get_job(job_id, user_id=user_id)
    if job:
        return job

    # Fallback to persisted DB post record if worker restarted or job left memory
    post = get_post(job_id, user_id=user_id)
    if not post:
        raise HTTPException(status_code=404, detail="Job not found")

    raw_status = (post.get("status") or "").upper()
    status_map = {
        "PUBLISHING": "RUNNING",
        "PUBLISHED": "SUCCESS",
        "FAILED": "FAILED",
        "PARTIAL_SUCCESS": "PARTIAL_SUCCESS",
        "SCHEDULED": "SUCCESS",
    }
    mapped_status = status_map.get(raw_status, raw_status or "FAILED")
    return {
        "job_id": job_id,
        "status": mapped_status,
        "progress": 50.0 if mapped_status == "RUNNING" else 100.0,
        "results": post.get("results") or {},
        "errors": post.get("errors") or {},
        "logs": post.get("logs") or [],
        "title": post.get("title") or "",
        "user_id": post.get("user_id") or user_id,
    }


# ------------------------------------------------------------------------------
# BLUEPRINT PHASE 1: DASHBOARD, POSTS, DRAFTS, CALENDAR & TEMPLATES ENDPOINTS
# ------------------------------------------------------------------------------
@app.get("/api/dashboard/stats")
def api_dashboard_stats(request: Request):
    user_id = _get_user_id(request)
    return get_dashboard_stats(user_id=user_id)


@app.get("/api/posts")
def api_list_posts(request: Request, status: Optional[str] = None, limit: int = 150):
    user_id = _get_user_id(request)
    safe_limit = max(1, min(500, int(limit or 150)))
    return list_posts(status_filter=status, limit=safe_limit, user_id=user_id)


@app.get("/api/posts/{post_id}")
def api_get_post(request: Request, post_id: str):
    user_id = _get_user_id(request)
    post = get_post(post_id, user_id=user_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    return post


@app.post("/api/drafts")
def api_save_draft(
    request: Request,
    title: str = Form(""),
    caption: str = Form(""),
    tags: str = Form(""),
    privacy: str = Form("public"),
    targets: str = Form("[]"),
    platform_metadata: Optional[str] = Form("{}"),
    scheduled_time: Optional[str] = Form(None),
    existing_video_url: Optional[str] = Form(None),
    existing_video_path: Optional[str] = Form(None),
    post_id: Optional[str] = Form(None),
    video: Optional[UploadFile] = File(None)
):
    user_id = _get_user_id(request)
    saved_path = ""
    relative_url = ""

    if existing_video_path:
        if r2_storage.is_r2_uri(existing_video_path):
            saved_path = existing_video_path.strip()
        else:
            confined = resolve_upload_path(existing_video_path)
            if not confined:
                raise HTTPException(status_code=400, detail="Invalid video path reference.")
            saved_path = str(confined)

    if existing_video_url:
        raw_url = str(existing_video_url).strip()
        clean_rel = raw_url.lstrip("/")
        r2_pub = r2_storage.public_url
        if r2_pub and raw_url.startswith(r2_pub + "/"):
            relative_url = raw_url
        elif clean_rel.startswith("uploads/") and ".." not in clean_rel:
            relative_url = clean_rel
        else:
            raise HTTPException(status_code=400, detail="Invalid video URL reference.")

    if video and video.filename:
        sp, unique_filename, _, _ = validate_and_save_upload(
            video, allowed_extensions=VIDEO_EXTENSIONS, prefix_len=12
        )
        saved_path, relative_url = r2_storage.persist_uploaded_file(
            sp, unique_filename, cleanup_local=True
        )

    try:
        parsed_targets = json.loads(targets) if targets else []
    except Exception:
        parsed_targets = []

    if parsed_targets and isinstance(parsed_targets, list):
        _validate_targets_ownership(parsed_targets, user_id)

    try:
        parsed_meta = json.loads(platform_metadata) if platform_metadata else {}
    except Exception:
        parsed_meta = {}

    if post_id:
        existing_post = get_post(post_id, user_id=user_id)
        if not existing_post:
            raise HTTPException(status_code=404, detail="Draft not found")
        updated = update_post(post_id, {
            "title": title,
            "caption": caption,
            "tags": tags,
            "video_path": saved_path,
            "relative_video_url": relative_url,
            "targets": parsed_targets,
            "platform_metadata": parsed_meta,
            "privacy": privacy,
            "scheduled_time": scheduled_time,
            "status": "DRAFT"
        }, user_id=user_id)
        return {"success": True, "post": updated, "message": "Draft updated successfully"}
    else:
        created = create_post(
            title=title or "Untitled Draft",
            caption=caption,
            tags=tags,
            video_path=saved_path,
            relative_video_url=relative_url,
            platform_metadata=parsed_meta,
            targets=parsed_targets,
            privacy=privacy,
            status="DRAFT",
            scheduled_time=scheduled_time,
            user_id=user_id
        )
        return {"success": True, "post": created, "message": "Draft created successfully"}


_SAFE_POST_PATCH_FIELDS = {
    "title", "caption", "tags", "targets", "platform_metadata", "privacy", "scheduled_time"
}


@app.put("/api/posts/{post_id}")
async def api_update_post(request: Request, post_id: str, payload: Dict[str, Any] = Body(...)):
    user_id = _get_user_id(request)
    post = get_post(post_id, user_id=user_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    safe_updates = {k: v for k, v in (payload or {}).items() if k in _SAFE_POST_PATCH_FIELDS}
    if not safe_updates:
        raise HTTPException(status_code=400, detail="No valid editable post fields supplied.")
    if isinstance(safe_updates.get("targets"), list):
        _validate_targets_ownership(safe_updates["targets"], user_id)
    updated = update_post(post_id, safe_updates, user_id=user_id)
    return {"success": True, "post": updated}


@app.delete("/api/posts/{post_id}")
async def api_delete_post(request: Request, post_id: str):
    user_id = _get_user_id(request)
    post = get_post(post_id, user_id=user_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    cancel_scheduled_job(post_id, user_id=user_id)
    deleted = delete_post(post_id, user_id=user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Post not found")
    return {"success": True, "message": "Post deleted"}


@app.post("/api/posts/bulk-delete")
def api_bulk_delete_posts(request: Request, payload: Dict[str, Any] = Body(...)):
    user_id = _get_user_id(request)
    raw_ids = payload.get("post_ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        raise HTTPException(status_code=400, detail="post_ids must be a non-empty list.")

    seen = set()
    post_ids = []
    for pid in raw_ids:
        s_id = str(pid or "").strip()
        if s_id and s_id not in seen:
            seen.add(s_id)
            post_ids.append(s_id)
        if len(post_ids) >= 200:
            break

    if not post_ids:
        raise HTTPException(status_code=400, detail="No valid post IDs provided.")

    deleted_count = 0
    skipped_ids = []
    for pid in post_ids:
        post = get_post(pid, user_id=user_id)
        if not post:
            skipped_ids.append(pid)
            continue
        cancel_scheduled_job(pid, user_id=user_id)
        if delete_post(pid, user_id=user_id):
            deleted_count += 1
        else:
            skipped_ids.append(pid)

    return {"success": True, "deleted_count": deleted_count, "skipped_ids": skipped_ids}


@app.post("/api/posts/bulk-reschedule")
def api_bulk_reschedule_posts(request: Request, payload: Dict[str, Any] = Body(...)):
    user_id = _get_user_id(request)
    raw_ids = payload.get("post_ids")
    start_time = str(payload.get("start_time") or "").strip()
    mode = str(payload.get("mode") or "interval").strip().lower()
    if mode not in ("interval", "same"):
        mode = "interval"

    if not isinstance(raw_ids, list) or not raw_ids:
        raise HTTPException(status_code=400, detail="post_ids must be a non-empty list.")
    if not start_time:
        raise HTTPException(status_code=400, detail="start_time is required.")

    try:
        start_dt = parse_iso_datetime(start_time)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid start_time format.")
    if start_dt.timestamp() <= datetime.now(timezone.utc).timestamp():
        raise HTTPException(status_code=400, detail="New scheduled start_time must be in the future.")

    try:
        interval_hours = max(0.25, min(72.0, float(payload.get("interval_hours") or 1.0)))
    except Exception:
        interval_hours = 1.0

    seen = set()
    post_ids = []
    for pid in raw_ids:
        s_id = str(pid or "").strip()
        if s_id and s_id not in seen:
            seen.add(s_id)
            post_ids.append(s_id)
        if len(post_ids) >= 200:
            break

    if not post_ids:
        raise HTTPException(status_code=400, detail="No valid post IDs provided.")

    rescheduled_count = 0
    skipped_ids = []
    for pid in post_ids:
        post = get_post(pid, user_id=user_id)
        if not post or not (post.get("video_path") or post.get("relative_video_url")):
            skipped_ids.append(pid)
            continue

        offset_hours = (rescheduled_count * interval_hours) if mode == "interval" else 0.0
        target_iso = (start_dt + timedelta(hours=offset_hours)).isoformat()
        ok = reschedule_job(pid, target_iso, user_id=user_id)
        if not ok:
            reschedule_post(pid, target_iso, user_id=user_id)
        rescheduled_count += 1

    if rescheduled_count == 0:
        raise HTTPException(status_code=400, detail="No eligible posts with video media were found to reschedule.")

    return {
        "success": True,
        "rescheduled_count": rescheduled_count,
        "skipped_ids": skipped_ids
    }


@app.post("/api/posts/{post_id}/retry")
def api_retry_failed_targets(request: Request, post_id: str):
    user_id = _get_user_id(request)
    post = get_post(post_id, user_id=user_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    
    video_path_str = post.get("video_path")
    if not is_safe_media_reference(video_path_str):
        raise HTTPException(status_code=400, detail="Invalid video path reference.")
    confined_video = resolve_upload_path(video_path_str)
    has_local = bool(confined_video and confined_video.exists())
    has_remote = r2_storage.is_enabled() and r2_storage.object_exists(video_path_str)
    if not has_local and not has_remote:
        raise HTTPException(status_code=400, detail="Original video file is missing on server and R2")
    retry_video_ref = str(confined_video) if has_local else video_path_str

    all_targets = post.get("targets", [])
    results = post.get("results", {})
    
    # Retry only targets that have not succeeded yet
    failed_targets = []
    for t in all_targets:
        name = t.get("name", t.get("platform", ""))
        platform = str(t.get("platform", "")).lower().strip()
        acc_id = str(t.get("account_id") or t.get("id") or "default").strip()
        result_key = f"{platform}_{acc_id}"
        if result_key not in results and name not in results and platform not in results:
            failed_targets.append(t)
    
    if not failed_targets:
        failed_targets = all_targets

    _validate_targets_ownership(failed_targets, user_id)

    tag_list = [t.strip() for t in post.get("tags", "").split(",") if t.strip()] if isinstance(post.get("tags"), str) else (post.get("tags") or [])
    
    # Start fresh job
    job_id = orchestrator.create_job(
        video_path=retry_video_ref,
        title=post.get("title", ""),
        caption=post.get("caption", ""),
        tags=tag_list,
        targets=failed_targets,
        platform_metadata=post.get("platform_metadata"),
        relative_video_url=post.get("relative_video_url"),
        privacy=post.get("privacy", "public"),
        user_id=user_id
    )

    update_post(post_id, {"status": "PUBLISHING"}, user_id=user_id)

    def _run_retry_and_sync_parent():
        orchestrator.execute_publish_pipeline(
            job_id=job_id,
            video_path=retry_video_ref,
            title=post.get("title", ""),
            caption=post.get("caption", ""),
            tags=tag_list,
            targets=failed_targets,
            privacy_status=post.get("privacy", "public"),
            relative_web_url=post.get("relative_video_url"),
            platform_metadata=post.get("platform_metadata"),
            user_id=user_id,
        )
        try:
            finished_job = orchestrator.get_job(job_id) or {}
            merged_results = dict(results or {})
            new_results = finished_job.get("results") or {}
            if isinstance(new_results, dict):
                merged_results.update(new_results)
            new_errors = finished_job.get("errors") or {}
            if new_errors and not merged_results:
                final_parent_status = "FAILED"
            elif new_errors:
                final_parent_status = "PARTIAL_SUCCESS"
            else:
                final_parent_status = "PUBLISHED"
            update_post(
                post_id,
                {
                    "status": final_parent_status,
                    "results": merged_results,
                    "errors": new_errors,
                    "logs": (post.get("logs") or []) + (finished_job.get("logs") or []),
                },
                user_id=user_id,
            )
        except Exception as sync_err:
            print(f"[Retry] Warning syncing parent post {post_id}: {sync_err}")

    threading.Thread(
        target=_run_retry_and_sync_parent,
        daemon=True
    ).start()

    return {
        "success": True,
        "job_id": job_id,
        "retrying_targets": failed_targets,
        "message": f"Retrying publish for {len(failed_targets)} target(s)."
    }


@app.get("/api/calendar/events")
async def api_get_calendar_events(request: Request):
    user_id = _get_user_id(request)
    return get_calendar_events(user_id=user_id)


@app.post("/api/calendar/reschedule")
def api_calendar_reschedule(request: Request, payload: Dict[str, Any] = Body(...)):
    user_id = _get_user_id(request)
    post_id = payload.get("post_id")
    new_time = payload.get("new_time")
    if not post_id or not new_time:
        raise HTTPException(status_code=400, detail="post_id and new_time are required")

    if not get_post(post_id, user_id=user_id):
        raise HTTPException(status_code=404, detail="Scheduled post not found")

    # Update in scheduler & DB
    try:
        success = reschedule_job(post_id, new_time, user_id=user_id)
        if not success:
            reschedule_post(post_id, new_time, user_id=user_id)
        return {"success": True, "post_id": post_id, "new_time": new_time}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/queue/settings")
async def api_get_queue_settings():
    return get_queue_settings()


@app.post("/api/queue/settings")
async def api_update_queue_settings(request: Request, payload: Dict[str, Any] = Body(...)):
    _require_admin(request)
    is_active = bool(payload.get("is_active", True))
    slots = payload.get("slots", ["09:00", "14:00", "19:00"])
    if not isinstance(slots, list) or not slots:
        raise HTTPException(status_code=400, detail="slots must be a non-empty list")
    slots = [str(s).strip() for s in slots[:12] if re.fullmatch(r"\d{2}:\d{2}", str(s).strip())]
    if not slots:
        raise HTTPException(status_code=400, detail="slots must contain HH:MM times")
    timezone = str(payload.get("timezone", "Asia/Kolkata") or "Asia/Kolkata").strip()[:64]
    updated = update_queue_settings(is_active=is_active, slots=slots, timezone=timezone)
    return {"success": True, "settings": updated}


@app.get("/api/templates")
def api_list_templates(request: Request):
    user_id = _get_user_id(request)
    return list_templates(user_id=user_id)


@app.post("/api/templates")
def api_create_template(request: Request, payload: Dict[str, Any] = Body(...)):
    user_id = _get_user_id(request)
    name = payload.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Template name is required")
    try:
        tpl = create_template(
            name=name,
            title=payload.get("title", ""),
            caption=payload.get("caption", ""),
            tags=payload.get("tags", ""),
            platform=payload.get("platform", "all"),
            user_id=user_id
        )
        return {"success": True, "template": tpl}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/templates/{template_id}")
def api_delete_template(request: Request, template_id: str):
    user_id = _get_user_id(request)
    success = delete_template(template_id, user_id=user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Template not found")
    return {"success": True}


# ------------------------------------------------------------------------------
# MODULE 01: AI ASSISTANT ENDPOINTS
# ------------------------------------------------------------------------------
ai_assistant = AIAssistant()


@app.post("/api/ai/generate")
def api_ai_generate(request: Request, payload: Dict[str, Any] = Body(...)):
    user_id = _get_user_id(request)
    check_rate_limit("ai", user_id, limit=30, window_seconds=300)
    topic = payload.get("topic", "").strip()
    if not topic:
        raise HTTPException(status_code=400, detail="Topic or video context is required")
    platform = payload.get("platform", "all")
    tone = payload.get("tone", "viral")
    language = payload.get("language", "hinglish")
    num_suggestions = max(1, min(10, int(payload.get("num_suggestions", 4))))

    try:
        result = ai_assistant.generate_social_content(
            topic=topic,
            platform=platform,
            tone=tone,
            language=language,
            num_suggestions=num_suggestions,
            user_id=user_id
        )
        return {"success": True, "result": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/ai/history")
async def api_ai_history(request: Request, limit: int = 40):
    user_id = _get_user_id(request)
    safe_limit = max(1, min(200, int(limit or 40)))
    return list_ai_generations(limit=safe_limit, user_id=user_id)


@app.delete("/api/ai/history/{gen_id}")
async def api_ai_delete_history(request: Request, gen_id: str):
    user_id = _get_user_id(request)
    success = delete_ai_generation(gen_id, user_id=user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Generation record not found")
    return {"success": True}


@app.get("/api/ai/usage")
async def api_ai_usage(request: Request):
    user_id = _get_user_id(request)
    return get_ai_usage_stats(user_id=user_id)


# ------------------------------------------------------------------------------
# MODULE 02: BULK UPLOAD & SCHEDULING ENDPOINTS
# ------------------------------------------------------------------------------
@app.post("/api/bulk/upload")
def api_bulk_upload(
    request: Request,
    files: List[UploadFile] = File(...),
    batch_name: Optional[str] = Form(None),
    mode: str = Form("queue"),
    interval_hours: float = Form(2.0),
    start_time: Optional[str] = Form(None)
):
    user_id = _get_user_id(request)
    if not files:
        raise HTTPException(status_code=400, detail="No files uploaded")
    if len(files) > 50:
        raise HTTPException(status_code=400, detail="Maximum 50 files allowed per bulk batch")
    safe_interval_hours = max(0.25, min(72.0, float(interval_hours or 2.0)))

    batch = create_bulk_batch(batch_name=batch_name, mode=mode, user_id=user_id)
    schedule_times = calculate_schedule_times(
        count=len(files),
        mode=mode,
        start_time_iso=start_time,
        interval_hours=safe_interval_hours
    )

    created_items = []
    for idx, f in enumerate(files):
        saved_path, unique_name, file_size, safe_orig_name = validate_and_save_upload(
            f, allowed_extensions=VIDEO_EXTENSIONS, prefix_len=10
        )
        stored_path, rel_url = r2_storage.persist_uploaded_file(
            saved_path, unique_name, cleanup_local=True
        )
        raw_title = safe_orig_name.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()

        item = add_bulk_item(
            batch_id=batch["id"],
            video_path=stored_path,
            relative_video_url=rel_url,
            file_name=safe_orig_name,
            file_size=file_size,
            title=raw_title,
            scheduled_time=schedule_times[idx] if idx < len(schedule_times) else None,
            user_id=user_id
        )
        created_items.append(item)

    return {
        "success": True,
        "batch": batch,
        "total_items": len(created_items),
        "items": created_items
    }


@app.get("/api/bulk/batches")
def api_list_bulk_batches(request: Request, limit: int = 30):
    user_id = _get_user_id(request)
    safe_limit = max(1, min(200, int(limit or 30)))
    return list_bulk_batches(limit=safe_limit, user_id=user_id)


@app.get("/api/bulk/batches/{batch_id}")
def api_get_bulk_batch(request: Request, batch_id: str):
    user_id = _get_user_id(request)
    if not get_bulk_batch(batch_id, user_id=user_id):
        raise HTTPException(status_code=404, detail="Batch not found")
    items = get_bulk_batch_items(batch_id, user_id=user_id)
    return {"batch_id": batch_id, "items": items}


@app.put("/api/bulk/items/{item_id}")
def api_update_bulk_item(request: Request, item_id: str, payload: Dict[str, Any] = Body(...)):
    user_id = _get_user_id(request)
    if isinstance(payload.get("targets"), list):
        _validate_targets_ownership(payload["targets"], user_id)
    success = update_bulk_item(item_id, payload, user_id=user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Bulk item not found")
    return {"success": True}


@app.delete("/api/bulk/items/{item_id}")
def api_delete_bulk_item(request: Request, item_id: str):
    user_id = _get_user_id(request)
    success = delete_bulk_item(item_id, user_id=user_id)
    return {"success": success}


@app.delete("/api/bulk/batches/{batch_id}")
def api_delete_bulk_batch(request: Request, batch_id: str):
    user_id = _get_user_id(request)
    success = delete_bulk_batch(batch_id, user_id=user_id)
    return {"success": success}


@app.post("/api/bulk/batches/{batch_id}/recalculate")
def api_recalculate_bulk_times(request: Request, batch_id: str, payload: Dict[str, Any] = Body(...)):
    user_id = _get_user_id(request)
    if not get_bulk_batch(batch_id, user_id=user_id):
        raise HTTPException(status_code=404, detail="Batch not found")
    items = get_bulk_batch_items(batch_id, user_id=user_id)
    if not items:
        raise HTTPException(status_code=404, detail="Batch has no items")

    mode = str(payload.get("mode") or "queue").strip()
    try:
        interval_hours = max(0.25, min(72.0, float(payload.get("interval_hours") or 2.0)))
    except Exception:
        interval_hours = 2.0
    start_time = payload.get("start_time")

    pending_items = [it for it in items if str(it.get("status") or "").upper() != "SCHEDULED"]
    target_items = pending_items if pending_items else items
    schedule_times = calculate_schedule_times(
        count=len(target_items),
        mode=mode,
        start_time_iso=start_time,
        interval_hours=interval_hours
    )
    for idx, it in enumerate(target_items):
        if idx < len(schedule_times):
            new_time = schedule_times[idx]
            update_bulk_item(it["id"], {"scheduled_time": new_time}, user_id=user_id)
            it["scheduled_time"] = new_time

    return {"success": True, "items": get_bulk_batch_items(batch_id, user_id=user_id)}


@app.post("/api/bulk/batches/{batch_id}/schedule")
def api_schedule_bulk_batch(request: Request, batch_id: str, payload: Dict[str, Any] = Body(...)):
    user_id = _get_user_id(request)
    if not get_bulk_batch(batch_id, user_id=user_id):
        raise HTTPException(status_code=404, detail="Batch not found")
    targets = payload.get("targets", [])
    if targets and isinstance(targets, list):
        _validate_targets_ownership(targets, user_id)
    for item in get_bulk_batch_items(batch_id, user_id=user_id):
        if item.get("targets"):
            _validate_targets_ownership(item["targets"], user_id)
    privacy = payload.get("privacy", "public")
    try:
        res = execute_bulk_scheduling(batch_id=batch_id, global_targets=targets, global_privacy=privacy, user_id=user_id)
        return {"success": True, "result": res}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/bulk/batches/{batch_id}/ai-titles")
def api_ai_generate_bulk_titles(request: Request, batch_id: str, payload: Optional[Dict[str, Any]] = Body(None)):
    user_id = _get_user_id(request)
    items = get_bulk_batch_items(batch_id, user_id=user_id)
    if not items:
        raise HTTPException(status_code=404, detail="Batch has no items")

    language = (payload or {}).get("language", "hinglish")
    tone = (payload or {}).get("tone", "viral")

    updated_items = []

    def _generate_for_item(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        res = ai_assistant.generate_social_content(
            topic=item["title"] or item["file_name"],
            language=language,
            tone=tone,
            num_suggestions=1,
            user_id=user_id
        )
        data = res.get("data", {})
        first_title = (data.get("titles") or [""])[0]
        gen_desc = (data.get("descriptions") or {}).get("general", "")
        yt_tags = ", ".join(data.get("tags", {}).get("youtube", []))

        updates = {
            "title": first_title or item["title"],
            "caption": gen_desc or item.get("caption", ""),
            "tags": yt_tags or item.get("tags", ""),
            "platform_metadata": {
                "youtube": {
                    "title": first_title,
                    "description": data.get("descriptions", {}).get("youtube", ""),
                    "tags": data.get("tags", {}).get("youtube", [])
                },
                "facebook": {
                    "description": data.get("descriptions", {}).get("facebook", ""),
                    "tags": data.get("tags", {}).get("facebook", [])
                },
                "instagram": {
                    "caption": data.get("descriptions", {}).get("instagram", "")
                }
            }
        }
        update_bulk_item(item["id"], updates, user_id=user_id)
        item.update(updates)
        return item

    with ThreadPoolExecutor(max_workers=4) as pool:
        future_map = {pool.submit(_generate_for_item, it): it for it in items}
        for fut in as_completed(future_map):
            it = future_map[fut]
            try:
                res_item = fut.result()
                if res_item:
                    updated_items.append(res_item)
            except Exception as e:
                print(f"Error AI generating for bulk item {it['id']}: {e}")

    return {"success": True, "updated_count": len(updated_items), "items": updated_items}


# =============================================================================
# MODULE 03: ANALYTICS DASHBOARD ENDPOINTS
# =============================================================================
@app.get("/api/analytics/summary")
def api_get_analytics_summary(request: Request, days: int = 30):
    user_id = _get_user_id(request)
    safe_days = max(1, min(3650, int(days or 30)))
    return analytics_manager.get_summary(days=safe_days, user_id=user_id)


@app.post("/api/analytics/sync")
def api_sync_analytics(request: Request):
    user_id = _get_user_id(request)
    try:
        results = analytics_manager.sync_social_analytics(user_id=user_id)
        return {"success": True, "result": results}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/analytics/export")
def api_export_analytics(request: Request, format: str = "csv"):
    user_id = _get_user_id(request)
    fmt = (format or "csv").strip().lower()
    if fmt not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="Unsupported export format. Use 'csv' or 'json'.")
    try:
        if fmt == "csv":
            csv_data = analytics_manager.generate_csv_report(user_id=user_id)
            return Response(
                content=csv_data,
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": "attachment; filename=omnipost_analytics_report.csv"}
            )
        return analytics_manager.get_summary(user_id=user_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# MODULE 04: MEDIA LIBRARY ENDPOINTS
# =============================================================================
@app.get("/api/media/folders")
def api_list_media_folders(request: Request):
    user_id = _get_user_id(request)
    try:
        return media_manager.list_folders(user_id=user_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/media/folders")
def api_create_media_folder(request: Request, payload: Dict[str, Any] = Body(...)):
    user_id = _get_user_id(request)
    name = payload.get("name", "").strip()
    parent_id = payload.get("parent_id")
    try:
        folder = media_manager.create_folder(name=name, parent_id=parent_id, user_id=user_id)
        return {"success": True, "folder": folder}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/media/folders/{folder_id}")
def api_delete_media_folder(request: Request, folder_id: str):
    user_id = _get_user_id(request)
    success = media_manager.delete_folder(folder_id, user_id=user_id)
    return {"success": success}


@app.get("/api/media/assets")
def api_list_media_assets(
    request: Request,
    folder_id: Optional[str] = None,
    file_type: Optional[str] = None,
    search: Optional[str] = None
):
    user_id = _get_user_id(request)
    try:
        return media_manager.list_assets(folder_id=folder_id, file_type=file_type, search=search, user_id=user_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/media/upload")
def api_upload_media_asset(
    request: Request,
    file: UploadFile = File(...),
    folder_id: Optional[str] = Form(None)
):
    user_id = _get_user_id(request)
    try:
        asset = media_manager.upload_asset(file=file, folder_id=folder_id, user_id=user_id)
        return {"success": True, "asset": asset}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/media/assets/{asset_id}")
def api_delete_media_asset(request: Request, asset_id: str):
    user_id = _get_user_id(request)
    success = media_manager.delete_asset(asset_id, user_id=user_id)
    return {"success": success}


@app.get("/api/media/quota")
def api_get_media_quota(request: Request):
    user_id = _get_user_id(request)
    return media_manager.get_storage_quota_overview(user_id=user_id)


# =============================================================================
# MODULE 05: NOTIFICATION SYSTEM ENDPOINTS
# =============================================================================
@app.get("/api/notifications")
async def api_list_notifications(request: Request, unread_only: bool = False, limit: int = 50):
    user_id = _get_user_id(request)
    safe_limit = max(1, min(200, int(limit or 50)))
    return notification_manager.get_notifications(unread_only=unread_only, limit=safe_limit, user_id=user_id)


@app.get("/api/notifications/unread-count")
async def api_get_unread_notifications_count(request: Request):
    user_id = _get_user_id(request)
    count = notification_manager.get_unread_count(user_id=user_id)
    return {"unread": count}


@app.post("/api/notifications/{notif_id}/read")
async def api_mark_notification_read(request: Request, notif_id: str):
    user_id = _get_user_id(request)
    success = notification_manager.mark_read(notif_id, user_id=user_id)
    return {"success": success}


@app.post("/api/notifications/mark-all-read")
async def api_mark_all_notifications_read(request: Request):
    user_id = _get_user_id(request)
    success = notification_manager.mark_all_read(user_id=user_id)
    return {"success": success}


@app.delete("/api/notifications/{notif_id}")
async def api_delete_notification(request: Request, notif_id: str):
    user_id = _get_user_id(request)
    success = notification_manager.remove(notif_id, user_id=user_id)
    return {"success": success}


@app.get("/api/notifications/preferences")
async def api_get_notification_preferences(request: Request):
    user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    prefs = dict(notification_manager.get_preferences() or {})
    if not user or user.get("role") != "admin":
        prefs["email_recipient"] = ""
    return prefs


@app.post("/api/notifications/preferences")
async def api_update_notification_preferences(request: Request, payload: Dict[str, Any] = Body(...)):
    _require_admin(request)
    in_app = bool(payload.get("in_app", True))
    email_enabled = bool(payload.get("email_enabled", False))
    email_recipient = str(payload.get("email_recipient", "") or "").strip()[:254]
    success = notification_manager.update_preferences(
        in_app=in_app,
        email_enabled=email_enabled,
        email_recipient=email_recipient
    )
    return {"success": success}


# =============================================================================
# 1-CLICK OAUTH SOCIAL CONNECT ENDPOINTS
# =============================================================================
def _resolve_oauth_callback_user_id(request: Request, state: Optional[str]) -> Optional[str]:
    """Verifies HMAC-signed OAuth state and binds callback strictly to the originating user."""
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    session_uid = current_user.get("id") if current_user else None

    if state:
        is_valid, state_uid = parse_verified_oauth_state(state)
        if not is_valid:
            raise ValueError("Invalid or tampered OAuth state token.")
        if session_uid and state_uid and session_uid != state_uid:
            raise ValueError("OAuth session mismatch. Please restart social connect from your account.")
        return state_uid or session_uid

    if session_uid:
        return session_uid
    raise ValueError("Missing OAuth state verification token.")


def get_effective_base_url(request: Request) -> str:
    """
    Resolves the exact public HTTPS base URL for OAuth callbacks.
    Prioritizes the incoming public request Host (e.g. omnipost-aaml.onrender.com or
    custom subdomain) so users are never hijacked to an unconfigured PUBLIC_BASE_URL.
    Falls back to PUBLIC_BASE_URL when accessed locally (localhost / 127.0.0.1).
    """
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()

    hostname_only = host.split(":")[0].lower() if host else ""
    is_local_host = hostname_only in ("", "localhost", "127.0.0.1", "0.0.0.0")

    if host and not is_local_host:
        scheme = proto if proto in ("http", "https") else ("https" if request.url.scheme == "https" or not is_local_host else "http")
        # Render / reverse proxies always terminate TLS cleanly; enforce https for non-local hosts unless explicitly http
        if not proto and str(request.base_url).startswith("https://"):
            scheme = "https"
        elif not proto and ".onrender.com" in hostname_only:
            scheme = "https"
        return f"{scheme}://{host}".rstrip("/")

    from backend.config import PUBLIC_BASE_URL
    pub = (os.getenv("PUBLIC_BASE_URL") or PUBLIC_BASE_URL or "").strip()
    if pub:
        if not pub.startswith("http://") and not pub.startswith("https://"):
            pub = f"https://{pub}"
        return pub.rstrip("/")

    if proto and host:
        return f"{proto}://{host}".rstrip("/")

    base = str(request.base_url).rstrip("/")
    if proto == "https" and base.startswith("http://"):
        base = base.replace("http://", "https://", 1)
    return base


@app.get("/api/auth/status")
async def api_get_oauth_status():
    return oauth_manager.get_oauth_status()


@app.get("/api/auth/youtube/login")
async def api_auth_youtube_login(request: Request):
    """
    Redirects user to Google OAuth 2.0 Consent Screen with user_id preserved in state.
    """
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    base_url = get_effective_base_url(request)
    redirect_uri = f"{base_url}/api/auth/youtube/callback"
    try:
        auth_url = oauth_manager.get_youtube_auth_url(redirect_uri=redirect_uri, user_id=user_id)
        return RedirectResponse(url=auth_url, status_code=303)
    except Exception as e:
        return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(str(e))}#accounts", status_code=303)


@app.get("/api/auth/youtube/callback")
async def api_auth_youtube_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None)
):
    """
    Handles Google OAuth redirect, exchanges code for tokens, and registers channel for specific user.
    """
    base_url = get_effective_base_url(request)
    if error:
        return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(error)}#accounts", status_code=303)

    if not code:
        return RedirectResponse(url=f"/?oauth_error=No+code+received#accounts", status_code=303)

    try:
        user_id = _resolve_oauth_callback_user_id(request, state)
        redirect_uri = f"{base_url}/api/auth/youtube/callback"
        res = oauth_manager.handle_youtube_callback(code=code, redirect_uri=redirect_uri, user_id=user_id)
        ch_name = urllib.parse.quote(res.get("channel_name", "YouTube Channel"))
        notification_manager.notify_publish_success(
            post_id=res.get("channel_id", "yt"),
            title=f"Connected YouTube: {res.get('channel_name')}",
            targets=["YouTube"],
            user_id=user_id or ""
        )
        return RedirectResponse(url=f"/?oauth_success=youtube&channel={ch_name}#accounts", status_code=303)
    except Exception as e:
        return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(str(e))}#accounts", status_code=303)


@app.get("/api/auth/facebook/login")
async def api_auth_facebook_login(request: Request):
    """
    Redirects user to Meta Login Dialog focused on Facebook Pages with user_id preserved in state.
    """
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    base_url = get_effective_base_url(request)
    redirect_uri = f"{base_url}/api/auth/meta/callback"
    try:
        auth_url = oauth_manager.get_meta_auth_url(redirect_uri=redirect_uri, focus="facebook", user_id=user_id)
        return RedirectResponse(url=auth_url, status_code=303)
    except Exception as e:
        return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(str(e))}#accounts", status_code=303)


@app.get("/api/auth/instagram/login")
async def api_auth_instagram_login(request: Request):
    """
    Redirects user to Direct Instagram Login if INSTAGRAM_APP_ID & INSTAGRAM_APP_SECRET
    are set, otherwise uses Meta Facebook Login with Instagram permissions.
    """
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    base_url = get_effective_base_url(request)
    ig_app_id, ig_app_secret = oauth_manager.get_instagram_login_credentials()

    try:
        if ig_app_id and ig_app_secret:
            redirect_uri = f"{base_url}/api/auth/instagram/callback"
            auth_url = oauth_manager.get_instagram_auth_url(redirect_uri=redirect_uri, user_id=user_id)
        else:
            redirect_uri = f"{base_url}/api/auth/meta/callback"
            auth_url = oauth_manager.get_meta_auth_url(redirect_uri=redirect_uri, focus="instagram", user_id=user_id)
        return RedirectResponse(url=auth_url, status_code=303)
    except Exception as e:
        return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(str(e))}#accounts", status_code=303)


@app.get("/api/auth/instagram/callback")
async def api_auth_instagram_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None)
):
    """
    Handles Direct Instagram Login OAuth callback, exchanges code for 60-day token, and registers profile.
    """
    base_url = get_effective_base_url(request)
    if error or error_description:
        err_msg = error_description or error or "Instagram auth canceled"
        return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(err_msg)}#accounts", status_code=303)

    if not code:
        return RedirectResponse(url=f"/?oauth_error=No+code+received#accounts", status_code=303)

    try:
        user_id = _resolve_oauth_callback_user_id(request, state)
        redirect_uri = f"{base_url}/api/auth/instagram/callback"
        res = oauth_manager.handle_instagram_callback(code=code, redirect_uri=redirect_uri, user_id=user_id)
        username = res.get("username", "Instagram Profile")
        notification_manager.notify_publish_success(
            post_id=res.get("ig_id", "ig"),
            title=f"Connected Instagram: {username}",
            targets=["Instagram"],
            user_id=user_id or ""
        )
        return RedirectResponse(url=f"/?oauth_success=instagram&igs=1#accounts", status_code=303)
    except Exception as e:
        return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(str(e))}#accounts", status_code=303)


@app.get("/api/auth/meta/login")
async def api_auth_meta_login(request: Request):
    """
    Redirects user to Meta (Facebook & Instagram) Login Dialog with user_id preserved in state.
    """
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    base_url = get_effective_base_url(request)
    redirect_uri = f"{base_url}/api/auth/meta/callback"
    try:
        auth_url = oauth_manager.get_meta_auth_url(redirect_uri=redirect_uri, focus="all", user_id=user_id)
        return RedirectResponse(url=auth_url, status_code=303)
    except Exception as e:
        return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(str(e))}#accounts", status_code=303)


@app.get("/api/auth/meta/callback")
async def api_auth_meta_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None)
):
    """
    Handles Meta OAuth redirect, exchanges code for long-lived token, and synchronizes pages for specific user.
    """
    base_url = get_effective_base_url(request)
    if error or error_description:
        err_msg = error_description or error or "Meta auth canceled"
        return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(err_msg)}#accounts", status_code=303)

    if not code:
        return RedirectResponse(url=f"/?oauth_error=No+code+received#accounts", status_code=303)

    try:
        user_id = _resolve_oauth_callback_user_id(request, state)
        redirect_uri = f"{base_url}/api/auth/meta/callback"
        res = oauth_manager.handle_meta_callback(code=code, redirect_uri=redirect_uri, user_id=user_id)
        fb_c = res.get("facebook_pages_count", 0)
        ig_c = res.get("instagram_accounts_count", 0)

        if fb_c == 0 and ig_c == 0:
            granted_perms = res.get("granted_permissions", [])
            perm_note = f" (Granted: {', '.join(granted_perms)})" if granted_perms else ""
            if "meta_ig" in str(state or ""):
                msg = (
                    f"Meta Login succeeded, but 0 Instagram accounts were returned{perm_note}. "
                    "In the Meta popup, make sure you select your Business Portfolio and tick your Instagram account(s) (not skipped)."
                )
            else:
                msg = (
                    f"Facebook Login succeeded, but 0 Pages were returned{perm_note}. "
                    "During Facebook Login, click 'Edit settings' and make sure your Facebook Pages are selected/enabled."
                )
            return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(msg)}#accounts", status_code=303)

        # Target specific success redirect based on state
        state_str = str(state or "")
        granted_perms = res.get("granted_permissions", [])
        if "meta_ig" in state_str:
            target_platform = "instagram"
            notif_title = f"Connected Instagram: {ig_c} profile(s) synced"
            if ig_c == 0:
                if granted_perms and "instagram_basic" not in granted_perms:
                    msg = (
                        f"Facebook Pages synced ({fb_c}), but Meta did NOT grant 'instagram_basic' permission "
                        f"(Granted: {', '.join(granted_perms)}). "
                        "Fix: Create a Configuration in Meta Console -> Facebook Login for Business -> Configurations "
                        "(select User access token + tick instagram_basic & instagram_content_publish) and save its ID as META_IG_CONFIG_ID in Render Environment."
                    )
                else:
                    msg = (
                        f"Facebook Pages synced ({fb_c}), but 0 linked Instagram profiles were returned. "
                        "Make sure you selected both your Instagram account and linked Facebook Page in the Meta popup, "
                        "or set META_IG_CONFIG_ID in Render Environment."
                    )
                return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(msg)}#accounts", status_code=303)
        elif "meta_fb" in state_str:
            target_platform = "facebook"
            notif_title = f"Connected Facebook: {fb_c} page(s) synced"
        else:
            target_platform = "meta"
            notif_title = f"Connected {fb_c} Facebook Page(s) & {ig_c} Instagram Profile(s)"

        notification_manager.notify_publish_success(
            post_id="meta",
            title=notif_title,
            targets=["Facebook", "Instagram"],
            user_id=user_id or ""
        )
        return RedirectResponse(url=f"/?oauth_success={target_platform}&pages={fb_c}&igs={ig_c}#accounts", status_code=303)
    except Exception as e:
        return RedirectResponse(url=f"/?oauth_error={urllib.parse.quote(str(e))}#accounts", status_code=303)


@app.get("/api/webhooks/meta")
async def api_meta_webhook_verify(
    hub_mode: Optional[str] = Query(None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(None, alias="hub.challenge")
):
    """Meta Webhook endpoint verification handshake."""
    expected_token = (os.getenv("META_WEBHOOK_VERIFY_TOKEN") or "omnipost_webhook_2026").strip()
    if hub_mode == "subscribe" and hub_verify_token == expected_token and hub_challenge is not None:
        return Response(content=hub_challenge, media_type="text/plain")
    raise HTTPException(status_code=403, detail="Webhook verification failed")


@app.post("/api/webhooks/meta")
async def api_meta_webhook_receive(request: Request):
    """Receives Meta Webhook event notifications."""
    return JSONResponse(content={"status": "received"})


@app.api_route("/health", methods=["GET", "HEAD"])
@app.api_route("/api/health", methods=["GET", "HEAD"])
async def health_check():
    """
    Lightweight public keep-alive & scheduler health endpoint.
    External monitors (cron-job.org, UptimeRobot, GitHub Actions) ping this every
    8-10 minutes to keep the Render instance awake and trigger overdue scheduled posts.
    """
    dispatched = 0
    try:
        get_scheduler()
        dispatched = trigger_due_sweep_if_needed()
    except Exception as e:
        print(f"[Health] Due job sweep warning: {e}")

    return JSONResponse(
        content={
            "status": "ok",
            "service": "OmniPost",
            "storage": "cloudflare_r2" if r2_storage.is_enabled() else "local",
            "due_dispatched": dispatched,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    )

