# Meta Graph API Setup Guide (Facebook Pages & Instagram Reels)
*OmniPost Multi-Account & Multi-Page Publishing Guide (Updated for Latest Meta UI)*

---

## 📌 Overview
Is guide me step-by-step bataya gaya hai ki Meta Developer portal se **Access Token** aur **App ID** kaise nikaalni hai, taaki aap ek hi click me apne **saare Facebook Pages aur Instagram Accounts** par video reels publish kar sakein.

---

## 🛑 Sabse Zaroori Rules (Kya Dhyan Me Rakhna Hai Aur Kya Nahi)

### ✅ KYA KAREIN (DO's):
1. **App Name**: Hamesha simple naam rakhein jaise `OmniPost Auto`, `Content Manager`, ya `My Poster Tool`.
2. **Business Portfolio**: Agar pucha jaye, toh hamesha **"I don't want to connect a business portfolio yet"** chunein (isse bina business verification ke aapka kaam foran ho jata hai).
3. **Instagram Linking**: Har Instagram Professional account ko kisi na kisi **Facebook Page** se connect karein. (Meta ka 1-to-1 rule: *1 Page = 1 Instagram Account*).
4. **Permissions Sirf Exact Chunein**: Facebook Pages ke liye sirf:
   - `pages_show_list`
   - `pages_manage_posts`
5. **Token Safety**: Is token ko sirf apne local `.env` file me rakhein. Agar kabhi token leak ho jaye, toh **apne Facebook account ka Password change kar lijiye** — password badalte hi Meta saare purane tokens ko instant block kar deta hai.

### ❌ KYA NA KAREIN (DON'Ts):
1. **App Name me Restricted Words mat daalein**: Naam me `Facebook`, `Instagram`, `Meta`, `FB`, ya `Insta` likhne par Meta error dekar aage nahi badhne deta.
2. **Deprecated Permissions Add Mat Karein**: `pages_read_user_content` ya `pages_manage_engagement` tick na karein, warna *"Invalid Scopes"* ka error aayega.
3. **Get Page Access Token par click mat karein**: Hamesha **"Get User Access Token"** chunein, kyunki User Access Token se aapke **saare Facebook Pages ek saath** access ho jaate hain.

---

## 🛠️ Step-by-Step Complete Setup

### Step 1: Meta Developer Account Register Karein
1. Browser me open kijiye: **[developers.facebook.com](https://developers.facebook.com/)**
2. Apne Facebook account se Login kijiye.
3. Top-right me **"Get Started"** ya **"My Apps"** par click kijiye.
4. Agar onboarding screen aaye, toh role me **"Developer"** ya **"Owner/founder"** select karke **Complete Registration** kar lijiye.

---

### Step 2: Naya Meta App Create Karein
1. **[developers.facebook.com/apps](https://developers.facebook.com/apps/)** par jaiye aur green button **"Create App"** dabaiye.
2. **App details**:
   - **App name**: `OmniPost Auto` (ya koi bhi generic naam bina "Facebook/Instagram" ke).
   - **App contact email**: Apna email check kijiye aur **Next** dabaiye.
3. **Add use cases**:
   - Left menu me **"Content management"** par click kijiye.
   - Yeh do use cases tick kijiye:
     - ✅ **`Manage messaging & content on Instagram`**
     - ✅ **`Manage everything on your Page`**
   - Click **Next**.
4. **Business Portfolio**:
   - Select kijiye: 👉 **"I don't want to connect a business portfolio yet."**
   - Click **Next**.
5. **Requirements & Overview**:
   - Overview screen par niche jakar **"Create app"** (ya Submit) par click kijiye aur apna Facebook password enter karke confirm kijiye.

---

### Step 3: Use Cases Me Permissions "Add" Karein (Most Important New Update!)
*Meta ke naye UI me permissions pehle App ke andar Add karni padti hain tabhi woh Graph API Explorer me dikhti hain!*

1. App create hone ke baad aap **App Dashboard** par honge.
2. Screen par **"App customization and requirements"** ke niche dekhiye:
   - Click kijiye: 👉 **`Customize the Manage everything on your Page use case`**
   - Niche scroll karke **`pages_manage_posts`** aur **`pages_read_engagement`** ke aage **`+ Add`** button par click kar dijiye.
3. Ab left side ke dropdown se switch kijiye: 👉 **`Manage messaging & content on Instagram`**
   - Wahan **`instagram_content_publish`** aur **`instagram_basic`** ke aage **`+ Add`** button par click kar dijiye.

---

### Step 4: Graph API Explorer Se Master Token Generate Karein
1. Top navigation bar me **"Tools"** par click karke select kijiye: **"Graph API Explorer"** (ya open kijiye: [developers.facebook.com/tools/explorer](https://developers.facebook.com/tools/explorer/)).
2. Right side panel me:
   - **Meta App**: `OmniPost` (selected hona chahiye).
   - **User or Page**: Dropdown kholkar select kijiye: 👉 **"Get User Access Token"**.
3. **Permissions Section**:
   - `Permissions` list me sirf yeh permissions honi chahiye:
     - `pages_show_list`
     - `pages_manage_posts`
     - `instagram_basic` (agar Instagram linked hai)
     - `instagram_content_publish` (agar Instagram linked hai)
   - *(Note: Agar list me `pages_read_user_content` ya `business_management` jaisa kuch ho aur error aaye, toh unke aage cross `x` daba kar hata dein).*
4. Click kijiye: 👉 **"Generate Access Token"** (Blue button).
5. **Facebook Authorization Popup Aayega**:
   - Choose: **"Opt in to all current and future Pages"** (isse aapke saare Facebook Pages auto-select ho jayenge).
   - Instagram accounts agar linked hain toh unhe bhi select karke **Continue / Save** kijiye.
6. Popup close hote hi **`Access Token`** box me aapka **Master Token** aa jayega! Is token ko copy kar lijiye.

---

### Step 5: Token ko OmniPost `.env` Me Daalein
Apne project folder me **`.env`** file open kijiye aur Line 43 par apna token paste kar dijiye:

```env
# Meta Developer App ID (developers.facebook.com se)
META_APP_ID=1183543830770876

# Line 43: Master User Access Token
META_USER_ACCESS_TOKEN=EAAQ0bUWb...paste_your_token_here
```
File ko **Save (Ctrl + S)** kijiye.

---

### Step 6: Test & Verify In OmniPost Dashboard
1. PowerShell me app start kijiye:
   ```powershell
   .\venv\Scripts\python.exe run.py
   ```
2. Browser me open kijiye: **[http://127.0.0.1:8000](http://127.0.0.1:8000)**
3. Top-right me **"Manage Accounts"** par click kijiye aur **"Sync Meta (FB Pages & IGs)"** dabaiye.
4. Aapke saare Facebook Pages (aur linked Instagram accounts) screen par automatically list ho jayenge!
