# OmniPost – Step-by-Step API Credentials & Setup Guide

This guide walks you through setting up credentials for **YouTube Shorts**, **Instagram Reels**, and **Facebook Page Reels**.

---

## Part 1: YouTube Data API v3 (Google Cloud Platform)

YouTube uploading uses Google OAuth 2.0 with the YouTube Data API v3. Once configured, OmniPost stores a `token.json` file so you only log in once in your browser. Subsequent uploads happen automatically without prompting.

### Step 1.1: Create a Google Cloud Project
1. Go to the [Google Cloud Console](https://console.cloud.google.com/).
2. Log in with the Google Account that owns your YouTube channel (`@dot.deepax`).
3. Click the Project dropdown at the top left -> **New Project**.
4. Name it `OmniPost` and click **Create**.

### Step 1.2: Enable YouTube Data API v3
1. In your new project, navigate to **APIs & Services > Library**.
2. Search for `YouTube Data API v3`.
3. Click on it and press **Enable**.

### Step 1.3: Configure the OAuth Consent Screen
1. Go to **APIs & Services > OAuth consent screen**.
2. Select User Type: **External** -> Click **Create**.
3. Fill in:
   - **App name**: `OmniPost Auto-Poster`
   - **User support email**: Your Google email
   - **Developer contact email**: Your Google email
4. Click **Save and Continue**.
5. In **Scopes**, click **Add or Remove Scopes**:
   - Filter and select: `https://www.googleapis.com/auth/youtube.upload`
   - Filter and select: `https://www.googleapis.com/auth/youtube`
   - Click **Update** -> **Save and Continue**.
6. In **Test Users** (*Crucial for personal apps*):
   - Click **+ Add Users**.
   - Enter your YouTube channel's Google email address.
   - Click **Add** -> **Save and Continue**.
7. Click **Back to Dashboard**.

### Step 1.4: Create OAuth 2.0 Credentials
1. Go to **APIs & Services > Credentials**.
2. Click **+ Create Credentials** at the top -> select **OAuth client ID**.
3. Choose Application type: **Desktop app**.
4. Name it: `OmniPost Desktop Client`.
5. Click **Create**.
6. In the modal that appears, click **Download JSON**.
7. Rename the downloaded file to `client_secrets.json` and save it directly into the root folder of this project (`OmniPost/client_secrets.json`).

> **First Run Note:** When you trigger your first YouTube upload, a browser tab will automatically pop up asking you to grant permission. Click your account, click **Advanced -> Go to OmniPost (unsafe)** (standard for self-hosted apps in testing mode), and accept. OmniPost will save `token.json` and will never ask again!

---

## Part 2: Meta Graph API (Facebook Page & Instagram Reels)

Meta handles both Facebook Page posts and Instagram Reels through the Meta Graph API.

### Prerequisites:
1. A **Facebook Page** for your brand (`@dot.deepax`).
2. An **Instagram Professional / Creator / Business Account** (`@dot.deepax`).
3. **Link them together**: In Instagram app -> *Edit profile* -> *Page* -> Connect your Facebook Page (or via Facebook Page *Settings > Linked Accounts > Instagram*).

---

### Step 2.1: Create a Meta Developer App
1. Go to [developers.facebook.com](https://developers.facebook.com/).
2. Log in with your Facebook account.
3. Click **My Apps** (top right) -> **Create App**.
4. Select **Other** as the use case -> click **Next**.
5. Select App Type: **Business** -> click **Next**.
6. Give your App a name (e.g., `OmniPost Automator`) and click **Create App**.

---

### Step 2.2: Add Products
In your App Dashboard:
1. Locate **Instagram Graph API** and click **Set Up**.
2. Go back to Add Products and locate **Facebook Login for Business** and click **Set Up**.

---

### Step 2.3: Generate Access Tokens via Graph API Explorer
1. Open the [Meta Graph API Explorer](https://developers.facebook.com/tools/explorer/).
2. In the top-right corner:
   - **Meta App**: Select your newly created app (`OmniPost Automator`).
   - **User or Page**: Select `User Token`.
3. In the **Permissions** panel, add the following scopes:
   - `pages_show_list`
   - `pages_read_engagement`
   - `pages_manage_posts`
   - `instagram_basic`
   - `instagram_content_publish`
4. Click **Generate Access Token**.
5. A popup will ask you to grant permission to your Facebook Page and linked Instagram Account. Select them both and accept all permissions.

---

### Step 2.4: Find Your Page ID and Instagram Business Account ID
In the Graph API Explorer query bar, enter:
```http
GET /me/accounts?fields=id,name,access_token,instagram_business_account{id,username}
```
Click **Submit**. The JSON response will look like this:
```json
{
  "data": [
    {
      "id": "123456789012345",              <-- This is your FACEBOOK_PAGE_ID
      "name": "Dot Deepax",
      "access_token": "EAA...",             <-- Page Access Token
      "instagram_business_account": {
        "id": "987654321098765",            <-- This is your INSTAGRAM_BUSINESS_ACCOUNT_ID
        "username": "dot.deepax"
      }
    }
  ]
}
```
Copy these values into your `.env` file:
- `FACEBOOK_PAGE_ID`
- `INSTAGRAM_BUSINESS_ACCOUNT_ID`

---

### Step 2.5: Generate Long-Lived / Permanent Page Access Token
Tokens generated in the Explorer expire in 1-2 hours. To generate a long-lived or permanent token:

1. **Get your App ID and App Secret**:
   - In Meta App Dashboard -> **App settings > Basic**.
   - Copy **App ID** and **App secret**. Put them in `.env`.
2. **Exchange short-lived User Token for a 60-day Long-Lived User Token**:
   Run this in your browser or PowerShell (replace placeholders):
   ```bash
   curl "https://graph.facebook.com/v19.0/oauth/access_token?grant_type=fb_exchange_token&client_id=YOUR_APP_ID&client_secret=YOUR_APP_SECRET&fb_exchange_token=YOUR_SHORT_LIVED_TOKEN"
   ```
   Save the returned `access_token` as `META_USER_ACCESS_TOKEN`.
3. **Get Permanent Page Access Token**:
   Now query `/me/accounts` with that long-lived token:
   ```bash
   curl "https://graph.facebook.com/v19.0/me/accounts?access_token=YOUR_LONG_LIVED_USER_TOKEN"
   ```
   The `access_token` inside the Page object will be a **never-expiring Page Access Token**!
   Save this as `FACEBOOK_PAGE_ACCESS_TOKEN` in your `.env`.

---

### Step 2.6: Video Hosting Requirement for Instagram Reels API
Meta's Instagram Content Publishing API requires the video to be accessible by Meta's crawler via a public HTTPS URL (e.g., `video_url`).
OmniPost handles this seamlessly:
- **Option A (Zero-cost Local Tunnel - Recommended)**:
  Run [ngrok](https://ngrok.com/) on port 8000:
  ```powershell
  ngrok http 8000
  ```
  Copy the https forwarding URL (e.g. `https://xyz.ngrok-free.app`) and set:
  ```env
  PUBLIC_BASE_URL=https://xyz.ngrok-free.app
  ```
  When you upload a file in OmniPost, the app temporarily exposes the uploaded file so Meta can download it, publishes it as an Instagram Reel, and closes it.
- **Option B (Meta Direct Resumable Upload for Facebook)**:
  Facebook Page Reels are uploaded directly using binary chunk transfer sessions, so no public URL is needed for Facebook!

---

## Verification Checklist

Before running OmniPost:
- [ ] `requirements.txt` installed in virtual environment (`pip install -r requirements.txt`)
- [ ] `client_secrets.json` placed in root directory
- [ ] `.env` created from `.env.example` with valid credentials
- [ ] FFmpeg is installed and accessible in system PATH (`ffmpeg -version`)
