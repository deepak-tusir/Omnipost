"""
OmniPost - AI Assistant Engine (Module 01)
Generates high-converting, platform-tailored Titles, Descriptions, Tags & Hashtags
using Google Gemini API, OpenAI API, and Smart Fallback Generation.
"""
import os
import json
import re
import httpx
from typing import Dict, List, Any, Optional

from backend.settings_manager import get_current_settings
from backend.database import save_ai_generation, log_ai_usage


class AIAssistant:
    def __init__(self):
        pass

    def get_api_credentials(self) -> Dict[str, str]:
        settings = get_current_settings()
        gemini_key = os.getenv("GEMINI_API_KEY") or settings.get("GEMINI_API_KEY") or ""
        openai_key = os.getenv("OPENAI_API_KEY") or settings.get("OPENAI_API_KEY") or ""
        return {
            "gemini_api_key": gemini_key.strip(),
            "openai_api_key": openai_key.strip()
        }

    def generate_social_content(
        self,
        topic: str,
        platform: str = "all",
        tone: str = "viral",
        language: str = "hinglish",
        num_suggestions: int = 4,
        user_id: str = ""
    ) -> Dict[str, Any]:
        """
        Main entrypoint to generate social media content tailored for YouTube Shorts,
        Facebook Reels, and Instagram Reels.
        """
        creds = self.get_api_credentials()
        topic_clean = topic.strip()
        if not topic_clean:
            raise ValueError("Please provide a video topic or context.")

        results = None
        model_used = "smart-viral-engine"
        tokens_est = 0

        # 1. Try Gemini API if key is available
        if creds["gemini_api_key"]:
            try:
                results, model_used, tokens_est = self._generate_with_gemini(
                    api_key=creds["gemini_api_key"],
                    topic=topic_clean,
                    platform=platform,
                    tone=tone,
                    language=language,
                    num_suggestions=num_suggestions
                )
            except Exception as ge:
                print(f"[AIAssistant] Gemini API error: {ge}, falling back to OpenAI/heuristic...")

        # 2. Try OpenAI API if Gemini failed or no key, but OpenAI key exists
        if not results and creds["openai_api_key"]:
            try:
                results, model_used, tokens_est = self._generate_with_openai(
                    api_key=creds["openai_api_key"],
                    topic=topic_clean,
                    platform=platform,
                    tone=tone,
                    language=language,
                    num_suggestions=num_suggestions
                )
            except Exception as oe:
                print(f"[AIAssistant] OpenAI API error: {oe}, falling back to heuristic...")

        # 3. Built-in Smart Viral Engine (Guaranteed zero-failure offline fallback)
        if not results:
            results, model_used, tokens_est = self._generate_with_viral_heuristics(
                topic=topic_clean,
                platform=platform,
                tone=tone,
                language=language,
                num_suggestions=num_suggestions
            )

        # Persist to SQLite Database
        saved_record = save_ai_generation(
            topic=topic_clean,
            platform=platform,
            tone=tone,
            language=language,
            results=results,
            user_id=user_id
        )
        log_ai_usage(
            generation_id=saved_record["id"],
            model=model_used,
            tokens_used=tokens_est,
            user_id=user_id
        )

        return {
            "id": saved_record["id"],
            "model": model_used,
            "topic": topic_clean,
            "platform": platform,
            "tone": tone,
            "language": language,
            "data": results
        }

    def _build_prompt(self, topic: str, platform: str, tone: str, language: str, num_suggestions: int) -> str:
        return f"""You are OmniPost's expert AI Social Media Copywriter specializing in viral short-form content (YouTube Shorts, Facebook Reels, and Instagram Reels).

Analyze this video topic: "{topic}"
Target Platform: {platform.upper()}
Tone: {tone.capitalize()} (Options: Viral, Casual, Educational, Professional)
Language: {language.capitalize()} (Options: Hinglish [Hindi written in Latin script], Hindi, English)
Number of Title suggestions required: {num_suggestions}

Rules:
1. Titles: Create {num_suggestions} catchy, high-CTR short-form video titles. Each title MUST end with '#Shorts'. Keep them concise under 80 characters.
2. Descriptions:
   - "general": A solid hook, key takeaway, engagement question, and call to action.
   - "youtube": Tailored for YouTube Shorts with hook, detailed breakdown, and subscribe CTA.
   - "facebook": Tailored for Facebook Reel audience with relatable tone, emoji hooks, and page follow CTA.
   - "instagram": Tailored for Instagram Reel audience with short punchy caption, save/share CTA.
3. Tags & Keywords:
   - "youtube": Array of 5-8 pure alphanumeric keywords (NO '#' hashtags, NO commas, NO special characters).
   - "facebook": Array of 5-8 relevant hashtags starting with '#' (e.g. #reels, #viral).
   - "instagram": Array of 5-8 trending hashtags starting with '#' (e.g. #explore, #reels).

Return strictly JSON matching this structure:
{{
  "titles": ["Title 1 #Shorts", "Title 2 #Shorts", ...],
  "descriptions": {{
    "general": "...",
    "youtube": "...",
    "facebook": "...",
    "instagram": "..."
  }},
  "tags": {{
    "youtube": ["keyword1", "keyword2", "keyword3"],
    "facebook": ["#tag1", "#tag2", "#tag3"],
    "instagram": ["#tag1", "#tag2", "#tag3"]
  }}
}}"""

    def _generate_with_gemini(
        self,
        api_key: str,
        topic: str,
        platform: str,
        tone: str,
        language: str,
        num_suggestions: int
    ) -> tuple[Dict[str, Any], str, int]:
        prompt = self._build_prompt(topic, platform, tone, language, num_suggestions)
        models = ["gemini-1.5-flash", "gemini-2.0-flash", "gemini-1.5-pro"]
        
        last_err = None
        for model in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "temperature": 0.7
                }
            }
            try:
                with httpx.Client(timeout=20.0) as client:
                    resp = client.post(url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    candidates = data.get("candidates", [])
                    if candidates:
                        raw_text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                        parsed = json.loads(raw_text)
                        tokens_est = data.get("usageMetadata", {}).get("totalTokenCount", 400)
                        return parsed, model, tokens_est
                else:
                    last_err = f"HTTP {resp.status_code}: {resp.text}"
            except Exception as e:
                last_err = str(e)
        raise RuntimeError(f"All Gemini models failed: {last_err}")

    def _generate_with_openai(
        self,
        api_key: str,
        topic: str,
        platform: str,
        tone: str,
        language: str,
        num_suggestions: int
    ) -> tuple[Dict[str, Any], str, int]:
        prompt = self._build_prompt(topic, platform, tone, language, num_suggestions)
        url = "https://api.openai.com/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": "gpt-4o-mini",
            "messages": [
                {"role": "system", "content": "You are a professional social media content generator. Output only valid JSON."},
                {"role": "user", "content": prompt}
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.7
        }
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(url, headers=headers, json=payload)
        if resp.status_code == 200:
            data = resp.json()
            raw_content = data["choices"][0]["message"]["content"]
            parsed = json.loads(raw_content)
            tokens = data.get("usage", {}).get("total_tokens", 350)
            return parsed, "gpt-4o-mini", tokens
        raise RuntimeError(f"OpenAI error {resp.status_code}: {resp.text}")

    def _generate_with_viral_heuristics(
        self,
        topic: str,
        platform: str,
        tone: str,
        language: str,
        num_suggestions: int
    ) -> tuple[Dict[str, Any], str, int]:
        """
        Smart offline heuristic template generator.
        Produces highly realistic, click-worthy titles and tailored descriptions
        in English, Hindi, or Hinglish.
        """
        raw_words = re.findall(r"\w+", topic)
        clean_words = [w.lower() for w in raw_words if len(w) > 2]
        yt_keywords = clean_words[:6] or ["shorts", "viral", "video", "trending"]
        fb_tags = [f"#{w}" for w in yt_keywords[:5]] + ["#reels", "#viral"]
        ig_tags = [f"#{w}" for w in yt_keywords[:5]] + ["#explorepage", "#reelsinstagram"]

        topic_cap = topic.strip().capitalize()

        if language == "hinglish":
            titles = [
                f"{topic_cap}: Ye Galti Mat Karna! 😱 #Shorts",
                f"99% Log Ye Nahi Jante: {topic_cap} 🔥 #Shorts",
                f"{topic_cap} Ka Sabse Asan Tarika 🚀 #Shorts",
                f"Top Secret Tips for {topic_cap} 🤯 #Shorts",
                f"{topic_cap} Explained in 30 Seconds! ⚡ #Shorts"
            ][:num_suggestions]

            desc_general = (
                f"{topic_cap} ke baare me sabse important jaankari!\n\n"
                f"Agar video pasand aaye toh like and share zaroor karein.\n\n"
                f"Comment me batayein aapka favorite part kaun sa tha!"
            )
            desc_yt = (
                f"{topic_cap} - Full breakdown in 30 seconds!\n\n"
                f"🔔 Daily smart shorts dekhne ke liye channel ko Subscribe zaroor karein!\n\n"
                f"#Shorts #{' #'.join(yt_keywords[:4])}"
            )
            desc_fb = (
                f"{topic_cap} 🔥\n\n"
                f"Doston ke sath share karein aur aisi aur videos ke liye page ko Follow karna na bhulein!\n\n"
                f"{' '.join(fb_tags)}"
            )
            desc_ig = (
                f"Save this reel for later! 📌\n\n"
                f"{topic_cap}\n\n"
                f"Drop a ❤️ if you found this helpful!\n\n"
                f"{' '.join(ig_tags)}"
            )

        elif language == "hindi":
            titles = [
                f"{topic_cap}: यह गलती कभी मत करना! 😱 #Shorts",
                f"99% लोग यह नहीं जानते: {topic_cap} 🔥 #Shorts",
                f"{topic_cap} का सबसे आसान तरीका 🚀 #Shorts",
                f"{topic_cap} के गुप्त रहस्य! 🤯 #Shorts"
            ][:num_suggestions]

            desc_general = (
                f"{topic_cap} के बारे में संपूर्ण जानकारी!\n\n"
                f"अगर आपको वीडियो पसंद आई हो तो लाइक और शेयर जरूर करें।\n\n"
                f"कमेंट में अपनी राय बताएं!"
            )
            desc_yt = (
                f"{topic_cap} - सिर्फ 30 सेकंड में पूरी जानकारी!\n\n"
                f"🔔 ऐसे ही ज्ञानवर्धक वीडियोज़ के लिए चैनल को अभी सब्सक्राइब करें!\n\n"
                f"#Shorts"
            )
            desc_fb = (
                f"{topic_cap} 🔥\n\n"
                f"अपने दोस्तों के साथ शेयर करें और पेज को फॉलो करना न भूलें!\n\n"
                f"{' '.join(fb_tags)}"
            )
            desc_ig = (
                f"इसे बाद में देखने के लिए सेव करें! 📌\n\n"
                f"{topic_cap}\n\n"
                f"{' '.join(ig_tags)}"
            )
        else: # english
            titles = [
                f"{topic_cap}: Stop Doing This Wrong! 😱 #Shorts",
                f"99% of People Don't Know This About {topic_cap} 🔥 #Shorts",
                f"The Smartest Way to Do {topic_cap} 🚀 #Shorts",
                f"Top 3 Secrets About {topic_cap} 🤯 #Shorts",
                f"{topic_cap} Explained in Under 30 Seconds! ⚡ #Shorts"
            ][:num_suggestions]

            desc_general = (
                f"Here is everything you need to know about {topic_cap}!\n\n"
                f"Make sure to like and save this video for future reference.\n\n"
                f"What do you think? Let me know in the comments below!"
            )
            desc_yt = (
                f"{topic_cap} - Fast & engaging breakdown in 30 seconds!\n\n"
                f"🔔 Subscribe for daily high-value short-form content!\n\n"
                f"#Shorts #{' #'.join(yt_keywords[:4])}"
            )
            desc_fb = (
                f"{topic_cap} 🔥\n\n"
                f"Share this with someone who needs to see this! Follow our page for more.\n\n"
                f"{' '.join(fb_tags)}"
            )
            desc_ig = (
                f"Save this reel before you forget! 📌\n\n"
                f"{topic_cap}\n\n"
                f"Tag a friend in the comments below! 👇\n\n"
                f"{' '.join(ig_tags)}"
            )

        parsed = {
            "titles": titles,
            "descriptions": {
                "general": desc_general,
                "youtube": desc_yt,
                "facebook": desc_fb,
                "instagram": desc_ig
            },
            "tags": {
                "youtube": yt_keywords,
                "facebook": fb_tags,
                "instagram": ig_tags
            }
        }
        return parsed, "smart-viral-engine", 150
