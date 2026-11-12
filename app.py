import os
import json
import shutil
import uuid
import threading
from pathlib import Path
from typing import List, Optional, Dict, Any
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, UploadFile, Form, BackgroundTasks, HTTPException, Body
from fastapi.responses import HTMLResponse, JSONResponse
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
    restore_scheduled_jobs_on_startup
)

@asynccontextmanager
async def lifespan(app: FastAPI):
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


@app.get("/", response_class=HTMLResponse)
async def index_view(request: Request):
    platform_info = get_platform_statuses()
    all_accounts = accounts_mgr.load_accounts()
    scheduled_jobs = list_scheduled_jobs()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "creator_handle": CREATOR_HANDLE,
            "platforms": platform_info,
            "accounts": all_accounts,
            "scheduled_count": len([j for j in scheduled_jobs if j.get("status") == "PENDING"])
        }
    )


# ------------------------------------------------------------------------------
# ACCOUNTS MANAGEMENT ENDPOINTS
# ------------------------------------------------------------------------------
@app.get("/api/accounts")
async def get_accounts_api():
    return accounts_mgr.load_accounts()


@app.post("/api/accounts/sync-meta")
async def sync_meta_api(payload: Optional[Dict[str, str]] = Body(None)):
    token = payload.get("user_token") if payload else None
    try:
        res = accounts_mgr.sync_meta_accounts(user_access_token=token)
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/accounts/add-facebook-page")
async def add_facebook_page_api(payload: Dict[str, str] = Body(...)):
    page_id = payload.get("page_id", "").strip()
    if not page_id:
        raise HTTPException(status_code=400, detail="Page ID is required.")
    try:
        res = accounts_mgr.add_facebook_page_by_id(page_id)
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/accounts/auth-youtube")
async def auth_youtube_api(payload: Dict[str, str] = Body(...)):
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
        accounts_mgr.add_or_update_account("youtube", acc_data)
        return {"success": True, "account": acc_data}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"YouTube Authorization Failed: {str(e)}")


@app.delete("/api/accounts/{platform}/{account_id}")
async def delete_account_api(platform: str, account_id: str):
    success = accounts_mgr.delete_account(platform, account_id)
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
async def update_settings_api(payload: Dict[str, Any] = Body(...)):
    try:
        updated = update_env_settings(payload)
        sync_result = None
        if payload.get("META_USER_ACCESS_TOKEN"):
            try:
                sync_result = accounts_mgr.sync_meta_accounts(payload["META_USER_ACCESS_TOKEN"])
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
    is_scheduled: str = Form("false"),
    schedule_time: Optional[str] = Form(None)
):
    if not video.filename:
        raise HTTPException(status_code=400, detail="No video file provided")

    try:
        target_list = json.loads(targets)
    except Exception:
        # Fallback to comma separated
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
                relative_web_url=relative_url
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
        targets=target_list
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
            "relative_web_url": relative_url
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
