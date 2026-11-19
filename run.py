"""
OmniPost - Launcher Script
"""
import sys
import shutil
from pathlib import Path
import subprocess

BASE_DIR = Path(__file__).resolve().parent

# Auto-relaunch inside virtual environment if user ran system python
venv_python = BASE_DIR / "venv" / "Scripts" / "python.exe"
if venv_python.exists() and Path(sys.executable).resolve() != venv_python.resolve():
    try:
        script_file = str(Path(__file__).resolve())
        res = subprocess.run([str(venv_python), script_file] + sys.argv[1:])
        sys.exit(res.returncode)
    except KeyboardInterrupt:
        sys.exit(0)

ENV_FILE = BASE_DIR / ".env"
ENV_EXAMPLE = BASE_DIR / ".env.example"

def check_environment():
    if not ENV_FILE.exists() and ENV_EXAMPLE.exists():
        print("[OmniPost] .env not found. Creating from .env.example...")
        shutil.copy(ENV_EXAMPLE, ENV_FILE)
        print("[OmniPost] Created default .env file. Please edit it with your API credentials!")

    # Check FFmpeg
    try:
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        print("[OmniPost] ✓ FFmpeg detected.")
    except Exception:
        print("[OmniPost] ⚠️ WARNING: 'ffmpeg' was not found in your system PATH.")
        print("           Aspect ratio & duration auto-validation will be limited.")

if __name__ == "__main__":
    check_environment()
    
    import uvicorn
    from backend.config import APP_HOST, APP_PORT, CREATOR_HANDLE, get_platform_statuses

    statuses = get_platform_statuses()
    print("=" * 60)
    print(f"  OmniPost - Cross-Platform Social Media Auto-Poster")
    print(f"  Creator Handle: {CREATOR_HANDLE}")
    print("=" * 60)
    print(f"  • YouTube Shorts:      {statuses['youtube']['status']}")
    print(f"  • Instagram Reels:     {statuses['instagram']['status']}")
    print(f"  • Facebook Page Reels: {statuses['facebook']['status']}")
    print("-" * 60)
    print(f"  Web Dashboard running at: http://{APP_HOST}:{APP_PORT}")
    print("=" * 60)

    uvicorn.run(
        "app:app",
        host=APP_HOST,
        port=APP_PORT,
        reload=True,
        reload_dirs=[str(BASE_DIR / "backend"), str(BASE_DIR / "web")],
        reload_excludes=["*.mp4", "*.mov", "uploads/*", "config/*", "tokens/*"]
    )
