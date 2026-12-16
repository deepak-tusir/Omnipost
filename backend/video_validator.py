import json
import subprocess
from pathlib import Path
from typing import Dict, Any, List


def get_video_metadata(video_path: Path | str) -> Dict[str, Any]:
    """
    Extracts video metadata using ffprobe.
    """
    path_str = str(video_path)
    cmd = [
        "ffprobe",
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        path_str
    ]

    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=20)
        data = json.loads(result.stdout)
        
        # Extract video stream
        video_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
        format_info = data.get("format", {})

        if not video_stream:
            return {"error": "No video stream found in file"}

        width = int(video_stream.get("width", 0))
        height = int(video_stream.get("height", 0))
        duration = float(format_info.get("duration", video_stream.get("duration", 0)))
        codec = video_stream.get("codec_name", "unknown")
        size_bytes = int(format_info.get("size", 0))

        # Check aspect ratio
        is_vertical = height > width if width > 0 else False
        ratio = round(width / height, 4) if height > 0 else 0
        is_9_16 = 0.50 <= ratio <= 0.65  # 9/16 is 0.5625

        return {
            "valid": True,
            "width": width,
            "height": height,
            "duration": round(duration, 2),
            "duration_str": f"{round(duration, 1)}s",
            "codec": codec,
            "size_mb": round(size_bytes / (1024 * 1024), 2),
            "ratio": ratio,
            "is_vertical": is_vertical,
            "is_9_16": is_9_16
        }
    except FileNotFoundError:
        # ffprobe is not installed or not in PATH
        file_size = Path(video_path).stat().st_size if Path(video_path).exists() else 0
        return {
            "valid": True,
            "warning": "ffprobe not found; metadata checks skipped",
            "size_mb": round(file_size / (1024 * 1024), 2),
            "duration": 0,
            "is_vertical": True,
            "is_9_16": True
        }
    except Exception as e:
        return {"error": f"Failed to probe video: {str(e)}"}


def validate_for_short_form(metadata: Dict[str, Any]) -> Dict[str, Any]:
    """
    Validates if video meets requirements for YouTube Shorts, Instagram Reels,
    and Facebook Reels.
    """
    if "error" in metadata:
        return {"valid": False, "errors": [metadata["error"]], "warnings": []}

    errors: List[str] = []
    warnings: List[str] = []

    duration = metadata.get("duration", 0)
    is_vertical = metadata.get("is_vertical", False)
    is_9_16 = metadata.get("is_9_16", False)

    # Duration Checks
    if duration > 90:
        warnings.append(f"Duration is {duration}s. Instagram & Facebook Reels recommend ≤ 90s, YouTube Shorts recommend ≤ 60s.")
    elif duration > 60:
        warnings.append(f"Duration is {duration}s. YouTube Shorts classic format limits to 60s (eligible as short video if ≤ 180s).")

    # Aspect Ratio Checks
    if not is_vertical:
        warnings.append("Video is landscape/horizontal. Vertical 9:16 (1080x1920) is recommended for Shorts and Reels.")
    elif not is_9_16:
        warnings.append(f"Video is vertical but aspect ratio is not 9:16 (ratio={metadata.get('ratio')}).")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "metadata": metadata
    }
