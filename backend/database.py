"""
OmniPost - Dual-Engine Database Layer (PostgreSQL via DATABASE_URL + SQLite Fallback)
Provides persistent storage across Render/cloud restarts when DATABASE_URL is configured,
with seamless local SQLite fallback for desktop/local development.
"""
import os
import sqlite3
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Any, Optional

from backend.config import BASE_DIR
from backend.security import encrypt_secret, decrypt_secret

CONFIG_DIR = BASE_DIR / "config"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = CONFIG_DIR / "omnipost.db"

DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

IS_POSTGRES = DATABASE_URL.startswith("postgresql://")

try:
    import psycopg2
    import psycopg2.extras
except ImportError:
    psycopg2 = None


class _PgCursorWrapper:
    """Translates SQLite '?' placeholders and exposes uniform cursor methods for PostgreSQL."""
    def __init__(self, pg_cursor):
        self._cursor = pg_cursor

    def execute(self, sql: str, params: Any = None):
        # Escape literal '%' then convert '?' placeholders to '%s'
        pg_sql = sql.replace("%", "%%").replace("?", "%s")
        if params is not None:
            self._cursor.execute(pg_sql, params)
        else:
            self._cursor.execute(pg_sql)
        return self

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount


class _PgConnectionWrapper:
    """Context-manager compatible PostgreSQL connection wrapper mimicking sqlite3.Connection."""
    def __init__(self, dsn: str):
        self._conn = psycopg2.connect(dsn, cursor_factory=psycopg2.extras.RealDictCursor)

    def cursor(self) -> _PgCursorWrapper:
        return _PgCursorWrapper(self._conn.cursor())

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            if exc_type is not None:
                self._conn.rollback()
            else:
                self._conn.commit()
        finally:
            self._conn.close()


class _SqliteConnectionWrapper:
    """
    Context-manager wrapper for sqlite3.Connection that ALWAYS closes the underlying
    OS file descriptor on exit, preventing '[Errno 24] Too many open files' leaks.
    """
    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        try:
            self._conn.execute("PRAGMA busy_timeout = 15000")
        except Exception:
            pass

    def cursor(self):
        return self._conn.cursor()

    def execute(self, sql: str, params: Any = None):
        if params is not None:
            return self._conn.execute(sql, params)
        return self._conn.execute(sql)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        try:
            self._conn.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            if exc_type is not None:
                self._conn.rollback()
            else:
                self._conn.commit()
        finally:
            self.close()

    def __del__(self):
        self.close()


def get_connection():
    if IS_POSTGRES and psycopg2 is not None:
        return _PgConnectionWrapper(DATABASE_URL)
    return _SqliteConnectionWrapper(str(DB_PATH))


def _ensure_column(cursor, table: str, column: str, definition: str):
    """Safely adds a column if missing in either SQLite or PostgreSQL."""
    try:
        if IS_POSTGRES:
            cursor.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = ? AND column_name = ?",
                (table, column)
            )
            if not cursor.fetchone():
                cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        else:
            cursor.execute(f"PRAGMA table_info({table})")
            cols = {row["name"] for row in cursor.fetchall()}
            if column not in cols:
                cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    except Exception:
        pass


def init_db():
    """Initializes tables for users, social accounts, posts, drafts, history, templates & analytics."""
    with get_connection() as conn:
        cursor = conn.cursor()
        if not IS_POSTGRES:
            try:
                cursor.execute("PRAGMA journal_mode = WAL")
                cursor.execute("PRAGMA synchronous = NORMAL")
            except Exception:
                pass
        
        # User Authentication Table (Multi-User & SaaS Login)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT DEFAULT 'admin',
                avatar_url TEXT DEFAULT '',
                created_at TEXT,
                last_login TEXT
            )
        """)

        # Multi-Tenant Social Accounts Table (Per-User Social Connections)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS social_accounts (
                id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                platform TEXT NOT NULL,
                name TEXT NOT NULL,
                access_token TEXT,
                token_file TEXT,
                avatar TEXT,
                subscriber_count INTEGER DEFAULT 0,
                view_count INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1,
                metadata TEXT,
                created_at TEXT,
                updated_at TEXT,
                PRIMARY KEY (user_id, platform, id)
            )
        """)

        # Per-User Long-Lived Meta OAuth User Token Store
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS user_meta_tokens (
                user_id TEXT PRIMARY KEY,
                access_token TEXT NOT NULL,
                updated_at TEXT
            )
        """)
        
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
        
        cursor.execute("INSERT INTO queue_settings (id) VALUES (1) ON CONFLICT (id) DO NOTHING")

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

        # Module 02: Bulk Upload & Bulk Scheduling Tables
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS bulk_upload_batches (
                id TEXT PRIMARY KEY,
                batch_name TEXT,
                total_items INTEGER DEFAULT 0,
                mode TEXT DEFAULT 'queue',
                status TEXT DEFAULT 'DRAFT',
                created_at TEXT
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS bulk_upload_items (
                id TEXT PRIMARY KEY,
                batch_id TEXT,
                video_path TEXT,
                relative_video_url TEXT,
                file_name TEXT,
                file_size INTEGER DEFAULT 0,
                title TEXT,
                caption TEXT,
                tags TEXT,
                platform_metadata TEXT,
                targets TEXT,
                scheduled_time TEXT,
                status TEXT DEFAULT 'PENDING',
                job_id TEXT,
                created_at TEXT
            )
        """)

        # Module 03: Analytics Tables
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS account_analytics (
                id TEXT PRIMARY KEY,
                platform TEXT,
                account_id TEXT,
                account_name TEXT,
                total_views INTEGER DEFAULT 0,
                total_likes INTEGER DEFAULT 0,
                total_comments INTEGER DEFAULT 0,
                subscribers_or_followers INTEGER DEFAULT 0,
                last_synced_at TEXT
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS post_analytics (
                id TEXT PRIMARY KEY,
                post_id TEXT,
                platform TEXT,
                account_id TEXT,
                external_video_id TEXT,
                views INTEGER DEFAULT 0,
                likes INTEGER DEFAULT 0,
                comments INTEGER DEFAULT 0,
                shares INTEGER DEFAULT 0,
                updated_at TEXT
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS analytics_snapshots (
                id TEXT PRIMARY KEY,
                snapshot_date TEXT,
                platform TEXT,
                total_views INTEGER DEFAULT 0,
                total_likes INTEGER DEFAULT 0,
                created_at TEXT
            )
        """)

        # Module 04: Media Library Tables
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS media_folders (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                parent_id TEXT,
                created_at TEXT
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS media_files (
                id TEXT PRIMARY KEY,
                folder_id TEXT,
                file_name TEXT NOT NULL,
                file_path TEXT NOT NULL,
                relative_url TEXT NOT NULL,
                file_type TEXT DEFAULT 'video',
                file_size INTEGER DEFAULT 0,
                duration REAL DEFAULT 0,
                thumbnail_url TEXT,
                created_at TEXT
            )
        """)

        # Module 05: Notification System Tables
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id TEXT PRIMARY KEY,
                type TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT,
                link TEXT,
                is_read INTEGER DEFAULT 0,
                metadata TEXT,
                created_at TEXT
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS notification_preferences (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                in_app INTEGER DEFAULT 1,
                email_enabled INTEGER DEFAULT 0,
                email_recipient TEXT DEFAULT ''
            )
        """)
        cursor.execute("INSERT INTO notification_preferences (id) VALUES (1) ON CONFLICT (id) DO NOTHING")

        # Revoked JWT Session Blocklist (enforces server-side logout invalidation)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS revoked_tokens (
                jti TEXT PRIMARY KEY,
                expires_at TEXT
            )
        """)

        # Safe schema upgrades for analytics user scoping, auth revocation, and multi-tenant isolation
        _ensure_column(cursor, "users", "token_version", "INTEGER DEFAULT 0")
        _ensure_column(cursor, "account_analytics", "user_id", "TEXT DEFAULT ''")
        _ensure_column(cursor, "post_analytics", "user_id", "TEXT DEFAULT ''")
        _ensure_column(cursor, "post_analytics", "title", "TEXT DEFAULT ''")
        _ensure_column(cursor, "analytics_snapshots", "user_id", "TEXT DEFAULT ''")
        for tbl in (
            "posts",
            "templates",
            "ai_generations",
            "ai_usage_logs",
            "bulk_upload_batches",
            "bulk_upload_items",
            "media_folders",
            "media_files",
            "notifications",
        ):
            _ensure_column(cursor, tbl, "user_id", "TEXT DEFAULT ''")

        conn.commit()


# Initialize database upon import
init_db()


_ALLOWED_POST_UPDATE_KEYS = {
    "title", "caption", "tags", "video_path", "relative_video_url",
    "platform_metadata", "targets", "privacy", "status",
    "scheduled_time", "published_time", "results", "errors", "logs"
}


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
    job_id: Optional[str] = None,
    user_id: str = ""
) -> Dict[str, Any]:
    post_id = job_id or f"post_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now().isoformat()
    
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO posts (
                id, title, caption, tags, video_path, relative_video_url,
                platform_metadata, targets, privacy, status, scheduled_time,
                results, errors, logs, created_at, updated_at, user_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            now_iso,
            user_id or ""
        ))
        conn.commit()
    return get_post(post_id)


def update_post(post_id: str, updates: Dict[str, Any], user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        fields = []
        values = []
        for key, val in updates.items():
            if key not in _ALLOWED_POST_UPDATE_KEYS:
                continue
            if key in ("platform_metadata", "targets", "results", "errors", "logs") and isinstance(val, (dict, list)):
                val = json.dumps(val)
            fields.append(f"{key} = ?")
            values.append(val)
        
        if not fields:
            return get_post(post_id, user_id=user_id)

        fields.append("updated_at = ?")
        values.append(datetime.now().isoformat())
        values.append(post_id)
        if user_id:
            values.append(user_id)
            query = f"UPDATE posts SET {', '.join(fields)} WHERE id = ? AND user_id = ?"
        else:
            query = f"UPDATE posts SET {', '.join(fields)} WHERE id = ?"
        cursor.execute(query, tuple(values))
        conn.commit()
    return get_post(post_id, user_id=user_id)


def get_post(post_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT * FROM posts WHERE id = ? AND user_id = ?", (post_id, user_id))
        else:
            cursor.execute("SELECT * FROM posts WHERE id = ?", (post_id,))
        row = cursor.fetchone()
        if not row:
            return None
        return _format_post_row(row)


def list_posts(status_filter: Optional[str] = None, limit: int = 150, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        clauses = []
        params: List[Any] = []
        if user_id:
            clauses.append("user_id = ?")
            params.append(user_id)
        if status_filter and status_filter.upper() != "ALL":
            clauses.append("status = ?")
            params.append(status_filter.upper())
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)
        cursor.execute(f"""
            SELECT * FROM posts
            {where_sql}
            ORDER BY COALESCE(scheduled_time, created_at) DESC
            LIMIT ?
        """, tuple(params))
        
        rows = cursor.fetchall()
        return [_format_post_row(r) for r in rows]


def delete_post(post_id: str, user_id: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("DELETE FROM posts WHERE id = ? AND user_id = ?", (post_id, user_id))
        else:
            cursor.execute("DELETE FROM posts WHERE id = ?", (post_id,))
        conn.commit()
        return cursor.rowcount > 0


def get_calendar_events(user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Returns events for the visual content calendar.
    Includes both scheduled posts and published history.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("""
                SELECT id, title, status, scheduled_time, published_time, created_at, targets, platform_metadata
                FROM posts
                WHERE user_id = ? AND (scheduled_time IS NOT NULL OR published_time IS NOT NULL OR status IN ('SCHEDULED', 'PUBLISHED', 'DRAFT'))
                ORDER BY COALESCE(scheduled_time, published_time, created_at) ASC
            """, (user_id,))
        else:
            cursor.execute("""
                SELECT id, title, status, scheduled_time, published_time, created_at, targets, platform_metadata
                FROM posts 
                WHERE scheduled_time IS NOT NULL OR published_time IS NOT NULL OR status IN ('SCHEDULED', 'PUBLISHED', 'DRAFT')
                ORDER BY COALESCE(scheduled_time, published_time, created_at) ASC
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


def reschedule_post(post_id: str, new_time_iso: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    return update_post(post_id, {
        "scheduled_time": new_time_iso,
        "status": "SCHEDULED"
    }, user_id=user_id)


def get_dashboard_stats(user_id: Optional[str] = None) -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT status, COUNT(*) as count FROM posts WHERE user_id = ? GROUP BY status", (user_id,))
        else:
            cursor.execute("SELECT status, COUNT(*) as count FROM posts GROUP BY status")
        rows = cursor.fetchall()
        counts = {r["status"]: r["count"] for r in rows}
        
        total_posts = sum(counts.values())
        published = counts.get("PUBLISHED", 0) + counts.get("SUCCESS", 0)
        scheduled = counts.get("SCHEDULED", 0)
        failed = counts.get("FAILED", 0)
        drafts = counts.get("DRAFT", 0)
        
        # Upcoming 5 scheduled posts
        if user_id:
            cursor.execute("""
                SELECT id, title, scheduled_time, targets 
                FROM posts 
                WHERE user_id = ? AND status = 'SCHEDULED' 
                ORDER BY scheduled_time ASC 
                LIMIT 5
            """, (user_id,))
        else:
            cursor.execute("""
                SELECT id, title, scheduled_time, targets 
                FROM posts 
                WHERE status = 'SCHEDULED' 
                ORDER BY scheduled_time ASC 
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

        # Platform breakdown + 7-day activity for Publishing Overview chart
        if user_id:
            cursor.execute(
                "SELECT targets, results, status, created_at, published_time FROM posts WHERE user_id = ?",
                (user_id,),
            )
        else:
            cursor.execute(
                "SELECT targets, results, status, created_at, published_time FROM posts"
            )

        platform_counts = {"youtube": 0, "facebook": 0, "instagram": 0}
        day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        weekly_map = {d: 0 for d in day_names}
        now_utc = datetime.now(timezone.utc)
        week_cutoff = now_utc - timedelta(days=7)

        for r in cursor.fetchall():
            st = (r["status"] or "").upper()
            targets_arr = []
            try:
                targets_arr = json.loads(r["targets"] or "[]")
            except Exception:
                targets_arr = []
            if st in ("PUBLISHED", "SUCCESS", "PARTIAL_SUCCESS", "SCHEDULED"):
                seen_plat = set()
                for t in targets_arr:
                    p = str((t or {}).get("platform", "")).lower().strip()
                    if p in platform_counts and p not in seen_plat:
                        platform_counts[p] += 1
                        seen_plat.add(p)

            ts_raw = r["published_time"] or r["created_at"]
            if ts_raw:
                try:
                    dt = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    if dt >= week_cutoff:
                        weekly_map[day_names[dt.weekday()]] += 1
                except Exception:
                    pass

        return {
            "total_posts": total_posts,
            "published": published,
            "scheduled": scheduled,
            "failed": failed,
            "drafts": drafts,
            "upcoming": upcoming,
            "platform_breakdown": platform_counts,
            "weekly_counts": [{"day": d, "count": weekly_map[d]} for d in day_names],
        }


# Templates Management
def list_templates(user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT * FROM templates WHERE user_id = ? ORDER BY created_at DESC", (user_id,))
        else:
            cursor.execute("SELECT * FROM templates ORDER BY created_at DESC")
        return [dict(r) for r in cursor.fetchall()]


def create_template(name: str, title: str = "", caption: str = "", tags: str = "", platform: str = "all", user_id: str = "") -> Dict[str, Any]:
    tid = f"tpl_{uuid.uuid4().hex[:8]}"
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO templates (id, name, title, caption, tags, platform, created_at, user_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (tid, name, title, caption, tags, platform, now_iso, user_id or ""))
        conn.commit()
    return {"id": tid, "name": name, "title": title, "caption": caption, "tags": tags, "platform": platform}


def delete_template(template_id: str, user_id: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("DELETE FROM templates WHERE id = ? AND user_id = ?", (template_id, user_id))
        else:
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
    results: Dict[str, Any],
    user_id: str = ""
) -> Dict[str, Any]:
    gen_id = f"gen_{uuid.uuid4().hex[:10]}"
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO ai_generations (id, topic, platform, tone, language, results, created_at, user_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (gen_id, topic, platform, tone, language, json.dumps(results), now_iso, user_id or ""))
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


def list_ai_generations(limit: int = 40, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT * FROM ai_generations WHERE user_id = ? ORDER BY created_at DESC LIMIT ?", (user_id, limit))
        else:
            cursor.execute("SELECT * FROM ai_generations ORDER BY created_at DESC LIMIT ?", (limit,))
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


def get_ai_generation(gen_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT * FROM ai_generations WHERE id = ? AND user_id = ?", (gen_id, user_id))
        else:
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


def delete_ai_generation(gen_id: str, user_id: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("DELETE FROM ai_generations WHERE id = ? AND user_id = ?", (gen_id, user_id))
        else:
            cursor.execute("DELETE FROM ai_generations WHERE id = ?", (gen_id,))
        conn.commit()
        return cursor.rowcount > 0


def log_ai_usage(generation_id: str, model: str, tokens_used: int = 0, user_id: str = ""):
    log_id = f"usg_{uuid.uuid4().hex[:8]}"
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO ai_usage_logs (id, generation_id, model, tokens_used, created_at, user_id)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (log_id, generation_id, model, tokens_used, now_iso, user_id or ""))
        conn.commit()


def get_ai_usage_stats(user_id: Optional[str] = None) -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT COUNT(*) as total_generations FROM ai_generations WHERE user_id = ?", (user_id,))
        else:
            cursor.execute("SELECT COUNT(*) as total_generations FROM ai_generations")
        total_gen = cursor.fetchone()["total_generations"]

        if user_id:
            cursor.execute("SELECT SUM(tokens_used) as total_tokens FROM ai_usage_logs WHERE user_id = ?", (user_id,))
        else:
            cursor.execute("SELECT SUM(tokens_used) as total_tokens FROM ai_usage_logs")
        row_tokens = cursor.fetchone()
        total_tokens = row_tokens["total_tokens"] or 0

        if user_id:
            cursor.execute("SELECT model, COUNT(*) as count FROM ai_usage_logs WHERE user_id = ? GROUP BY model", (user_id,))
        else:
            cursor.execute("SELECT model, COUNT(*) as count FROM ai_usage_logs GROUP BY model")
        model_counts = {r["model"]: r["count"] for r in cursor.fetchall()}

        return {
            "total_generations": total_gen,
            "total_tokens_used": total_tokens,
            "model_breakdown": model_counts
        }


# ------------------------------------------------------------------------------
# MODULE 02: BULK UPLOAD DATABASE FUNCTIONS
# ------------------------------------------------------------------------------
_ALLOWED_BULK_ITEM_UPDATE_KEYS = {
    "title", "caption", "tags", "platform_metadata", "targets",
    "scheduled_time", "status", "job_id"
}


def create_bulk_batch(batch_name: str = "", mode: str = "queue", user_id: str = "") -> Dict[str, Any]:
    bid = f"batch_{uuid.uuid4().hex[:10]}"
    now_iso = datetime.now().isoformat()
    name = batch_name or f"Batch {datetime.now().strftime('%d %b %H:%M')}"
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO bulk_upload_batches (id, batch_name, total_items, mode, status, created_at, user_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (bid, name, 0, mode, "DRAFT", now_iso, user_id or ""))
        conn.commit()
    return {"id": bid, "batch_name": name, "total_items": 0, "mode": mode, "status": "DRAFT", "created_at": now_iso}


def add_bulk_item(
    batch_id: str,
    video_path: str,
    relative_video_url: str,
    file_name: str,
    file_size: int,
    title: str = "",
    caption: str = "",
    tags: str = "",
    targets: Optional[List[Dict[str, Any]]] = None,
    scheduled_time: Optional[str] = None,
    platform_metadata: Optional[Dict[str, Any]] = None,
    user_id: str = ""
) -> Dict[str, Any]:
    item_id = f"bitem_{uuid.uuid4().hex[:10]}"
    now_iso = datetime.now().isoformat()
    raw_title = title or file_name.replace(".mp4", "").replace(".mov", "").replace("_", " ").strip()
    
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO bulk_upload_items (
                id, batch_id, video_path, relative_video_url, file_name, file_size,
                title, caption, tags, platform_metadata, targets, scheduled_time,
                status, created_at, user_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            item_id, batch_id, video_path, relative_video_url, file_name, file_size,
            raw_title, caption, tags, json.dumps(platform_metadata or {}),
            json.dumps(targets or []), scheduled_time, "PENDING", now_iso, user_id or ""
        ))
        cursor.execute("UPDATE bulk_upload_batches SET total_items = total_items + 1 WHERE id = ?", (batch_id,))
        conn.commit()

    return {
        "id": item_id,
        "batch_id": batch_id,
        "video_path": video_path,
        "relative_video_url": relative_video_url,
        "file_name": file_name,
        "file_size": file_size,
        "title": raw_title,
        "caption": caption,
        "tags": tags,
        "scheduled_time": scheduled_time,
        "status": "PENDING"
    }


def get_bulk_batch(batch_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT * FROM bulk_upload_batches WHERE id = ? AND user_id = ?", (batch_id, user_id))
        else:
            cursor.execute("SELECT * FROM bulk_upload_batches WHERE id = ?", (batch_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def get_bulk_batch_items(batch_id: str, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT * FROM bulk_upload_items WHERE batch_id = ? AND user_id = ? ORDER BY created_at ASC", (batch_id, user_id))
        else:
            cursor.execute("SELECT * FROM bulk_upload_items WHERE batch_id = ? ORDER BY created_at ASC", (batch_id,))
        rows = cursor.fetchall()
        out = []
        for r in rows:
            d = dict(r)
            for k in ("platform_metadata", "targets"):
                try:
                    d[k] = json.loads(d.get(k) or ("[]" if k == "targets" else "{}"))
                except Exception:
                    d[k] = [] if k == "targets" else {}
            out.append(d)
        return out


def list_bulk_batches(limit: int = 30, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT * FROM bulk_upload_batches WHERE user_id = ? ORDER BY created_at DESC LIMIT ?", (user_id, limit))
        else:
            cursor.execute("SELECT * FROM bulk_upload_batches ORDER BY created_at DESC LIMIT ?", (limit,))
        return [dict(r) for r in cursor.fetchall()]


def update_bulk_item(item_id: str, updates: Dict[str, Any], user_id: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        fields = []
        values = []
        for k, v in updates.items():
            if k not in _ALLOWED_BULK_ITEM_UPDATE_KEYS:
                continue
            if k in ("platform_metadata", "targets") and isinstance(v, (dict, list)):
                v = json.dumps(v)
            fields.append(f"{k} = ?")
            values.append(v)
        if not fields:
            return False
        values.append(item_id)
        if user_id:
            values.append(user_id)
            query = f"UPDATE bulk_upload_items SET {', '.join(fields)} WHERE id = ? AND user_id = ?"
        else:
            query = f"UPDATE bulk_upload_items SET {', '.join(fields)} WHERE id = ?"
        cursor.execute(query, tuple(values))
        conn.commit()
        return cursor.rowcount > 0


def delete_bulk_item(item_id: str, user_id: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT batch_id FROM bulk_upload_items WHERE id = ? AND user_id = ?", (item_id, user_id))
        else:
            cursor.execute("SELECT batch_id FROM bulk_upload_items WHERE id = ?", (item_id,))
        row = cursor.fetchone()
        if not row:
            return False
        batch_id = row["batch_id"]
        if user_id:
            cursor.execute("DELETE FROM bulk_upload_items WHERE id = ? AND user_id = ?", (item_id, user_id))
        else:
            cursor.execute("DELETE FROM bulk_upload_items WHERE id = ?", (item_id,))
        deleted = cursor.rowcount > 0
        if deleted and batch_id:
            cursor.execute("UPDATE bulk_upload_batches SET total_items = CASE WHEN total_items > 0 THEN total_items - 1 ELSE 0 END WHERE id = ?", (batch_id,))
        conn.commit()
        return deleted


def delete_bulk_batch(batch_id: str, user_id: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("DELETE FROM bulk_upload_items WHERE batch_id = ? AND user_id = ?", (batch_id, user_id))
            cursor.execute("DELETE FROM bulk_upload_batches WHERE id = ? AND user_id = ?", (batch_id, user_id))
        else:
            cursor.execute("DELETE FROM bulk_upload_items WHERE batch_id = ?", (batch_id,))
            cursor.execute("DELETE FROM bulk_upload_batches WHERE id = ?", (batch_id,))
        conn.commit()
        return cursor.rowcount > 0


def _format_post_row(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    for json_key in ("platform_metadata", "targets", "results", "errors", "logs"):
        try:
            d[json_key] = json.loads(d.get(json_key) or ("[]" if json_key in ("targets", "logs") else "{}"))
        except Exception:
            d[json_key] = [] if json_key in ("targets", "logs") else {}
    return d


# =============================================================================
# MODULE 03: ANALYTICS DATABASE METHODS
# =============================================================================
def record_post_analytics(
    post_id: str,
    platform: str,
    account_id: str,
    external_video_id: str,
    views: int = 0,
    likes: int = 0,
    comments: int = 0,
    shares: int = 0,
    user_id: str = "",
    title: str = ""
) -> Dict[str, Any]:
    # Deterministic ID prevents duplicate analytics rows across sync runs
    clean_ext = str(external_video_id or "").strip()
    scope_prefix = f"{user_id}_" if user_id else ""
    if clean_ext:
        stat_id = f"pa_{scope_prefix}{platform}_{clean_ext}"
    else:
        stat_id = f"pa_{scope_prefix}{post_id}_{platform}_{account_id}"
    stat_id = stat_id[:120]
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO post_analytics (id, post_id, platform, account_id, external_video_id, views, likes, comments, shares, updated_at, user_id, title)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                views=excluded.views,
                likes=excluded.likes,
                comments=excluded.comments,
                shares=excluded.shares,
                updated_at=excluded.updated_at,
                user_id=CASE WHEN excluded.user_id != '' THEN excluded.user_id ELSE post_analytics.user_id END,
                title=CASE WHEN excluded.title != '' THEN excluded.title ELSE post_analytics.title END
        """, (stat_id, post_id, platform, account_id, clean_ext, int(views or 0), int(likes or 0), int(comments or 0), int(shares or 0), now_iso, user_id, title))
        conn.commit()
    return {
        "id": stat_id,
        "post_id": post_id,
        "platform": platform,
        "account_id": account_id,
        "external_video_id": clean_ext,
        "views": int(views or 0),
        "likes": int(likes or 0),
        "comments": int(comments or 0),
        "shares": int(shares or 0),
        "title": title,
        "updated_at": now_iso
    }


def save_account_analytics(
    platform: str,
    account_id: str,
    account_name: str,
    total_views: int = 0,
    total_likes: int = 0,
    total_comments: int = 0,
    subscribers_or_followers: int = 0,
    user_id: str = ""
):
    acc_stat_id = f"{user_id}_{platform}_{account_id}" if user_id else f"{platform}_{account_id}"
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO account_analytics (id, platform, account_id, account_name, total_views, total_likes, total_comments, subscribers_or_followers, last_synced_at, user_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                account_name=excluded.account_name,
                total_views=excluded.total_views,
                total_likes=excluded.total_likes,
                total_comments=excluded.total_comments,
                subscribers_or_followers=excluded.subscribers_or_followers,
                last_synced_at=excluded.last_synced_at,
                user_id=CASE WHEN excluded.user_id != '' THEN excluded.user_id ELSE account_analytics.user_id END
        """, (acc_stat_id, platform, account_id, account_name, int(total_views or 0), int(total_likes or 0), int(total_comments or 0), int(subscribers_or_followers or 0), now_iso, user_id))
        conn.commit()


def list_account_analytics(user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute(
                "SELECT * FROM account_analytics WHERE user_id = ? ORDER BY total_views DESC",
                (user_id,)
            )
        else:
            cursor.execute("SELECT * FROM account_analytics ORDER BY total_views DESC")
        return [dict(r) for r in cursor.fetchall()]


def get_analytics_overview(user_id: Optional[str] = None) -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("""
                SELECT 
                    platform,
                    COALESCE(SUM(views), 0) as views,
                    COALESCE(SUM(likes), 0) as likes,
                    COALESCE(SUM(comments), 0) as comments,
                    COALESCE(SUM(shares), 0) as shares,
                    COUNT(DISTINCT post_id) as post_count
                FROM post_analytics
                WHERE user_id = ?
                GROUP BY platform
            """, (user_id,))
        else:
            cursor.execute("""
                SELECT 
                    platform,
                    COALESCE(SUM(views), 0) as views,
                    COALESCE(SUM(likes), 0) as likes,
                    COALESCE(SUM(comments), 0) as comments,
                    COALESCE(SUM(shares), 0) as shares,
                    COUNT(DISTINCT post_id) as post_count
                FROM post_analytics
                GROUP BY platform
            """)
        post_platforms = {r["platform"]: dict(r) for r in cursor.fetchall()}

        # Account-level aggregates (includes live channel/page totals even before per-post sync)
        if user_id:
            cursor.execute("""
                SELECT 
                    platform,
                    COALESCE(SUM(total_views), 0) as views,
                    COALESCE(SUM(total_likes), 0) as likes,
                    COALESCE(SUM(total_comments), 0) as comments,
                    COALESCE(SUM(subscribers_or_followers), 0) as audience
                FROM account_analytics
                WHERE user_id = ?
                GROUP BY platform
            """, (user_id,))
        else:
            cursor.execute("""
                SELECT 
                    platform,
                    COALESCE(SUM(total_views), 0) as views,
                    COALESCE(SUM(total_likes), 0) as likes,
                    COALESCE(SUM(total_comments), 0) as comments,
                    COALESCE(SUM(subscribers_or_followers), 0) as audience
                FROM account_analytics
                GROUP BY platform
            """)
        acc_platforms = {r["platform"]: dict(r) for r in cursor.fetchall()}

        platforms: Dict[str, Dict[str, Any]] = {}
        total_views = 0
        total_likes = 0
        total_comments = 0
        total_shares = 0
        total_audience = 0
        analyzed_posts = 0

        for plat in set(list(post_platforms.keys()) + list(acc_platforms.keys())):
            pp = post_platforms.get(plat, {})
            ap = acc_platforms.get(plat, {})
            p_views = max(int(pp.get("views", 0) or 0), int(ap.get("views", 0) or 0))
            p_likes = max(int(pp.get("likes", 0) or 0), int(ap.get("likes", 0) or 0))
            p_comments = max(int(pp.get("comments", 0) or 0), int(ap.get("comments", 0) or 0))
            p_shares = int(pp.get("shares", 0) or 0)
            p_posts = int(pp.get("post_count", 0) or 0)
            p_aud = int(ap.get("audience", 0) or 0)

            platforms[plat] = {
                "platform": plat,
                "views": p_views,
                "likes": p_likes,
                "comments": p_comments,
                "shares": p_shares,
                "post_count": p_posts,
                "audience": p_aud
            }
            total_views += p_views
            total_likes += p_likes
            total_comments += p_comments
            total_shares += p_shares
            total_audience += p_aud
            analyzed_posts += p_posts

        eng_actions = total_likes + total_comments + total_shares
        eng_rate = round((eng_actions / max(total_views, 1)) * 100, 2) if total_views > 0 else 0.0

        return {
            "total_views": total_views,
            "total_likes": total_likes,
            "total_comments": total_comments,
            "total_shares": total_shares,
            "total_audience": total_audience,
            "analyzed_posts": analyzed_posts,
            "engagement_rate": eng_rate,
            "platforms": platforms
        }


def get_top_posts_analytics(limit: int = 5, sort_by: str = "views", user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    sort_column = "views" if sort_by not in ("likes", "comments", "shares") else sort_by
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute(f"""
                SELECT 
                    pa.*,
                    COALESCE(NULLIF(pa.title, ''), p.title, 'Social Video') as title,
                    p.relative_video_url,
                    COALESCE(p.published_time, pa.updated_at) as published_time
                FROM post_analytics pa
                LEFT JOIN posts p ON pa.post_id = p.id
                WHERE pa.user_id = ?
                ORDER BY pa.{sort_column} DESC
                LIMIT ?
            """, (user_id, limit))
        else:
            cursor.execute(f"""
                SELECT 
                    pa.*,
                    COALESCE(NULLIF(pa.title, ''), p.title, 'Social Video') as title,
                    p.relative_video_url,
                    COALESCE(p.published_time, pa.updated_at) as published_time
                FROM post_analytics pa
                LEFT JOIN posts p ON pa.post_id = p.id
                ORDER BY pa.{sort_column} DESC
                LIMIT ?
            """, (limit,))
        return [dict(r) for r in cursor.fetchall()]


def get_lowest_posts_analytics(limit: int = 5, sort_by: str = "views", user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    sort_column = "views" if sort_by not in ("likes", "comments", "shares") else sort_by
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute(f"""
                SELECT 
                    pa.*,
                    COALESCE(NULLIF(pa.title, ''), p.title, 'Social Video') as title,
                    p.relative_video_url,
                    COALESCE(p.published_time, pa.updated_at) as published_time
                FROM post_analytics pa
                LEFT JOIN posts p ON pa.post_id = p.id
                WHERE pa.user_id = ? AND (pa.views > 0 OR pa.likes > 0 OR pa.comments > 0)
                ORDER BY pa.{sort_column} ASC
                LIMIT ?
            """, (user_id, limit))
        else:
            cursor.execute(f"""
                SELECT 
                    pa.*,
                    COALESCE(NULLIF(pa.title, ''), p.title, 'Social Video') as title,
                    p.relative_video_url,
                    COALESCE(p.published_time, pa.updated_at) as published_time
                FROM post_analytics pa
                LEFT JOIN posts p ON pa.post_id = p.id
                WHERE pa.views > 0 OR pa.likes > 0 OR pa.comments > 0
                ORDER BY pa.{sort_column} ASC
                LIMIT ?
            """, (limit,))
        return [dict(r) for r in cursor.fetchall()]


def get_cross_platform_comparison(user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Groups post_analytics by post_id to show side-by-side performance across YouTube, Facebook, Instagram.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("""
                SELECT 
                    pa.post_id,
                    p.title,
                    p.published_time,
                    pa.platform,
                    pa.views,
                    pa.likes,
                    pa.comments
                FROM post_analytics pa
                JOIN posts p ON pa.post_id = p.id
                WHERE pa.user_id = ?
                ORDER BY pa.post_id, pa.platform
            """, (user_id,))
        else:
            cursor.execute("""
                SELECT 
                    pa.post_id,
                    p.title,
                    p.published_time,
                    pa.platform,
                    pa.views,
                    pa.likes,
                    pa.comments
                FROM post_analytics pa
                JOIN posts p ON pa.post_id = p.id
                ORDER BY pa.post_id, pa.platform
            """)
        rows = [dict(r) for r in cursor.fetchall()]

    grouped = {}
    for r in rows:
        pid = r["post_id"]
        if pid not in grouped:
            grouped[pid] = {
                "post_id": pid,
                "title": r["title"] or "Untitled Post",
                "published_time": r["published_time"],
                "platforms": {}
            }
        grouped[pid]["platforms"][r["platform"]] = {
            "views": r["views"],
            "likes": r["likes"],
            "comments": r["comments"]
        }
    return list(grouped.values())


def save_analytics_snapshot(snapshot_date: str, platform: str, total_views: int, total_likes: int, user_id: str = ""):
    snap_id = f"snap_{uuid.uuid4().hex[:10]}"
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO analytics_snapshots (id, snapshot_date, platform, total_views, total_likes, created_at, user_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (snap_id, snapshot_date, platform, total_views, total_likes, now_iso, user_id or ""))
        conn.commit()


def get_analytics_snapshots(limit: int = 30, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    safe_limit = max(1, min(3650, int(limit or 30)))
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute(
                "SELECT * FROM analytics_snapshots WHERE user_id = ? ORDER BY snapshot_date ASC LIMIT ?",
                (user_id, safe_limit)
            )
        else:
            cursor.execute("SELECT * FROM analytics_snapshots ORDER BY snapshot_date ASC LIMIT ?", (safe_limit,))
        return [dict(r) for r in cursor.fetchall()]


# =============================================================================
# MODULE 04: MEDIA LIBRARY DATABASE METHODS
# =============================================================================
def create_media_folder(name: str, parent_id: Optional[str] = None, user_id: str = "") -> Dict[str, Any]:
    folder_id = f"fold_{uuid.uuid4().hex[:10]}"
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO media_folders (id, name, parent_id, created_at, user_id)
            VALUES (?, ?, ?, ?, ?)
        """, (folder_id, name.strip(), parent_id, now_iso, user_id or ""))
        conn.commit()
    return {"id": folder_id, "name": name.strip(), "parent_id": parent_id, "created_at": now_iso}


def list_media_folders(user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT * FROM media_folders WHERE user_id = ? ORDER BY name ASC", (user_id,))
        else:
            cursor.execute("SELECT * FROM media_folders ORDER BY name ASC")
        return [dict(r) for r in cursor.fetchall()]


def delete_media_folder(folder_id: str, user_id: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("UPDATE media_files SET folder_id = NULL WHERE folder_id = ? AND user_id = ?", (folder_id, user_id))
            cursor.execute("DELETE FROM media_folders WHERE id = ? AND user_id = ?", (folder_id, user_id))
        else:
            cursor.execute("UPDATE media_files SET folder_id = NULL WHERE folder_id = ?", (folder_id,))
            cursor.execute("DELETE FROM media_folders WHERE id = ?", (folder_id,))
        conn.commit()
        return cursor.rowcount > 0


def add_media_file(
    file_name: str,
    file_path: str,
    relative_url: str,
    folder_id: Optional[str] = None,
    file_type: str = "video",
    file_size: int = 0,
    duration: float = 0.0,
    thumbnail_url: Optional[str] = None,
    user_id: str = ""
) -> Dict[str, Any]:
    file_id = f"mf_{uuid.uuid4().hex[:10]}"
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO media_files (id, folder_id, file_name, file_path, relative_url, file_type, file_size, duration, thumbnail_url, created_at, user_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (file_id, folder_id, file_name, file_path, relative_url, file_type, file_size, duration, thumbnail_url, now_iso, user_id or ""))
        conn.commit()
    return {
        "id": file_id,
        "folder_id": folder_id,
        "file_name": file_name,
        "file_path": file_path,
        "relative_url": relative_url,
        "file_type": file_type,
        "file_size": file_size,
        "duration": duration,
        "thumbnail_url": thumbnail_url,
        "created_at": now_iso
    }


def list_media_files(
    folder_id: Optional[str] = None,
    file_type: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 100,
    user_id: Optional[str] = None
) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        query = "SELECT * FROM media_files WHERE 1=1"
        params: List[Any] = []
        if user_id:
            query += " AND user_id = ?"
            params.append(user_id)
        if folder_id is not None:
            query += " AND folder_id = ?"
            params.append(folder_id)
        if file_type:
            query += " AND file_type = ?"
            params.append(file_type)
        if search:
            query += " AND file_name LIKE ?"
            params.append(f"%{search}%")
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        cursor.execute(query, tuple(params))
        return [dict(r) for r in cursor.fetchall()]


def get_media_stats(user_id: Optional[str] = None) -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("""
                SELECT 
                    COUNT(*) as total_files,
                    COALESCE(SUM(file_size), 0) as total_size_bytes,
                    COALESCE(SUM(CASE WHEN file_type = 'video' THEN 1 ELSE 0 END), 0) as video_count,
                    COALESCE(SUM(CASE WHEN file_type = 'image' THEN 1 ELSE 0 END), 0) as image_count
                FROM media_files
                WHERE user_id = ?
            """, (user_id,))
        else:
            cursor.execute("""
                SELECT 
                    COUNT(*) as total_files,
                    COALESCE(SUM(file_size), 0) as total_size_bytes,
                    COALESCE(SUM(CASE WHEN file_type = 'video' THEN 1 ELSE 0 END), 0) as video_count,
                    COALESCE(SUM(CASE WHEN file_type = 'image' THEN 1 ELSE 0 END), 0) as image_count
                FROM media_files
            """)
        row = dict(cursor.fetchone())
        return row


def delete_media_file(file_id: str, user_id: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("DELETE FROM media_files WHERE id = ? AND user_id = ?", (file_id, user_id))
        else:
            cursor.execute("DELETE FROM media_files WHERE id = ?", (file_id,))
        conn.commit()
        return cursor.rowcount > 0


# =============================================================================
# MODULE 05: NOTIFICATION SYSTEM DATABASE METHODS
# =============================================================================
def create_notification(
    type: str,
    title: str,
    message: str = "",
    link: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    user_id: str = ""
) -> Dict[str, Any]:
    notif_id = f"notif_{uuid.uuid4().hex[:10]}"
    now_iso = datetime.now().isoformat()
    meta_json = json.dumps(metadata or {})
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO notifications (id, type, title, message, link, is_read, metadata, created_at, user_id)
            VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)
        """, (notif_id, type, title, message, link, meta_json, now_iso, user_id or ""))
        conn.commit()
    return {
        "id": notif_id,
        "type": type,
        "title": title,
        "message": message,
        "link": link,
        "is_read": 0,
        "metadata": metadata or {},
        "created_at": now_iso
    }


def list_notifications(unread_only: bool = False, limit: int = 50, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        clauses = []
        params: List[Any] = []
        if user_id:
            clauses.append("user_id = ?")
            params.append(user_id)
        if unread_only:
            clauses.append("is_read = 0")
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)
        cursor.execute(f"SELECT * FROM notifications {where_sql} ORDER BY created_at DESC LIMIT ?", tuple(params))
        rows = [dict(r) for r in cursor.fetchall()]
        for r in rows:
            try:
                r["metadata"] = json.loads(r.get("metadata") or "{}")
            except Exception:
                r["metadata"] = {}
        return rows


def mark_notification_as_read(notif_id: str, user_id: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?", (notif_id, user_id))
        else:
            cursor.execute("UPDATE notifications SET is_read = 1 WHERE id = ?", (notif_id,))
        conn.commit()
        return cursor.rowcount > 0


def mark_all_notifications_as_read(user_id: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("UPDATE notifications SET is_read = 1 WHERE is_read = 0 AND user_id = ?", (user_id,))
        else:
            cursor.execute("UPDATE notifications SET is_read = 1 WHERE is_read = 0")
        conn.commit()
        return cursor.rowcount > 0


def delete_notification(notif_id: str, user_id: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("DELETE FROM notifications WHERE id = ? AND user_id = ?", (notif_id, user_id))
        else:
            cursor.execute("DELETE FROM notifications WHERE id = ?", (notif_id,))
        conn.commit()
        return cursor.rowcount > 0


def get_unread_notifications_count(user_id: Optional[str] = None) -> int:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT COUNT(*) as unread FROM notifications WHERE is_read = 0 AND user_id = ?", (user_id,))
        else:
            cursor.execute("SELECT COUNT(*) as unread FROM notifications WHERE is_read = 0")
        row = cursor.fetchone()
        return row["unread"] if row else 0


def get_notification_preferences() -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM notification_preferences WHERE id = 1")
        row = cursor.fetchone()
        return dict(row) if row else {"in_app": 1, "email_enabled": 0, "email_recipient": ""}


def update_notification_preferences(in_app: bool, email_enabled: bool, email_recipient: str = "") -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE notification_preferences
            SET in_app = ?, email_enabled = ?, email_recipient = ?
            WHERE id = 1
        """, (1 if in_app else 0, 1 if email_enabled else 0, email_recipient.strip()))
        conn.commit()
        return cursor.rowcount > 0


# =============================================================================
# USER MANAGEMENT & AUTHENTICATION DATABASE METHODS
# =============================================================================
def create_user(
    name: str,
    email: str,
    password_hash: str,
    role: str = "admin",
    avatar_url: str = ""
) -> Dict[str, Any]:
    user_id = f"usr_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now().isoformat()
    clean_email = email.strip().lower()
    clean_name = name.strip()

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO users (id, name, email, password_hash, role, avatar_url, created_at, last_login)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (user_id, clean_name, clean_email, password_hash, role, avatar_url, now_iso, now_iso))
        conn.commit()

    return {
        "id": user_id,
        "name": clean_name,
        "email": clean_email,
        "role": role,
        "avatar_url": avatar_url,
        "created_at": now_iso,
        "last_login": now_iso
    }


def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    clean_email = email.strip().lower()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE LOWER(email) = LOWER(?)", (clean_email,))
        row = cursor.fetchone()
        return dict(row) if row else None


def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def update_user_last_login(user_id: str) -> bool:
    now_iso = datetime.now().isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET last_login = ? WHERE id = ?", (now_iso, user_id))
        conn.commit()
        return cursor.rowcount > 0


def count_users() -> int:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) as cnt FROM users")
        row = cursor.fetchone()
        return row["cnt"] if row else 0


def list_users() -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, name, email, role, avatar_url, created_at, last_login FROM users ORDER BY created_at DESC")
        rows = [dict(r) for r in cursor.fetchall()]
        return rows


def change_user_password(user_id: str, new_password_hash: str) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_password_hash, user_id))
        conn.commit()
        return cursor.rowcount > 0


def db_revoke_token(jti: str, expires_at: str = "") -> None:
    if not jti:
        return
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO revoked_tokens (jti, expires_at)
            VALUES (?, ?)
            ON CONFLICT(jti) DO NOTHING
        """, (jti, expires_at or datetime.now().isoformat()))
        conn.commit()


def db_is_token_revoked(jti: Optional[str]) -> bool:
    if not jti:
        return False
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT jti FROM revoked_tokens WHERE jti = ?", (jti,))
        return cursor.fetchone() is not None


def db_increment_user_token_version(user_id: str) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET token_version = COALESCE(token_version, 0) + 1 WHERE id = ?", (user_id,))
        conn.commit()
        return cursor.rowcount > 0


def backfill_legacy_user_ownership(admin_user_id: str) -> None:
    """Assigns any legacy unowned rows (user_id='') once to the primary admin."""
    if not admin_user_id:
        return
    with get_connection() as conn:
        cursor = conn.cursor()
        for tbl in (
            "posts", "templates", "ai_generations", "ai_usage_logs",
            "bulk_upload_batches", "bulk_upload_items",
            "media_folders", "media_files", "notifications", "analytics_snapshots"
        ):
            try:
                cursor.execute(f"UPDATE {tbl} SET user_id = ? WHERE user_id IS NULL OR user_id = ''", (admin_user_id,))
            except Exception:
                pass
        conn.commit()


def _encrypt_account_metadata(metadata: Dict[str, Any]) -> Dict[str, Any]:
    meta_copy = dict(metadata or {})
    if "token_payload" in meta_copy and meta_copy["token_payload"] is not None:
        raw_tp = json.dumps(meta_copy.pop("token_payload"))
        meta_copy["_enc_token_payload"] = encrypt_secret(raw_tp)
    return meta_copy


def _decrypt_account_metadata(raw_meta: Optional[str]) -> Dict[str, Any]:
    try:
        meta = json.loads(raw_meta or "{}")
    except Exception:
        meta = {}
    if isinstance(meta, dict) and "_enc_token_payload" in meta:
        dec = decrypt_secret(meta.pop("_enc_token_payload"))
        if dec:
            try:
                meta["token_payload"] = json.loads(dec)
            except Exception:
                pass
    return meta


# =============================================================================
# MULTI-TENANT SOCIAL ACCOUNTS DATABASE METHODS
# =============================================================================
def db_save_social_account(user_id: str, platform: str, account_data: Dict[str, Any]) -> Dict[str, Any]:
    acc_id = str(account_data.get("id", ""))
    name = str(account_data.get("name", "Social Account"))
    access_token = account_data.get("access_token", "")
    enc_access_token = encrypt_secret(access_token) if access_token else ""
    token_file = account_data.get("token_file", "")
    avatar = account_data.get("avatar", "")
    subscriber_count = int(account_data.get("subscriber_count", 0) or 0)
    view_count = int(account_data.get("view_count", 0) or 0)
    is_active = 1 if account_data.get("is_active", True) else 0
    now_iso = datetime.now().isoformat()
    enc_meta = _encrypt_account_metadata(account_data.get("metadata", {}))
    meta_json = json.dumps(enc_meta)

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO social_accounts (
                id, user_id, platform, name, access_token, token_file, avatar,
                subscriber_count, view_count, is_active, metadata, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, platform, id) DO UPDATE SET
                name = excluded.name,
                access_token = CASE WHEN excluded.access_token != '' THEN excluded.access_token ELSE social_accounts.access_token END,
                token_file = CASE WHEN excluded.token_file != '' THEN excluded.token_file ELSE social_accounts.token_file END,
                avatar = CASE WHEN excluded.avatar != '' THEN excluded.avatar ELSE social_accounts.avatar END,
                subscriber_count = CASE WHEN excluded.subscriber_count > 0 THEN excluded.subscriber_count ELSE social_accounts.subscriber_count END,
                view_count = CASE WHEN excluded.view_count > 0 THEN excluded.view_count ELSE social_accounts.view_count END,
                is_active = excluded.is_active,
                metadata = CASE WHEN excluded.metadata != '{}' THEN excluded.metadata ELSE social_accounts.metadata END,
                updated_at = excluded.updated_at
        """, (
            acc_id, user_id, platform, name, enc_access_token, token_file, avatar,
            subscriber_count, view_count, is_active, meta_json, now_iso, now_iso
        ))
        conn.commit()

    return {
        "id": acc_id,
        "user_id": user_id,
        "platform": platform,
        "name": name,
        "access_token": access_token,
        "token_file": token_file,
        "avatar": avatar,
        "subscriber_count": subscriber_count,
        "view_count": view_count,
        "is_active": bool(is_active)
    }


def db_get_user_social_accounts(user_id: str) -> Dict[str, List[Dict[str, Any]]]:
    result: Dict[str, List[Dict[str, Any]]] = {
        "youtube": [],
        "facebook": [],
        "instagram": []
    }
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, user_id, platform, name, access_token, token_file, avatar,
                   subscriber_count, view_count, is_active, metadata, created_at, updated_at
            FROM social_accounts
            WHERE user_id = ?
            ORDER BY created_at ASC
        """, (user_id,))
        for row in cursor.fetchall():
            acc = dict(row)
            acc["access_token"] = decrypt_secret(acc.get("access_token"))
            acc["is_active"] = bool(acc["is_active"])
            acc["metadata"] = _decrypt_account_metadata(acc.get("metadata"))
            p = acc.get("platform", "").lower()
            if p in result:
                result[p].append(acc)
    return result


def db_get_social_account(platform: str, account_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("""
                SELECT * FROM social_accounts
                WHERE platform = ? AND id = ? AND user_id = ?
            """, (platform, account_id, user_id))
        else:
            cursor.execute("""
                SELECT * FROM social_accounts
                WHERE platform = ? AND id = ?
                LIMIT 1
            """, (platform, account_id))
        row = cursor.fetchone()
        if row:
            acc = dict(row)
            acc["access_token"] = decrypt_secret(acc.get("access_token"))
            acc["is_active"] = bool(acc["is_active"])
            acc["metadata"] = _decrypt_account_metadata(acc.get("metadata"))
            return acc
        return None


def db_delete_user_social_account(user_id: str, platform: str, account_id: str) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            DELETE FROM social_accounts
            WHERE user_id = ? AND platform = ? AND id = ?
        """, (user_id, platform, account_id))
        conn.commit()
        return cursor.rowcount > 0


def db_count_social_accounts(user_id: Optional[str] = None) -> int:
    with get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("SELECT COUNT(*) as cnt FROM social_accounts WHERE user_id = ?", (user_id,))
        else:
            cursor.execute("SELECT COUNT(*) as cnt FROM social_accounts")
        row = cursor.fetchone()
        return row["cnt"] if row else 0


def db_save_user_meta_token(user_id: str, access_token: str) -> None:
    now_iso = datetime.now().isoformat()
    enc_token = encrypt_secret(access_token) if access_token else ""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO user_meta_tokens (user_id, access_token, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                access_token = excluded.access_token,
                updated_at = excluded.updated_at
        """, (user_id, enc_token, now_iso))
        conn.commit()


def db_get_user_meta_token(user_id: str) -> Optional[str]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT access_token FROM user_meta_tokens WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
        if not row or not row["access_token"]:
            return None
        return decrypt_secret(row["access_token"]) or None


def get_protected_media_paths() -> List[str]:
    """
    Returns media file paths/URIs that are still explicitly saved in Media Library
    or staged in pending Bulk Upload batches so 24h post cleanup does not delete them.
    """
    refs: List[str] = []
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT file_path, relative_url FROM media_files")
        for row in cursor.fetchall():
            if row["file_path"]:
                refs.append(row["file_path"])
            if row["relative_url"]:
                refs.append(row["relative_url"])

        cursor.execute("SELECT video_path, relative_video_url FROM bulk_upload_items WHERE status != 'SCHEDULED'")
        for row in cursor.fetchall():
            if row["video_path"]:
                refs.append(row["video_path"])
            if row["relative_video_url"]:
                refs.append(row["relative_video_url"])
    return refs




