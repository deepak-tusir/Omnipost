import os
import re
import json
import shutil
import uuid
import threading
from pathlib import Path
from typing import List, Optional, Dict, Any
from contextlib import asynccontextmanager

import urllib.parse
from fastapi import FastAPI, File, UploadFile, Form, BackgroundTasks, HTTPException, Body, Query
from fastapi.responses import HTMLResponse, JSONResponse, Response, RedirectResponse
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
    restore_scheduled_jobs_on_startup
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
    get_bulk_batch_items,
    list_bulk_batches,
    update_bulk_item,
    delete_bulk_batch,
    delete_bulk_item
)
from backend.ai_assistant import AIAssistant
from backend.bulk_uploader import calculate_schedule_times, execute_bulk_scheduling
from backend.analytics_manager import analytics_manager
from backend.media_manager import media_manager
from backend.notification_manager import notification_manager
from backend.oauth_manager import oauth_manager
from backend.auth_manager import (
    auth_manager,
    create_access_token,
    set_auth_cookie,
    clear_auth_cookie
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
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
orchestrator = Orchestrator()
accounts_mgr = AccountsManager()

# =============================================================================
# AUTHENTICATION & ACCESS CONTROL MIDDLEWARE
# =============================================================================
PUBLIC_EXACT_PATHS = {
    "/",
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
    "/favicon.ico"
}
PUBLIC_PREFIXES = ("/static",)


@app.middleware("http")
async def auth_session_middleware(request: Request, call_next):
    path = request.url.path

    # 1. Allow public paths, assets, and OAuth callbacks
    if path in PUBLIC_EXACT_PATHS or any(path.startswith(prefix) for prefix in PUBLIC_PREFIXES):
        return await call_next(request)

    # 2. Check authenticated user via JWT Cookie or Authorization header
    current_user = auth_manager.get_current_user(request)
    if current_user:
        request.state.user = current_user
        return await call_next(request)

    # 3. Unauthenticated access handling
    has_users = auth_manager.has_any_users()

    # For API endpoints, return JSON 401
    if path.startswith("/api/"):
        if not has_users:
            return JSONResponse(
                status_code=401,
                content={
                    "detail": "Setup required: No administrator account exists. Please sign up at /signup",
                    "setup_required": True
                }
            )
        return JSONResponse(
            status_code=401,
            content={"detail": "Authentication required. Please sign in to continue."}
        )

    # For HTML views, always direct cleanly to /login (never trap away from /login)
    next_param = urllib.parse.quote(path)
    return RedirectResponse(url=f"/login?next={next_param}", status_code=303)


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
    response = RedirectResponse(url="/login", status_code=303)
    clear_auth_cookie(response)
    return response


@app.post("/api/user/login")
async def api_user_login(request: Request, payload: Dict[str, Any] = Body(...)):
    email = payload.get("email", "")
    password = payload.get("password", "")
    success, msg, user = auth_manager.authenticate(email=email, password=password)
    if not success or not user:
        raise HTTPException(status_code=400, detail=msg)

    token = create_access_token(user)
    response = JSONResponse(content={"success": True, "message": msg, "user": user, "redirect": "/"})
    set_auth_cookie(response, token, request=request)
    return response


@app.post("/api/user/signup")
async def api_user_signup(request: Request, payload: Dict[str, Any] = Body(...)):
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
async def api_user_logout():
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
    all_accounts = accounts_mgr.load_accounts(user_id=user_id)
    scheduled_jobs = list_scheduled_jobs()
    stats = get_dashboard_stats()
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
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    return accounts_mgr.load_accounts(user_id=user_id)


@app.post("/api/accounts/sync-meta")
async def sync_meta_api(request: Request, payload: Optional[Dict[str, str]] = Body(None)):
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    token = payload.get("user_token") if payload else None
    try:
        res = accounts_mgr.sync_meta_accounts(user_access_token=token, user_id=user_id)
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/accounts/add-facebook-page")
async def add_facebook_page_api(request: Request, payload: Dict[str, str] = Body(...)):
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    page_id = payload.get("page_id", "").strip()
    if not page_id:
        raise HTTPException(status_code=400, detail="Page ID is required.")
    try:
        res = accounts_mgr.add_facebook_page_by_id(page_id, user_id=user_id)
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/accounts/auth-youtube")
async def auth_youtube_api(request: Request, payload: Dict[str, str] = Body(...)):
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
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
        return {"success": True, "account": acc_data}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"YouTube Authorization Failed: {str(e)}")


@app.delete("/api/accounts/{platform}/{account_id}")
async def delete_account_api(request: Request, platform: str, account_id: str):
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    success = accounts_mgr.delete_account(platform, account_id, user_id=user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Account not found")
    return {"success": True}


# ------------------------------------------------------------------------------
# SETTINGS & CREDENTIALS ENDPOINTS (DASHBOARD-BASED SETUP)
# ------------------------------------------------------------------------------
@app.get("/api/settings")
async def get_settings_api():
    return get_current_settings()


@app.post("/api/settings")
async def update_settings_api(request: Request, payload: Dict[str, Any] = Body(...)):
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    try:
        updated = update_env_settings(payload)
        sync_result = None
        if payload.get("META_USER_ACCESS_TOKEN"):
            try:
                sync_result = accounts_mgr.sync_meta_accounts(payload["META_USER_ACCESS_TOKEN"], user_id=user_id)
            except Exception as se:
                sync_result = {"error": str(se)}
        return {"success": True, "settings": updated, "sync_result": sync_result}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/settings/upload-client-secrets")
async def upload_client_secrets_api(file: UploadFile = File(...)):
    content = await file.read()
    try:
        result = save_uploaded_client_secrets(content)
        return result
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# ------------------------------------------------------------------------------
# SCHEDULING ENDPOINTS
# ------------------------------------------------------------------------------
@app.get("/api/schedules")
async def list_schedules_api():
    return list_scheduled_jobs()


@app.delete("/api/schedules/{schedule_id}")
async def delete_schedule_api(schedule_id: str):
    success = cancel_scheduled_job(schedule_id)
    if not success:
        raise HTTPException(status_code=404, detail="Scheduled job not found")
    return {"success": True}


# ------------------------------------------------------------------------------
# PUBLISH / SCHEDULE PIPELINE ENDPOINT
# ------------------------------------------------------------------------------
@app.post("/api/publish")
async def api_publish_video(
    video: UploadFile = File(...),
    title: str = Form(...),
    caption: str = Form(""),
    tags: str = Form(""),
    privacy: str = Form("public"),
    targets: str = Form(...),  # JSON array string of target account objects
    platform_metadata: Optional[str] = Form(None),
    is_scheduled: str = Form("false"),
    schedule_time: Optional[str] = Form(None)
):
    if not video.filename:
        raise HTTPException(status_code=400, detail="No video file provided")

    try:
        target_list = json.loads(targets)
    except Exception:
        target_list = [{"platform": p.strip(), "account_id": "default", "name": p.capitalize()} for p in targets.split(",") if p.strip()]

    if not target_list:
        raise HTTPException(status_code=400, detail="At least one target account must be selected")

    unique_filename = f"{uuid.uuid4().hex[:12]}_{video.filename.replace(' ', '_')}"
    saved_path = UPLOAD_DIR / unique_filename

    with open(saved_path, "wb") as buffer:
        shutil.copyfileobj(video.file, buffer)

    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    relative_url = f"uploads/{unique_filename}"
    scheduled_mode = is_scheduled.lower() in ("true", "1", "yes")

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
                video_path=str(saved_path),
                title=title,
                caption=caption,
                tags=tag_list,
                targets=target_list,
                scheduled_time_iso=schedule_time,
                privacy_status=privacy,
                relative_web_url=relative_url,
                platform_metadata=meta_dict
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
        video_path=str(saved_path),
        title=title,
        caption=caption,
        tags=tag_list,
        targets=target_list,
        platform_metadata=meta_dict,
        relative_video_url=relative_url,
        privacy=privacy
    )

    threading.Thread(
        target=orchestrator.execute_publish_pipeline,
        kwargs={
            "job_id": job_id,
            "video_path": saved_path,
            "title": title,
            "caption": caption,
            "tags": tag_list,
            "targets": target_list,
            "privacy_status": privacy,
            "relative_web_url": relative_url,
            "platform_metadata": meta_dict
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
async def api_job_status(job_id: str):
    job = orchestrator.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


# ------------------------------------------------------------------------------
# BLUEPRINT PHASE 1: DASHBOARD, POSTS, DRAFTS, CALENDAR & TEMPLATES ENDPOINTS
# ------------------------------------------------------------------------------
@app.get("/api/dashboard/stats")
async def api_dashboard_stats():
    return get_dashboard_stats()


@app.get("/api/posts")
async def api_list_posts(status: Optional[str] = None, limit: int = 150):
    return list_posts(status_filter=status, limit=limit)


@app.get("/api/posts/{post_id}")
async def api_get_post(post_id: str):
    post = get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    return post


@app.post("/api/drafts")
async def api_save_draft(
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
    saved_path = existing_video_path
    relative_url = existing_video_url

    if video and video.filename:
        unique_filename = f"{uuid.uuid4().hex[:12]}_{video.filename.replace(' ', '_')}"
        sp = UPLOAD_DIR / unique_filename
        with open(sp, "wb") as buffer:
            shutil.copyfileobj(video.file, buffer)
        saved_path = str(sp)
        relative_url = f"uploads/{unique_filename}"

    try:
        parsed_targets = json.loads(targets) if targets else []
    except Exception:
        parsed_targets = []

    try:
        parsed_meta = json.loads(platform_metadata) if platform_metadata else {}
    except Exception:
        parsed_meta = {}

    if post_id:
        # Update existing post
        updated = update_post(post_id, {
            "title": title,
            "caption": caption,
            "tags": tags,
            "video_path": saved_path or "",
            "relative_video_url": relative_url or "",
            "targets": parsed_targets,
            "platform_metadata": parsed_meta,
            "privacy": privacy,
            "scheduled_time": scheduled_time,
            "status": "DRAFT"
        })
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
            scheduled_time=scheduled_time
        )
        return {"success": True, "post": created, "message": "Draft created successfully"}


@app.put("/api/posts/{post_id}")
async def api_update_post(post_id: str, payload: Dict[str, Any] = Body(...)):
    post = get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    updated = update_post(post_id, payload)
    return {"success": True, "post": updated}


@app.delete("/api/posts/{post_id}")
async def api_delete_post(post_id: str):
    # Cancel in scheduler if it was scheduled
    cancel_scheduled_job(post_id)
    deleted = delete_post(post_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Post not found")
    return {"success": True, "message": "Post deleted"}


@app.post("/api/posts/{post_id}/retry")
async def api_retry_failed_targets(post_id: str):
    post = get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    
    video_path_str = post.get("video_path")
    if not video_path_str or not Path(video_path_str).exists():
        raise HTTPException(status_code=400, detail="Original video file is missing on server")

    all_targets = post.get("targets", [])
    results = post.get("results", {})
    
    # Retry only targets that have not succeeded yet
    failed_targets = []
    for t in all_targets:
        name = t.get("name", t.get("platform", ""))
        platform = t.get("platform", "")
        if name not in results and platform not in results:
            failed_targets.append(t)
    
    if not failed_targets:
        failed_targets = all_targets  # Retry all if none specifically marked

    tag_list = [t.strip() for t in post.get("tags", "").split(",") if t.strip()] if isinstance(post.get("tags"), str) else (post.get("tags") or [])
    
    # Start fresh job
    job_id = orchestrator.create_job(
        video_path=video_path_str,
        title=post.get("title", ""),
        caption=post.get("caption", ""),
        tags=tag_list,
        targets=failed_targets,
        platform_metadata=post.get("platform_metadata"),
        relative_video_url=post.get("relative_video_url"),
        privacy=post.get("privacy", "public")
    )

    update_post(post_id, {"status": "PUBLISHING"})

    threading.Thread(
        target=orchestrator.execute_publish_pipeline,
        kwargs={
            "job_id": job_id,
            "video_path": Path(video_path_str),
            "title": post.get("title", ""),
            "caption": post.get("caption", ""),
            "tags": tag_list,
            "targets": failed_targets,
            "privacy_status": post.get("privacy", "public"),
            "relative_web_url": post.get("relative_video_url"),
            "platform_metadata": post.get("platform_metadata")
        },
        daemon=True
    ).start()

    return {
        "success": True,
        "job_id": job_id,
        "retrying_targets": failed_targets,
        "message": f"Retrying publish for {len(failed_targets)} target(s)."
    }


@app.get("/api/calendar/events")
async def api_get_calendar_events():
    return get_calendar_events()


@app.post("/api/calendar/reschedule")
async def api_calendar_reschedule(payload: Dict[str, Any] = Body(...)):
    post_id = payload.get("post_id")
    new_time = payload.get("new_time")
    if not post_id or not new_time:
        raise HTTPException(status_code=400, detail="post_id and new_time are required")
    
    # Update in scheduler & DB
    success = reschedule_job(post_id, new_time)
    if not success:
        # If not active in scheduler file, update database post record directly
        reschedule_post(post_id, new_time)
    return {"success": True, "post_id": post_id, "new_time": new_time}


@app.get("/api/queue/settings")
async def api_get_queue_settings():
    return get_queue_settings()


@app.post("/api/queue/settings")
async def api_update_queue_settings(payload: Dict[str, Any] = Body(...)):
    is_active = payload.get("is_active", True)
    slots = payload.get("slots", ["09:00", "14:00", "19:00"])
    timezone = payload.get("timezone", "Asia/Kolkata")
    updated = update_queue_settings(is_active=is_active, slots=slots, timezone=timezone)
    return {"success": True, "settings": updated}


@app.get("/api/templates")
async def api_list_templates():
    return list_templates()


@app.post("/api/templates")
async def api_create_template(payload: Dict[str, Any] = Body(...)):
    name = payload.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Template name is required")
    tpl = create_template(
        name=name,
        title=payload.get("title", ""),
        caption=payload.get("caption", ""),
        tags=payload.get("tags", ""),
        platform=payload.get("platform", "all")
    )
    return {"success": True, "template": tpl}


@app.delete("/api/templates/{template_id}")
async def api_delete_template(template_id: str):
    success = delete_template(template_id)
    if not success:
        raise HTTPException(status_code=404, detail="Template not found")
    return {"success": True}


# ------------------------------------------------------------------------------
# MODULE 01: AI ASSISTANT ENDPOINTS
# ------------------------------------------------------------------------------
ai_assistant = AIAssistant()


@app.post("/api/ai/generate")
async def api_ai_generate(payload: Dict[str, Any] = Body(...)):
    topic = payload.get("topic", "").strip()
    if not topic:
        raise HTTPException(status_code=400, detail="Topic or video context is required")
    platform = payload.get("platform", "all")
    tone = payload.get("tone", "viral")
    language = payload.get("language", "hinglish")
    num_suggestions = int(payload.get("num_suggestions", 4))

    try:
        result = ai_assistant.generate_social_content(
            topic=topic,
            platform=platform,
            tone=tone,
            language=language,
            num_suggestions=num_suggestions
        )
        return {"success": True, "result": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/ai/history")
async def api_ai_history(limit: int = 40):
    return list_ai_generations(limit=limit)


@app.delete("/api/ai/history/{gen_id}")
async def api_ai_delete_history(gen_id: str):
    success = delete_ai_generation(gen_id)
    if not success:
        raise HTTPException(status_code=404, detail="Generation record not found")
    return {"success": True}


@app.get("/api/ai/usage")
async def api_ai_usage():
    return get_ai_usage_stats()


# ------------------------------------------------------------------------------
# MODULE 02: BULK UPLOAD & SCHEDULING ENDPOINTS
# ------------------------------------------------------------------------------
@app.post("/api/bulk/upload")
async def api_bulk_upload(
    files: List[UploadFile] = File(...),
    batch_name: Optional[str] = Form(None),
    mode: str = Form("queue"),
    interval_hours: float = Form(2.0),
    start_time: Optional[str] = Form(None)
):
    if not files:
        raise HTTPException(status_code=400, detail="No files uploaded")

    batch = create_bulk_batch(batch_name=batch_name, mode=mode)
    schedule_times = calculate_schedule_times(
        count=len(files),
        mode=mode,
        start_time_iso=start_time,
        interval_hours=interval_hours
    )

    created_items = []
    for idx, f in enumerate(files):
        unique_name = f"{uuid.uuid4().hex[:10]}_{f.filename.replace(' ', '_')}"
        saved_path = UPLOAD_DIR / unique_name
        with open(saved_path, "wb") as buffer:
            shutil.copyfileobj(f.file, buffer)

        file_size = saved_path.stat().st_size
        rel_url = f"uploads/{unique_name}"
        raw_title = f.filename.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()

        item = add_bulk_item(
            batch_id=batch["id"],
            video_path=str(saved_path),
            relative_video_url=rel_url,
            file_name=f.filename,
            file_size=file_size,
            title=raw_title,
            scheduled_time=schedule_times[idx] if idx < len(schedule_times) else None
        )
        created_items.append(item)

    return {
        "success": True,
        "batch": batch,
        "total_items": len(created_items),
        "items": created_items
    }


@app.get("/api/bulk/batches")
async def api_list_bulk_batches(limit: int = 30):
    return list_bulk_batches(limit=limit)


@app.get("/api/bulk/batches/{batch_id}")
async def api_get_bulk_batch(batch_id: str):
    items = get_bulk_batch_items(batch_id)
    return {"batch_id": batch_id, "items": items}


@app.put("/api/bulk/items/{item_id}")
async def api_update_bulk_item(item_id: str, payload: Dict[str, Any] = Body(...)):
    success = update_bulk_item(item_id, payload)
    if not success:
        raise HTTPException(status_code=404, detail="Bulk item not found")
    return {"success": True}


@app.delete("/api/bulk/items/{item_id}")
async def api_delete_bulk_item(item_id: str):
    success = delete_bulk_item(item_id)
    return {"success": success}


@app.delete("/api/bulk/batches/{batch_id}")
async def api_delete_bulk_batch(batch_id: str):
    success = delete_bulk_batch(batch_id)
    return {"success": success}


@app.post("/api/bulk/batches/{batch_id}/schedule")
async def api_schedule_bulk_batch(batch_id: str, payload: Dict[str, Any] = Body(...)):
    targets = payload.get("targets", [])
    privacy = payload.get("privacy", "public")
    try:
        res = execute_bulk_scheduling(batch_id=batch_id, global_targets=targets, global_privacy=privacy)
        return {"success": True, "result": res}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/bulk/batches/{batch_id}/ai-titles")
async def api_ai_generate_bulk_titles(batch_id: str, payload: Optional[Dict[str, Any]] = Body(None)):
    items = get_bulk_batch_items(batch_id)
    if not items:
        raise HTTPException(status_code=404, detail="Batch has no items")

    language = (payload or {}).get("language", "hinglish")
    tone = (payload or {}).get("tone", "viral")

    updated_items = []
    for item in items:
        try:
            res = ai_assistant.generate_social_content(
                topic=item["title"] or item["file_name"],
                language=language,
                tone=tone,
                num_suggestions=1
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
            update_bulk_item(item["id"], updates)
            item.update(updates)
            updated_items.append(item)
        except Exception as e:
            print(f"Error AI generating for bulk item {item['id']}: {e}")

    return {"success": True, "updated_count": len(updated_items), "items": updated_items}


# =============================================================================
# MODULE 03: ANALYTICS DASHBOARD ENDPOINTS
# =============================================================================
@app.get("/api/analytics/summary")
async def api_get_analytics_summary(request: Request, days: int = 30):
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    return analytics_manager.get_summary(days=days, user_id=user_id)


@app.post("/api/analytics/sync")
async def api_sync_analytics(request: Request):
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    try:
        results = analytics_manager.sync_social_analytics(user_id=user_id)
        return {"success": True, "result": results}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/analytics/export")
async def api_export_analytics(request: Request, format: str = "csv"):
    current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
    user_id = current_user["id"] if current_user else None
    if format == "csv":
        csv_data = analytics_manager.generate_csv_report(user_id=user_id)
        return Response(
            content=csv_data,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=omnipost_analytics_report.csv"}
        )
    return analytics_manager.get_summary(user_id=user_id)


# =============================================================================
# MODULE 04: MEDIA LIBRARY ENDPOINTS
# =============================================================================
@app.get("/api/media/folders")
async def api_list_media_folders():
    return media_manager.list_folders()


@app.post("/api/media/folders")
async def api_create_media_folder(payload: Dict[str, Any] = Body(...)):
    name = payload.get("name", "").strip()
    parent_id = payload.get("parent_id")
    try:
        folder = media_manager.create_folder(name=name, parent_id=parent_id)
        return {"success": True, "folder": folder}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/media/folders/{folder_id}")
async def api_delete_media_folder(folder_id: str):
    success = media_manager.delete_folder(folder_id)
    return {"success": success}


@app.get("/api/media/assets")
async def api_list_media_assets(
    folder_id: Optional[str] = None,
    file_type: Optional[str] = None,
    search: Optional[str] = None
):
    return media_manager.list_assets(folder_id=folder_id, file_type=file_type, search=search)


@app.post("/api/media/upload")
async def api_upload_media_asset(
    file: UploadFile = File(...),
    folder_id: Optional[str] = Form(None)
):
    try:
        asset = media_manager.upload_asset(file=file, folder_id=folder_id)
        return {"success": True, "asset": asset}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/media/assets/{asset_id}")
async def api_delete_media_asset(asset_id: str):
    success = media_manager.delete_asset(asset_id)
    return {"success": success}


@app.get("/api/media/quota")
async def api_get_media_quota():
    return media_manager.get_storage_quota_overview()


# =============================================================================
# MODULE 05: NOTIFICATION SYSTEM ENDPOINTS
# =============================================================================
@app.get("/api/notifications")
async def api_list_notifications(unread_only: bool = False, limit: int = 50):
    return notification_manager.get_notifications(unread_only=unread_only, limit=limit)


@app.get("/api/notifications/unread-count")
async def api_get_unread_notifications_count():
    count = notification_manager.get_unread_count()
    return {"unread": count}


@app.post("/api/notifications/{notif_id}/read")
async def api_mark_notification_read(notif_id: str):
    success = notification_manager.mark_read(notif_id)
    return {"success": success}


@app.post("/api/notifications/mark-all-read")
async def api_mark_all_notifications_read():
    success = notification_manager.mark_all_read()
    return {"success": success}


@app.delete("/api/notifications/{notif_id}")
async def api_delete_notification(notif_id: str):
    success = notification_manager.remove(notif_id)
    return {"success": success}


@app.get("/api/notifications/preferences")
async def api_get_notification_preferences():
    return notification_manager.get_preferences()


@app.post("/api/notifications/preferences")
async def api_update_notification_preferences(payload: Dict[str, Any] = Body(...)):
    in_app = payload.get("in_app", True)
    email_enabled = payload.get("email_enabled", False)
    email_recipient = payload.get("email_recipient", "")
    success = notification_manager.update_preferences(
        in_app=in_app,
        email_enabled=email_enabled,
        email_recipient=email_recipient
    )
    return {"success": success}


# =============================================================================
# 1-CLICK OAUTH SOCIAL CONNECT ENDPOINTS
# =============================================================================
def _extract_user_id_from_state(state: Optional[str]) -> Optional[str]:
    if not state:
        return None
    m = re.search(r"(usr_[a-f0-9]+)", str(state))
    return m.group(1) if m else None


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

    user_id = _extract_user_id_from_state(state)
    if not user_id:
        current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
        user_id = current_user["id"] if current_user else None

    redirect_uri = f"{base_url}/api/auth/youtube/callback"
    try:
        res = oauth_manager.handle_youtube_callback(code=code, redirect_uri=redirect_uri, user_id=user_id)
        ch_name = urllib.parse.quote(res.get("channel_name", "YouTube Channel"))
        notification_manager.notify_publish_success(
            post_id=res.get("channel_id", "yt"),
            title=f"Connected YouTube: {res.get('channel_name')}",
            targets=["YouTube"]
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

    user_id = _extract_user_id_from_state(state)
    if not user_id:
        current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
        user_id = current_user["id"] if current_user else None

    redirect_uri = f"{base_url}/api/auth/instagram/callback"
    try:
        res = oauth_manager.handle_instagram_callback(code=code, redirect_uri=redirect_uri, user_id=user_id)
        username = res.get("username", "Instagram Profile")
        notification_manager.notify_publish_success(
            post_id=res.get("ig_id", "ig"),
            title=f"Connected Instagram: {username}",
            targets=["Instagram"]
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

    user_id = _extract_user_id_from_state(state)
    if not user_id:
        current_user = getattr(request.state, "user", None) or auth_manager.get_current_user(request)
        user_id = current_user["id"] if current_user else None

    redirect_uri = f"{base_url}/api/auth/meta/callback"
    try:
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
            targets=["Facebook", "Instagram"]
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

