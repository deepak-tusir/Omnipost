# YouTube Shorts Setup Guide (Multi-Channel API)
*OmniPost YouTube Data API v3 & Multi-Channel OAuth Guide*

---

## 📌 Overview
YouTube Shorts par automated video upload karne ke liye Google Cloud Platform ka **YouTube Data API v3** use hota hai. 

OmniPost me **Google OAuth 2.0** ka use hota hai — iska sabse bada fayda yeh hai ki aapko koi manual daily key update nahi karni padti. Aap sirf ek baar browser me Google account se login karke approve karte hain, aur OmniPost uska token locally save karke **automatically refresh** karta rehta hai.

Aap chahein toh **1 Channel ya 10 Alag-Alag YouTube Channels** ko OmniPost se connect kar sakte hain!

---

## 🛑 Sabse Zaroori Rules (Kya Dhyan Me Rakhna Hai Aur Kya Nahi)

### ✅ KYA KAREIN (DO's):
1. **OAuth Consent Screen**: User Type me hamesha **"External"** chunein.
2. **Test Users (Sabse Zaroori Step!)**: Jab app testing mode me hoti hai, toh **"Test Users"** section me apna wahi Google Email zaroor add karein jisse aapka YouTube channel bana hua hai. *(Agar email add nahi karenge, toh login karte waqt "Access blocked: App has not completed verification" ka error aayega).*
3. **Application Type**: Credentials banate waqt Application Type me hamesha **"Desktop app"** chunein (Web application ya Android nahi).
4. **File Name**: Download hone wali JSON file ka naam rename karke exact **`client_secrets.json`** rakhna hai aur use `OmniPost/` ke main folder me rakhna hai.
5. **Shorts Rule**: YouTube kisi video ko Short tabhi manta hai jab:
   - Aspect ratio vertical 9:16 (1080x1920) ho.
   - Duration 60 seconds ke andar ho (OmniPost automatically title/description me `#Shorts` bhi append kar deta hai).

### ❌ KYA NA KAREIN (DON'Ts):
1. **API Key create mat karein**: Google Cloud me "API Key" naam ka option hota hai, usko create mat karein. Video upload karne ke liye API Key kaam nahi karti, **OAuth 2.0 Client ID** hi chahiye hoti hai.
2. **Scopes me galat permission mat chunein**: Sirf `../auth/youtube.upload` aur `../auth/youtube` hi select karein.
3. **`client_secrets.json` aur `token.json` ko publicly share na karein**: Yeh aapke channel ki direct keys hain.

---

## 🛠️ Step-by-Step Complete Setup

### Step 1: Google Cloud Project Banayein
1. Browser me open kijiye: **[console.cloud.google.com](https://console.cloud.google.com/)**
2. Apne Google Account se login kijiye (behtar hai usi account se karein jisme YouTube channel hai).
3. Top-left corner me Project dropdown par click kijiye -> **"New Project"**.
4. Project Name: `OmniPost` likhiye aur **"Create"** par click kijiye.
5. Top bar se apna naya project select kar lijiye.

---

### Step 2: YouTube Data API v3 Enable Karein
1. Left side ke menu (☰) par click kijiye -> **APIs & Services > Library**.
2. Search bar me type kijiye: `YouTube Data API v3`.
3. Us par click kijiye aur blue button **"Enable"** dabaiye.

---

### Step 3: OAuth Consent Screen Configure Karein
1. Left menu se **APIs & Services > OAuth consent screen** par jaiye.
2. User Type me chunein: 👉 **"External"** -> Click **Create**.
3. **App Information**:
   - **App name**: `OmniPost Auto-Poster`
   - **User support email**: Apna email chunein.
   - **Developer contact email**: Apna email daalein.
   - Click **Save and Continue**.
4. **Scopes**:
   - Click kijiye: **"Add or Remove Scopes"**.
   - Filter me search karke yeh do scopes tick kijiye:
     - `https://www.googleapis.com/auth/youtube.upload` (Video upload karne ke liye)
     - `https://www.googleapis.com/auth/youtube` (Channel manage karne ke liye)
   - Click **Update** -> Click **Save and Continue**.
5. **Test Users (Crucial Step!)**:
   - Click kijiye: **"+ Add Users"**.
   - Apne YouTube channel ka Google Email Address daaliye.
   - Click **Add** -> Click **Save and Continue**.
6. **Back to Dashboard** dabaiye.

---

### Step 4: OAuth 2.0 Client ID Download Karein
1. Left menu me **APIs & Services > Credentials** par jaiye.
2. Top par click kijiye: **"+ Create Credentials"** -> select kijiye: 👉 **"OAuth client ID"**.
3. **Application type**: Dropdown me se select kijiye: 👉 **"Desktop app"**.
4. Name: `OmniPost Desktop Client` likh dijiye.
5. Click kijiye: **"Create"**.
6. Screen par ek popup aayega jisme likha hoga *OAuth client created*.
7. Wahan **"Download JSON"** button par click kijiye!
8. Download hui file ka naam badal kar exact yeh rakh dijiye:
   ```text
   client_secrets.json
   ```
9. Is file ko apne project ke root folder me paste kar dijiye:
   ```text
   C:\Users\panka\OneDrive\Desktop\antigravity\OmniPost\client_secrets.json
   ```

---

### Step 5: Channel Connect Karein (Via OmniPost Dashboard)

1. OmniPost app start kijiye:
   ```powershell
   .\venv\Scripts\python.exe run.py
   ```
2. Browser me open kijiye: **[http://127.0.0.1:8000](http://127.0.0.1:8000)**
3. Top-right me **"Manage Accounts"** par click kijiye.
4. Red button dabaiye: **"Connect YouTube Channel"**!
5. Channel ka label daaliye (e.g. `Main Channel` ya `@dot.deepax`).
6. Ek browser tab khulega Google Login ka:
   - Apna Google Account chunein.
   - Agar warning aaye *"Google hasn't verified this app"*, toh **Advanced > Go to OmniPost Auto-Poster (unsafe)** par click kijiye (yeh standard warning hoti hai un apps ke liye jo testing mode me hoti hain).
   - Saari permissions par **Allow / Continue** kijiye.
7. Login complete hote hi browser tab band ho jayega aur aapka YouTube Channel OmniPost Dashboard me add ho jayega!

---

## 📺 Multi-Channel Setup (Multiple YouTube Channels Kaise Jodein?)

Agar aapke paas 2 ya 3 YouTube channels hain:
1. Aapko Google Cloud me naya project banane ki zaroorat **nahi** hai! Wahi ek `client_secrets.json` saare channels ke liye kaam karega.
2. Bas OmniPost Dashboard me jakar fir se **"Connect YouTube Channel"** dabayein.
3. Dusre channel ka label daalein (e.g. `Gaming Clips`).
4. Browser me login karte waqt apna **dusra Google account / brand channel** chunein aur approve kar dein.
5. OmniPost automatically dusre channel ka token [`tokens/yt_gaming_clips.json`](file:///c:/Users/panka/OneDrive/Desktop/antigravity/OmniPost/tokens) me save kar lega!
6. Ab Dashboard par dono channels alag-alag checkboxes ke saath dikhai denge!

---

## ⏰ Scheduled Shorts Publishing (Automated Scheduling)
OmniPost me jab aap kisi Short ko schedule karte hain:
- YouTube API me woh video automatically `private` mode me upload ho jati hai aur Google ke servers par `publishAt` timestamp set ho jata hai.
- Jaise hi aapka chuna hua time aata hai, YouTube automatically us video ko public Short bana deta hai, chahe us waqt aapka PC on ho ya off!
