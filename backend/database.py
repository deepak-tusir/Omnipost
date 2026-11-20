"""
OmniPost - SQLite Database Layer for Content Management, Drafts, History & Calendar
"""
import sqlite3
import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional

from backend.config import BASE_DIR

CONFIG_DIR = BASE_DIR / "config"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = CONFIG_DIR / "omnipost.db"


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Initializes tables for posts, drafts, history, and templates."""
    with get_connection() as conn:
        cursor = conn.cursor()
        
        # Posts & Drafts Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS posts (
                id TEXT PRIMARY KEY,
                title TEXT,
                caption TEXT,
                tags TEXT,
                video_path TEXT,
                relative_video_url TEXT,
                platform_metadata TEXT,
                targets TEXT,
                privacy TEXT DEFAULT 'public',
                status TEXT DEFAULT 'DRAFT',
                scheduled_time TEXT,
                published_time TEXT,
                results TEXT,
                errors TEXT,
                logs TEXT,
                created_at TEXT,
                updated_at TEXT
            )
        """)

        # Reusable Templates Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS templates (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                title TEXT,
                caption TEXT,
                tags TEXT,
                platform TEXT DEFAULT 'all',
                created_at TEXT
            )
        """)
        
        # Post Queue Settings (Auto-post slots)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS queue_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                is_active INTEGER DEFAULT 1,
                slots TEXT DEFAULT '["09:00", "14:00", "19:00"]',
                timezone TEXT DEFAULT 'Asia/Kolkata'
            )
        """)
        
        cursor.execute("INSERT OR IGNORE INTO queue_settings (id) VALUES (1)")

        # Module 01: AI Assistant Tables
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ai_generations (
                id TEXT PRIMARY KEY,
                topic TEXT,
                platform TEXT,
                tone TEXT,
                language TEXT,
                results TEXT,
                created_at TEXT
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ai_templates (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                tone TEXT,
                system_prompt TEXT,
                user_prompt TEXT,
                created_at TEXT
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ai_usage_logs (
                id TEXT PRIMARY KEY,
                generation_id TEXT,
                model TEXT,
                tokens_used INTEGER DEFAULT 0,
                created_at TEXT
            )
        """)

        conn.commit()


# Initialize database upon import
init_db()


def create_post(
    title: str,
    caption: str = "",
    tags: str = "",
    video_path: Optional[str] = None,
    relative_video_url: Optional[str] = None,
    platform_metadata: Optional[Dict[str, Any]] = None,
    targets: Optional[List[Dict[str, Any]]] = None,
    privacy: str = "public",
    status: str = "DRAFT",
    scheduled_time: Optional[str] = None,
    job_id: Optional[str] = None
) -> Dict[str, Any]:
    post_id = job_id or f"post_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now().isoformat()
    
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO posts (
                id, title, caption, tags, video_path, relative_video_url,
                platform_metadata, targets, privacy, status, scheduled_time,
                results, errors, logs, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            post_id,
            title,
            caption,
            tags,
            video_path or "",
            relative_video_url or "",
            json.dumps(platform_metadata or {}),
            json.dumps(targets or []),
            privacy,
            status.upper(),
            scheduled_time,
            "{}",
            "{}",
            json.dumps([]),
            now_iso,
            now_iso
        ))
        conn.commit()
    return get_post(post_id)


def update_post(post_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        fields = []
        values = []
        for key, val in updates.items():
            if key in ("platform_metadata", "targets", "results", "errors", "logs") and isinstance(val, (dict, list)):
                val = json.dumps(val)
            fields.append(f"{key} = ?")
            values.append(val)
        
        fields.append("updated_at = ?")
        values.append(datetime.now().isoformat())
        values.append(post_id)
        
        query = f"UPDATE posts SET {', '.join(fields)} WHERE id = ?"
        cursor.execute(query, tuple(values))
        conn.commit()
    return get_post(post_id)


def get_post(post_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM posts WHERE id = ?", (post_id,))
        row = cursor.fetchone()
        if not row:
            return None
        return _format_post_row(row)


def list_posts(status_filter: Optional[str] = None, limit: int = 150) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if status_filter and status_filter.upper() != "ALL":
            cursor.execute("""
                SELECT * FROM posts 
                WHERE status = ? 
                ORDER BY datetime(COALESCE(scheduled_time, created_at)) DESC 
                LIMIT ?
            """, (status_filter.upper(), limit))
        else:
            cursor.execute("""
                SELECT * FROM posts 
                ORDER BY datetime(COALESCE(scheduled_time, created_at)) DESC 
                LIMIT ?
            """, (limit,))
        
        rows = cursor.fetchall()
        return [_format_post_row(r) for r in rows]


def delete_post(post_id: str) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM posts WHERE id = ?", (post_id,))
        conn.commit()
        return cursor.rowcount > 0


def get_calendar_events() -> List[Dict[str, Any]]:
    """
    Returns events for the visual content calendar.
    Includes both scheduled posts and published history.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, title, status, scheduled_time, published_time, created_at, targets, platform_metadata
            FROM posts 
            WHERE scheduled_time IS NOT NULL OR published_time IS NOT NULL OR status IN ('SCHEDULED', 'PUBLISHED', 'DRAFT')
            ORDER BY datetime(COALESCE(scheduled_time, published_time, created_at)) ASC
        """)
        rows = cursor.fetchall()
        events = []
        for r in rows:
            event_date = r["scheduled_time"] or r["published_time"] or r["created_at"]
            targets_data = json.loads(r["targets"] or "[]")
            platforms = list(set([t.get("platform") for t in targets_data if isinstance(t, dict)]))
            
            events.append({
                "id": r["id"],
                "title": r["title"] or "Untitled Post",
                "start": event_date,
                "status": r["status"],
                "platforms": platforms,
                "target_count": len(targets_data)
            })
        return events


def reschedule_post(post_id: str, new_time_iso: str) -> Optional[Dict[str, Any]]:
    return update_post(post_id, {
        "scheduled_time": new_time_iso,
        "status": "SCHEDULED"
    })


def get_dashboard_stats() -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT status, COUNT(*) as count FROM posts GROUP BY status")
        rows = cursor.fetchall()
        counts = {r["status"]: r["count"] for r in rows}
        
        total_posts = sum(counts.values())
        published = counts.get("PUBLISHED", 0) + counts.get("SUCCESS", 0)
        scheduled = counts.get("SCHEDULED", 0)
        failed = counts.get("FAILED", 0)
        drafts = counts.get("DRAFT", 0)
        
        # Upcoming 5 scheduled posts
        cursor.execute("""
            SELECT id, title, scheduled_time, targets 
            FROM posts 
            WHERE status = 'SCHEDULED' 
            ORDER BY datetime(scheduled_time) ASC 
            LIMIT 5
        """)
        upcoming = []
        for r in cursor.fetchall():
            upcoming.append({
                "id": r["id"],
                "title": r["title"] or "Untitled",
                "scheduled_time": r["scheduled_time"],
                "targets": json.loads(r["targets"] or "[]")
            })
            
        return {
            "total_posts": total_posts,
            "published": published,
            "scheduled": scheduled,
            "failed": failed,
            "drafts": drafts,
            "upcoming": upcoming
        }


# Templates Management
def list_templates() -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM templates ORDER BY created_at DESC")
        return [dict(r) for r in cursor.fetchall()]


def create_template(name: str, title: str = "", caption: str = "", tags: str = "", platform: str = "all") -> Dict[str, Any]:
    tid = f"tpl_{uuid.uuid4().hex[:8]}"
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO templates (id, name, title, caption, tags, platform, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (tid, name, title, caption, tags, platform, now_iso))
        conn.commit()
    return {"id": tid, "name": name, "title": title, "caption": caption, "tags": tags, "platform": platform}


def delete_template(template_id: str) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM templates WHERE id = ?", (template_id,))
        conn.commit()
        return cursor.rowcount > 0


def get_queue_settings() -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM queue_settings WHERE id = 1")
        row = cursor.fetchone()
        if not row:
            return {"is_active": True, "slots": ["09:00", "14:00", "19:00"], "timezone": "Asia/Kolkata"}
        d = dict(row)
        try:
            d["slots"] = json.loads(d.get("slots") or "[]")
        except Exception:
            d["slots"] = ["09:00", "14:00", "19:00"]
        d["is_active"] = bool(d.get("is_active", 1))
        return d


def update_queue_settings(is_active: bool, slots: List[str], timezone: str = "Asia/Kolkata") -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE queue_settings 
            SET is_active = ?, slots = ?, timezone = ?
            WHERE id = 1
        """, (1 if is_active else 0, json.dumps(slots), timezone))
        conn.commit()
    return get_queue_settings()


# ------------------------------------------------------------------------------
# MODULE 01: AI ASSISTANT DATABASE FUNCTIONS
# ------------------------------------------------------------------------------
def save_ai_generation(
    topic: str,
    platform: str,
    tone: str,
    language: str,
    results: Dict[str, Any]
) -> Dict[str, Any]:
    gen_id = f"gen_{uuid.uuid4().hex[:10]}"
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO ai_generations (id, topic, platform, tone, language, results, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (gen_id, topic, platform, tone, language, json.dumps(results), now_iso))
        conn.commit()
    return {
        "id": gen_id,
        "topic": topic,
        "platform": platform,
        "tone": tone,
        "language": language,
        "results": results,
        "created_at": now_iso
    }


def list_ai_generations(limit: int = 40) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM ai_generations ORDER BY datetime(created_at) DESC LIMIT ?", (limit,))
        rows = cursor.fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["results"] = json.loads(d.get("results") or "{}")
            except Exception:
                d["results"] = {}
            out.append(d)
        return out


def get_ai_generation(gen_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM ai_generations WHERE id = ?", (gen_id,))
        row = cursor.fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["results"] = json.loads(d.get("results") or "{}")
        except Exception:
            d["results"] = {}
        return d


def delete_ai_generation(gen_id: str) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM ai_generations WHERE id = ?", (gen_id,))
        conn.commit()
        return cursor.rowcount > 0


def log_ai_usage(generation_id: str, model: str, tokens_used: int = 0):
    log_id = f"usg_{uuid.uuid4().hex[:8]}"
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO ai_usage_logs (id, generation_id, model, tokens_used, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (log_id, generation_id, model, tokens_used, now_iso))
        conn.commit()


def get_ai_usage_stats() -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) as total_generations FROM ai_generations")
        total_gen = cursor.fetchone()["total_generations"]

        cursor.execute("SELECT SUM(tokens_used) as total_tokens FROM ai_usage_logs")
        row_tokens = cursor.fetchone()
        total_tokens = row_tokens["total_tokens"] or 0

        cursor.execute("SELECT model, COUNT(*) as count FROM ai_usage_logs GROUP BY model")
        model_counts = {r["model"]: r["count"] for r in cursor.fetchall()}

        return {
            "total_generations": total_gen,
            "total_tokens_used": total_tokens,
            "model_breakdown": model_counts
        }


def _format_post_row(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    for json_key in ("platform_metadata", "targets", "results", "errors", "logs"):
        try:
            d[json_key] = json.loads(d.get(json_key) or ("[]" if json_key in ("targets", "logs") else "{}"))
        except Exception:
            d[json_key] = [] if json_key in ("targets", "logs") else {}
    return d
