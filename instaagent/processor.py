"""Processor: runs AI analysis on downloaded Instagram content and returns ProcessedData."""

import asyncio
import base64
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Optional
import anthropic
import openai
from rich.console import Console
from instaagent.config import Config

console = Console()

# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

async def process_content(content_data: dict, config: Config) -> dict:
    """Orchestrate AI analysis of *content_data* and return a ProcessedData dict.

    Pipeline:
    1. Transcribe audio with Whisper (video only).
    2. Collect image paths — either direct images or sampled video frames.
    3. Dispatch to the configured AI provider (Claude or GPT-4V).
    4. Merge results and return ProcessedData.
    """
    processed = _get_default_processed_data()
    notes: list[str] = []

    content_type: str = content_data.get("type", "text")
    media_paths: list[str] = content_data.get("media_paths") or []

    # --- 1. Audio transcription (videos only) ---
    transcript: str = ""
    if content_type in ("video",):
        video_files = [
            p for p in media_paths
            if Path(p).suffix.lower() in {".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v"}
        ]
        if video_files:
            if config.openai_api_key:
                try:
                    transcript = await _transcribe_audio(video_files[0], config)
                except Exception as exc:
                    notes.append(f"Transcription failed: {exc}")
                    console.print(f"[yellow]Transcription failed:[/yellow] {exc}")
            else:
                notes.append("No OpenAI API key — audio transcription skipped.")

    # --- 2. Collect images for vision analysis ---
    image_paths: list[str] = []
    image_exts = {".jpg", ".jpeg", ".png", ".webp", ".gif"}

    if content_type == "video":
        # Try to extract frames from the first video file
        video_files = [
            p for p in media_paths
            if Path(p).suffix.lower() in {".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v"}
        ]
        if video_files:
            frames = await _sample_video_frames(video_files[0], num_frames=3)
            image_paths = frames
        # If frame extraction failed, fall back to thumbnail
        if not image_paths and content_data.get("thumbnail_path"):
            thumbnail = content_data["thumbnail_path"]
            if os.path.isfile(thumbnail):
                image_paths = [thumbnail]
    else:
        # Images / carousel: use all image media files, capped at 3
        for p in media_paths:
            if Path(p).suffix.lower() in image_exts and os.path.isfile(p):
                image_paths.append(p)
                if len(image_paths) >= 3:
                    break
        # Also include thumbnail if we have room
        if len(image_paths) < 3 and content_data.get("thumbnail_path"):
            thumbnail = content_data["thumbnail_path"]
            if os.path.isfile(thumbnail) and thumbnail not in image_paths:
                image_paths.append(thumbnail)

    # --- 3. AI analysis ---
    try:
        if config.ai_provider == "openai":
            ai_result = await _analyze_with_openai(
                content_data, transcript, image_paths, config
            )
        else:
            ai_result = await _analyze_with_claude(
                content_data, transcript, image_paths, config
            )
    except Exception as exc:
        notes.append(f"AI analysis failed: {exc}")
        console.print(f"[red]AI analysis failed:[/red] {exc}")
        ai_result = {}

    # --- 4. Merge AI result into defaults ---
    processed.update({k: v for k, v in ai_result.items() if v is not None and v != ""})
    processed["raw_transcript"] = transcript
    processed["processing_notes"] = "; ".join(notes) if notes else ""

    # Ensure list fields are actually lists
    for list_field in ("topics", "key_points", "action_items", "urls_found"):
        if not isinstance(processed.get(list_field), list):
            processed[list_field] = []

    # Ensure entities is a dict with the expected sub-keys
    entities = processed.get("entities")
    if not isinstance(entities, dict):
        processed["entities"] = {
            "people": [], "places": [], "products": [], "organizations": []
        }
    else:
        for sub in ("people", "places", "products", "organizations"):
            if not isinstance(entities.get(sub), list):
                entities[sub] = []

    # Clamp confidence
    try:
        processed["category_confidence"] = max(
            0.0, min(1.0, float(processed.get("category_confidence", 0.0)))
        )
    except (TypeError, ValueError):
        processed["category_confidence"] = 0.0

    return processed


# ---------------------------------------------------------------------------
# Audio transcription
# ---------------------------------------------------------------------------

async def _transcribe_audio(video_path: str, config: Config) -> str:
    """Transcribe *video_path* audio using the OpenAI Whisper API.

    Limitations handled:
    - Files > 25 MB: raises an informative RuntimeError that is caught upstream.
    - Missing API key: returns '' immediately.
    - Any API error: logs and returns ''.
    """
    if not config.openai_api_key:
        return ""

    file_size = os.path.getsize(video_path)
    max_bytes = 25 * 1024 * 1024  # 25 MB
    if file_size > max_bytes:
        raise RuntimeError(
            f"Video file too large for Whisper ({file_size / 1_048_576:.1f} MB > 25 MB limit)"
        )

    loop = asyncio.get_event_loop()

    def _do_transcribe() -> str:
        client = openai.OpenAI(api_key=config.openai_api_key)
        with open(video_path, "rb") as audio_file:
            response = client.audio.transcriptions.create(
                model=config.whisper_model,
                file=audio_file,
                response_format="text",
            )
        # response is a plain string when response_format='text'
        return response if isinstance(response, str) else getattr(response, "text", "")

    transcript = await loop.run_in_executor(None, _do_transcribe)
    console.print(
        f"[green]Transcription complete[/green] ({len(transcript)} chars)"
    )
    return transcript


# ---------------------------------------------------------------------------
# Claude analysis
# ---------------------------------------------------------------------------

async def _analyze_with_claude(
    content_data: dict,
    transcript: str,
    image_paths: list[str],
    config: Config,
) -> dict:
    """Call the Anthropic Claude API with text + up to 3 images.

    Returns a parsed ProcessedData-shaped dict (may be partial on failure).
    """
    if not config.anthropic_api_key:
        raise RuntimeError("anthropic_api_key is not set in config.")

    prompt_text = _build_analysis_prompt(content_data, transcript)

    # Build message content list
    content_parts: list[dict] = []

    # Attach images first (Claude handles interleaved text+images well)
    for img_path in image_paths[:3]:
        try:
            b64_data, media_type = await _encode_image_base64(img_path)
            content_parts.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": b64_data,
                },
            })
        except Exception as exc:
            console.print(f"[yellow]Could not encode image {img_path}:[/yellow] {exc}")

    content_parts.append({"type": "text", "text": prompt_text})

    loop = asyncio.get_event_loop()

    def _call_claude() -> str:
        client = anthropic.Anthropic(api_key=config.anthropic_api_key)
        message = client.messages.create(
            model=config.model,
            max_tokens=2048,
            system=(
                "You are analyzing Instagram content to extract structured information. "
                "Always respond with valid JSON only — no markdown, no prose outside the JSON object."
            ),
            messages=[{"role": "user", "content": content_parts}],
        )
        return message.content[0].text if message.content else ""

    raw_response = await loop.run_in_executor(None, _call_claude)
    console.print("[green]Claude analysis complete.[/green]")
    return _parse_ai_response(raw_response)


# ---------------------------------------------------------------------------
# OpenAI GPT-4V analysis
# ---------------------------------------------------------------------------

async def _analyze_with_openai(
    content_data: dict,
    transcript: str,
    image_paths: list[str],
    config: Config,
) -> dict:
    """Call the OpenAI GPT-4V API with text + up to 3 images.

    Returns a parsed ProcessedData-shaped dict (may be partial on failure).
    """
    if not config.openai_api_key:
        raise RuntimeError("openai_api_key is not set in config.")

    prompt_text = _build_analysis_prompt(content_data, transcript)

    # Build message content list in OpenAI format
    content_parts: list[dict] = [{"type": "text", "text": prompt_text}]

    for img_path in image_paths[:3]:
        try:
            b64_data, media_type = await _encode_image_base64(img_path)
            content_parts.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:{media_type};base64,{b64_data}",
                    "detail": "auto",
                },
            })
        except Exception as exc:
            console.print(f"[yellow]Could not encode image {img_path}:[/yellow] {exc}")

    loop = asyncio.get_event_loop()

    def _call_openai() -> str:
        client = openai.OpenAI(api_key=config.openai_api_key)
        response = client.chat.completions.create(
            model="gpt-4o",
            max_tokens=2048,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are analyzing Instagram content to extract structured information. "
                        "Always respond with valid JSON only — no markdown, no prose outside the JSON object."
                    ),
                },
                {"role": "user", "content": content_parts},
            ],
        )
        choice = response.choices[0] if response.choices else None
        return choice.message.content if choice and choice.message else ""

    raw_response = await loop.run_in_executor(None, _call_openai)
    console.print("[green]OpenAI GPT-4V analysis complete.[/green]")
    return _parse_ai_response(raw_response)


# ---------------------------------------------------------------------------
# Image encoding
# ---------------------------------------------------------------------------

async def _encode_image_base64(image_path: str) -> tuple[str, str]:
    """Read *image_path* and return (base64_string, media_type).

    Media type is inferred from the file extension; falls back to 'image/jpeg'.
    """
    ext_to_mime: dict[str, str] = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".gif": "image/gif",
        ".webp": "image/webp",
    }
    suffix = Path(image_path).suffix.lower()
    media_type = ext_to_mime.get(suffix, "image/jpeg")

    loop = asyncio.get_event_loop()

    def _read_file() -> bytes:
        with open(image_path, "rb") as fh:
            return fh.read()

    raw_bytes = await loop.run_in_executor(None, _read_file)
    b64_data = base64.standard_b64encode(raw_bytes).decode("utf-8")
    return b64_data, media_type


# ---------------------------------------------------------------------------
# Video frame extraction
# ---------------------------------------------------------------------------

async def _sample_video_frames(video_path: str, num_frames: int = 3) -> list[str]:
    """Extract *num_frames* representative frames from *video_path*.

    Strategy:
    1. Try ffmpeg via subprocess (most reliable).
    2. Fall back to returning an empty list if ffmpeg is unavailable.

    Returns a list of absolute paths to temporary JPEG files.  The caller is
    responsible for cleaning them up when no longer needed.
    """
    frame_paths: list[str] = []

    # --- ffmpeg strategy ---
    try:
        # Probe duration first
        probe_cmd = [
            "ffprobe", "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            video_path,
        ]
        loop = asyncio.get_event_loop()

        def _run_probe() -> float:
            result = subprocess.run(
                probe_cmd,
                capture_output=True,
                text=True,
                timeout=15,
            )
            if result.returncode != 0:
                return 0.0
            probe_info = json.loads(result.stdout or "{}")
            duration_str = (probe_info.get("format") or {}).get("duration", "0")
            return float(duration_str)

        duration = await loop.run_in_executor(None, _run_probe)
        if duration <= 0:
            duration = 30.0  # fallback assumption

        # Sample evenly across the video
        interval = duration / (num_frames + 1)
        tmp_dir = tempfile.mkdtemp(prefix="instaagent_frames_")

        for i in range(1, num_frames + 1):
            seek_time = interval * i
            out_path = os.path.join(tmp_dir, f"frame_{i:03d}.jpg")
            extract_cmd = [
                "ffmpeg", "-ss", str(seek_time),
                "-i", video_path,
                "-frames:v", "1",
                "-q:v", "2",       # high quality JPEG
                "-y",              # overwrite without prompt
                out_path,
            ]

            def _run_extract(cmd=extract_cmd, path=out_path) -> Optional[str]:
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    timeout=30,
                )
                if result.returncode == 0 and os.path.isfile(path):
                    return path
                return None

            extracted = await loop.run_in_executor(None, _run_extract)
            if extracted:
                frame_paths.append(extracted)

        if frame_paths:
            return frame_paths

    except FileNotFoundError:
        # ffmpeg not installed
        console.print("[dim]ffmpeg not found — skipping video frame extraction.[/dim]")
    except subprocess.TimeoutExpired:
        console.print("[yellow]ffmpeg timed out during frame extraction.[/yellow]")
    except Exception as exc:
        console.print(f"[yellow]Frame extraction failed:[/yellow] {exc}")

    return frame_paths


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

def _build_analysis_prompt(content_data: dict, transcript: str) -> str:
    """Construct the user-turn text prompt for the AI model.

    Packs in all available textual signals: caption, hashtags, username,
    content type, and Whisper transcript.  Instructs the model to return
    a specific JSON schema.
    """
    lines: list[str] = [
        "Analyze the following Instagram content and return a JSON object.",
        "",
        f"Content type: {content_data.get('type', 'unknown')}",
        f"Username: {content_data.get('username') or 'unknown'}",
    ]

    caption = content_data.get("caption") or ""
    if caption:
        lines += ["", "=== Caption ===", caption]

    hashtags = content_data.get("hashtags") or []
    if hashtags:
        lines += ["", f"Hashtags: {' '.join('#' + h for h in hashtags)}"]

    title = content_data.get("title") or ""
    if title and title != caption:
        lines += ["", f"Title: {title}"]

    if transcript:
        lines += ["", "=== Audio Transcript ===", transcript]

    lines += [
        "",
        "=== Required JSON output schema ===",
        "Return ONLY a valid JSON object with these exact keys:",
        '{',
        '  "title": "short descriptive title for this content",',
        '  "description": "detailed paragraph describing the content",',
        '  "summary": "1-2 sentence summary",',
        '  "topics": ["topic1", "topic2"],',
        '  "entities": {',
        '    "people": [],',
        '    "places": [],',
        '    "products": [],',
        '    "organizations": []',
        '  },',
        '  "sentiment": "positive|neutral|negative",',
        '  "category": "ai_tools|wishlist|quotes|food|travel|custom",',
        '  "category_confidence": 0.85,',
        '  "extracted_text": "any text visible in images or video frames",',
        '  "key_points": ["point1", "point2"],',
        '  "action_items": ["item1"],',
        '  "urls_found": ["https://..."],',
        '  "language": "en"',
        '}',
        "",
        "Rules:",
        "- category must be one of: ai_tools, wishlist, quotes, food, travel, custom",
        "- category_confidence must be a float between 0.0 and 1.0",
        "- sentiment must be exactly one of: positive, neutral, negative",
        "- All list values must be arrays, even if empty",
        "- Do not include any text outside the JSON object",
    ]

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------

def _parse_ai_response(response_text: str) -> dict:
    """Parse a JSON object from the AI's response text.

    Handles:
    - Clean JSON
    - JSON wrapped in markdown code fences (```json ... ``` or ``` ... ```)
    - Leading/trailing whitespace
    - Partial / malformed JSON (returns defaults on complete failure)
    """
    if not response_text:
        return _get_default_processed_data()

    text = response_text.strip()

    # Strip markdown code fences if present
    fence_pattern = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
    fence_match = fence_pattern.search(text)
    if fence_match:
        text = fence_match.group(1).strip()

    # Attempt direct parse
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return _normalise_ai_dict(parsed)
    except json.JSONDecodeError:
        pass

    # Try to locate the first { ... } block
    brace_match = re.search(r"\{[\s\S]*\}", text)
    if brace_match:
        try:
            parsed = json.loads(brace_match.group(0))
            if isinstance(parsed, dict):
                return _normalise_ai_dict(parsed)
        except json.JSONDecodeError:
            pass

    console.print("[yellow]Could not parse AI JSON response; using defaults.[/yellow]")
    return _get_default_processed_data()


def _normalise_ai_dict(raw: dict) -> dict:
    """Map AI JSON keys to ProcessedData keys and coerce types."""
    defaults = _get_default_processed_data()

    # The AI returns 'category' and 'category_confidence'; map to our schema
    result = defaults.copy()
    result["title"] = str(raw.get("title") or "")
    result["description"] = str(raw.get("description") or "")
    result["summary"] = str(raw.get("summary") or "")
    result["topics"] = _to_str_list(raw.get("topics"))
    result["entities"] = _to_entities(raw.get("entities"))
    result["sentiment"] = str(raw.get("sentiment") or "neutral")
    result["category_hint"] = str(raw.get("category") or "custom")
    try:
        result["category_confidence"] = float(raw.get("category_confidence", 0.0))
    except (TypeError, ValueError):
        result["category_confidence"] = 0.0
    result["extracted_text"] = str(raw.get("extracted_text") or "")
    result["key_points"] = _to_str_list(raw.get("key_points"))
    result["action_items"] = _to_str_list(raw.get("action_items"))
    result["urls_found"] = _to_str_list(raw.get("urls_found"))
    result["language"] = str(raw.get("language") or "en")
    return result


def _to_str_list(value) -> list[str]:
    """Coerce *value* to a list of strings."""
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str) and value:
        return [value]
    return []


def _to_entities(value) -> dict:
    """Coerce *value* to the canonical entities sub-dict."""
    base: dict = {"people": [], "places": [], "products": [], "organizations": []}
    if not isinstance(value, dict):
        return base
    for key in base:
        raw_list = value.get(key)
        if isinstance(raw_list, list):
            base[key] = [str(item) for item in raw_list]
    return base


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

def _get_default_processed_data() -> dict:
    """Return a ProcessedData dict with safe empty/zero defaults for every field."""
    return {
        "title": "",
        "description": "",
        "summary": "",
        "topics": [],
        "entities": {
            "people": [],
            "places": [],
            "products": [],
            "organizations": [],
        },
        "sentiment": "neutral",
        "category_hint": "custom",
        "category_confidence": 0.0,
        "raw_transcript": "",
        "extracted_text": "",
        "key_points": [],
        "action_items": [],
        "urls_found": [],
        "language": "en",
        "processing_notes": "",
    }
