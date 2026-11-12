# OmniPost – Multi-Platform Cross-Poster & Scheduler (v2.0)

OmniPost is an automated publishing and scheduling engine with a local Web Dashboard built for creator **@dot.deepax**. It allows you to upload a single vertical video file, write your title and caption once, and publish or schedule it across **multiple YouTube Channels, Instagram Accounts, and Facebook Pages simultaneously**.

---

## 📚 Complete Setup & Credentials Guides

Detailed, step-by-step documentation with all latest UI updates, Do's & Don'ts, and troubleshooting:

1. 📘 **[Meta Setup Guide (Facebook Pages & Instagram Reels)](docs/META_SETUP_GUIDE.md)**:
   - Full walkthrough of Meta Developer Portal (Use cases, permissions, App ID, Graph API Explorer).
   - How to avoid the *"Invalid Scopes"* error and bypass Business Portfolio requirements.
   - Master User Token generation for multi-page auto-discovery.
   - 1-to-1 Instagram-to-Facebook Page linking architecture.

2. 📺 **[YouTube Shorts Setup Guide (Multi-Channel API)](docs/YOUTUBE_SETUP_GUIDE.md)**:
   - Full walkthrough of Google Cloud Console (YouTube Data API v3).
   - OAuth Consent Screen configuration & critical Test Users setup.
   - `client_secrets.json` download and placement.
   - Connecting unlimited YouTube channels via one-click OAuth login.
   - Cloud-native scheduled Shorts publishing.

---

## 🚀 Key Features

- **Multi-Account & Multi-Page Support**:
  - **YouTube**: Manage multiple channels (each with isolated Google OAuth tokens in `tokens/`).
  - **Facebook**: Manage and post to multiple Facebook Pages simultaneously.
  - **Instagram**: Manage and post to multiple Instagram Business/Creator accounts.
- **One-Click Meta Auto-Sync**: Connect once with your Meta token, and OmniPost automatically discovers and links all your Facebook Pages and connected Instagram accounts!
- **Publish Now OR Schedule for Later**:
  - ⚡ **Instant Publishing**: Parallel chunked uploads to all selected accounts in real-time.
  - ⏰ **Scheduled Publishing**: Set any future date & time. Uses persistent queue (`config/scheduled_jobs.json`) so your scheduled posts survive server restarts!
- **Selective Destination Targeting**: Check or uncheck individual accounts with "Select All" / "Clear" buttons.
- **Pre-Upload Video Validation**: Uses `ffprobe` to verify duration, 9:16 vertical ratio, and codecs before triggering API calls.
- **Real-Time Live Logs**: Terminal-style live streaming progress for every target destination.

---

## 📁 Architecture Overview

```text
OmniPost/
│
├── backend/
│   ├── __init__.py
│   ├── config.py             # Global settings & environment loader
│   ├── accounts_manager.py   # Multi-account persistence & Meta auto-sync
│   ├── scheduler.py          # Persistent restart-safe scheduling (APScheduler)
│   ├── video_validator.py    # FFprobe vertical 9:16 aspect ratio & duration validator
│   ├── youtube_uploader.py   # Multi-channel OAuth & YouTube Data API v3
│   ├── meta_uploader.py      # Multi-Page Facebook & Multi-Account Instagram API
│   └── orchestrator.py       # Multi-target parallel pipeline & formatting
│
├── config/
│   ├── accounts.json         # All connected YouTube channels, FB Pages & IGs
│   └── scheduled_jobs.json   # Persistent scheduled publishing queue
│
├── docs/
│   ├── META_SETUP_GUIDE.md   # Complete step-by-step Meta Graph API guide
│   └── YOUTUBE_SETUP_GUIDE.md# Complete step-by-step YouTube Data API v3 guide
│
├── tokens/                   # Channel-specific YouTube OAuth tokens
├── uploads/                  # Temporary media upload storage
├── web/
│   ├── static/               # CSS, JS & theme assets
│   └── templates/index.html  # Modern Tailwind CSS multi-hub dashboard
│
├── .env.example              # Environment variables template
├── requirements.txt          # Python dependencies
├── app.py                    # FastAPI server & endpoints
├── run.py                    # Pre-flight checks & server launcher
└── README.md
```

---

## 🛠️ Quick Start

### 1. Run OmniPost
In Windows PowerShell:
```powershell
.\venv\Scripts\python.exe run.py
```

### 2. Open Web Dashboard
Open your browser to:
**[http://127.0.0.1:8000](http://127.0.0.1:8000)**

---

## 🎯 How to Publish or Schedule

1. Open `http://127.0.0.1:8000`.
2. Drag and drop your vertical 9:16 video (`.mp4`, `.mov`).
3. Enter your **Title**, **Caption**, and **Tags**.
4. In the **Publish Destinations** panel, select the accounts you want to post to (or click "Select All").
5. Choose your mode:
   - **Post Immediately ⚡**: Click **"🚀 Publish Everywhere"**.
   - **Schedule for Later ⏰**: Select target date/time and click **"⏰ Schedule Across Accounts"**.
