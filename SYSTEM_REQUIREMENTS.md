# 📋 OmniPost - Complete System & Running Requirements Guide

Yeh document batata hai ki OmniPost ko kisi bhi computer par 0 se lekar 100% run karne ke liye kya-kya cheezein required (zaroori) hain.

---

## 1. System Prerequisites (Computer & Software Requirements)

| Component | Minimum Required | Recommended | Kiske Liye Chahiye? |
| :--- | :--- | :--- | :--- |
| **Operating System** | Windows 10/11, macOS, ya Linux | Windows 11 (64-bit) | Local Web Application chalane ke liye |
| **Python** | Python 3.10+ | Python 3.12 | Backend code execution |
| **FFmpeg / FFprobe** | FFmpeg 5.0+ | Latest FFmpeg | Video aspect ratio (9:16 vertical) aur duration validate karne ke liye |
| **Browser** | Chrome / Edge / Brave / Firefox | Latest Chrome / Edge | Web Dashboard (`http://127.0.0.1:8000`) access ke liye |
| **Internet** | 5-10 Mbps upload | High-speed broadband | Multi-platform simultaneous video upload ke liye |
| **Local Port** | Port `8000` | Port `8000` (Free hona chahiye) | Web Dashboard local server ke liye |

---

## 2. Python Packages & Dependencies (`requirements.txt`)

Sabhi required Python libraries ko install karne ke liye terminal me run karein:
```powershell
pip install -r requirements.txt
```

### Detailed Package Breakdown:
1. **`fastapi>=0.110.0`**: Backend Web Framework jo REST APIs aur endpoints handle karta hai.
2. **`uvicorn[standard]>=0.28.0`**: Fast ASGI server jo dashboard ko `http://127.0.0.1:8000` par host karta hai.
3. **`python-multipart>=0.0.9`**: Video files (`.mp4`, `.mov`) ko drag & drop ke zariye local server par receive karta hai.
4. **`aiofiles>=23.2.1`**: Video files ko asynchronously disk par save karta hai bina server freeze kiye.
5. **`jinja2>=3.1.3`**: Dark-mode Tailwind HTML UI templates ko render karta hai.
6. **`python-dotenv>=1.0.1`**: `.env` file se credentials load aur UI se update karta hai.
7. **`pydantic-settings>=2.2.1`**: Environment settings ko validate karta hai.
8. **`requests>=2.31.0`**: Meta Graph API (Facebook Pages & Instagram) se communicate karta hai.
9. **`httpx>=0.27.0`**: Async network requests handle karta hai.
10. **`google-api-python-client>=2.122.0`**: YouTube Data API v3 se YouTube Shorts resumable upload karta hai.
11. **`google-auth-oauthlib>=1.2.0`**: Google account login aur channel authentication window open karta hai.
12. **`google-auth-httplib2>=0.2.0`**: Google authentication ke HTTP requests handle karta hai.
13. **`apscheduler>=3.10.4`**: Video ko future me schedule karne ke liye background timer aur job queue run karta hai.

---

## 3. API Credentials & Access Requirements (Platform-Wise)

### A. YouTube Shorts Requirements:
- **Google Cloud Console Project**: Ek project (e.g. `OmniPost`).
- **Enabled API**: `YouTube Data API v3`.
- **OAuth Client ID File**: Desktop app credentials download karke `client_secrets.json` (Dashboard se direct drag-drop upload ho jati hai).
- **Test Users**: `Audience > Test users` me aapka channel wala email address added hona chahiye.

### B. Facebook Page Reels Requirements:
- **Meta Developer App**: App type Business ya Other (Mode: Development).
- **Meta App ID**: Dashboard Settings me paste karna hota hai (e.g. `1183543830770876`).
- **Meta App Secret**: Basic settings se copy karke Dashboard me save karein (Permanent token exchange ke liye).
- **Meta User Access Token**: Graph API Explorer se generated token jisme yeh permissions hon:
  - `pages_show_list`
  - `pages_manage_posts`
  - `pages_read_engagement`
- **Page Access**: Aap us Facebook Page ke **Admin / Full Control Manager** hone chahiye.

### C. Instagram Reels Requirements:
- **Instagram Professional/Creator Account**: Facebook Page se 1-to-1 linked hona chahiye.
- **Public URL**: Instagram ke media container creation ke liye `PUBLIC_BASE_URL` (e.g. free ngrok tunnel) lagti hai. *(Facebook Reels aur YouTube ke liye iski koi zaroorat nahi hai).*

---

## 4. 1-Minute Quick Start Commands

Naye setup par project ko run karne ke liye:

```powershell
# 1. Virtual Environment banayein aur activate karein
python -m venv venv
.\venv\Scripts\Activate.ps1

# 2. Saari dependencies install karein
pip install -r requirements.txt

# 3. Server start karein
python run.py
```

Dashboard access: 👉 **[http://127.0.0.1:8000](http://127.0.0.1:8000)**
