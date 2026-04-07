"""Fetcher: downloads Instagram content via yt-dlp and returns a ContentData dict."""

import asyncio
import os
import re
import json
import aiofiles
import aiohttp
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional
import yt_dlp
from rich.console import Console
from instaagent.config import Config

console = Console()

# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

async def fetch_instagram_content(url: str, config: Config) -> dict:
    """Download Instagram content and return a fully-populated ContentData dict.

    Handles Reels/Videos, Images, Carousels, and text-only posts.

    Raises:
        ValueError: if *url* is not a recognisable Instagram URL.
        RuntimeError: if the download fails after all retries.
    """
    if not validate_instagram_url(url):
        raise ValueError(f"Not a valid Instagram URL: {url!r}")

    downloads_root = os.path.expanduser(config.downloads_path)
    os.makedirs(downloads_root, exist_ok=True)

    last_error: Optional[Exception] = None
    for attempt in range(1, config.max_retries + 1):
        try:
            console.print(
                f"[cyan]Fetching[/cyan] {url} (attempt {attempt}/{config.max_retries})"
            )
            info = await _download_with_ytdlp(url, downloads_root, config)
            content_data = _build_content_data(url, info, downloads_root)
            return content_data
        except RuntimeError as exc:
            last_error = exc
            console.print(f"[yellow]Attempt {attempt} failed:[/yellow] {exc}")
            if attempt < config.max_retries:
                await asyncio.sleep(2 ** attempt)  # exponential back-off

    raise RuntimeError(
        f"Download failed after {config.max_retries} attempts for {url}. "
        f"Last error: {last_error}"
    )


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def validate_instagram_url(url: str) -> bool:
    """Return True if *url* looks like a valid Instagram content URL.

    Accepted path patterns: /p/, /reel/, /tv/, /stories/.
    """
    pattern = re.compile(
        r"https?://(www\.)?instagram\.com"
        r"(/[^/]+)?/(p|reel|tv|stories)/[A-Za-z0-9_\-]+",
        re.IGNORECASE,
    )
    return bool(pattern.search(url))


def _extract_hashtags(text: str) -> list[str]:
    """Return a list of hashtag words found in *text*, without the # prefix."""
    if not text:
        return []
    return [tag.lstrip("#") for tag in re.findall(r"#\w+", text)]


def _sanitize_filename(name: str) -> str:
    """Strip or replace characters that are unsafe in file/directory names."""
    # Replace any non-alphanumeric, non-underscore, non-hyphen character with _
    safe = re.sub(r"[^\w\-]", "_", name)
    # Collapse multiple consecutive underscores
    safe = re.sub(r"_+", "_", safe)
    return safe.strip("_")[:64]  # keep it reasonably short


# ---------------------------------------------------------------------------
# yt-dlp download
# ---------------------------------------------------------------------------

async def _download_with_ytdlp(url: str, downloads_root: str, config: Config) -> dict:
    """Use the yt-dlp Python API to download *url*.

    Creates a per-post subdirectory inside *downloads_root* and places all
    downloaded files (video/images, thumbnail, info JSON) there.

    Returns the yt-dlp info dict, augmented with a ``_download_dir`` key that
    points to the subdirectory used.

    On private/login-required posts the DownloadError is caught and a minimal
    info dict is returned so the caller can still surface any caption text that
    yt-dlp managed to extract during the metadata phase.
    """
    # --- First pass: extract metadata without downloading -----------------
    meta_opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": False,
        "skip_download": True,
        "socket_timeout": config.download_timeout,
    }

    loop = asyncio.get_event_loop()

    try:
        info_meta: dict = await loop.run_in_executor(
            None, _run_ytdlp_extract, url, meta_opts
        )
    except yt_dlp.utils.DownloadError as exc:
        # Could not even extract metadata (private / deleted post).
        console.print(f"[yellow]yt-dlp metadata extraction failed:[/yellow] {exc}")
        info_meta = {}
    except Exception as exc:
        console.print(f"[yellow]Unexpected error during metadata extraction:[/yellow] {exc}")
        info_meta = {}

    # Build a download directory name from uploader + video id
    video_id = (info_meta.get("id") or "unknown")
    uploader = (info_meta.get("uploader") or info_meta.get("channel") or "unknown")
    dir_name = _sanitize_filename(f"{uploader}_{video_id}")
    download_dir = os.path.join(downloads_root, dir_name)
    os.makedirs(download_dir, exist_ok=True)

    # --- Second pass: actually download -----------------------------------
    dl_opts: dict = {
        "outtmpl": os.path.join(download_dir, "%(id)s.%(ext)s"),
        "writeinfojson": True,
        "writethumbnail": True,
        "quiet": True,
        "no_warnings": True,
        "extract_flat": False,
        "socket_timeout": config.download_timeout,
        "progress_hooks": [_make_progress_hook(video_id)],
        # Prefer mp4 for videos; fall back to best available
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        # Merge audio+video into mp4 container when possible
        "merge_output_format": "mp4",
    }

    try:
        info_full: dict = await loop.run_in_executor(
            None, _run_ytdlp_download, url, dl_opts
        )
    except yt_dlp.utils.DownloadError as exc:
        console.print(f"[yellow]yt-dlp download failed:[/yellow] {exc}")
        # Return whatever metadata we have so caller can surface the caption
        info_meta["_download_dir"] = download_dir
        return info_meta
    except Exception as exc:
        raise RuntimeError(f"yt-dlp raised an unexpected error: {exc}") from exc

    info_full["_download_dir"] = download_dir
    return info_full


def _run_ytdlp_extract(url: str, opts: dict) -> dict:
    """Synchronous helper: run yt-dlp extraction in the calling thread."""
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    return info or {}


def _run_ytdlp_download(url: str, opts: dict) -> dict:
    """Synchronous helper: run yt-dlp download in the calling thread."""
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    return info or {}


def _make_progress_hook(video_id: str):
    """Return a yt-dlp progress hook that prints download progress."""

    def hook(d: dict) -> None:
        status = d.get("status", "")
        if status == "downloading":
            percent = d.get("_percent_str", "?%").strip()
            speed = d.get("_speed_str", "").strip()
            console.print(
                f"[dim]  [{video_id}] {percent} {speed}[/dim]",
                end="\r",
            )
        elif status == "finished":
            console.print(f"[green]  [{video_id}] Download complete.[/green]")

    return hook


# ---------------------------------------------------------------------------
# Direct image download (fallback)
# ---------------------------------------------------------------------------

async def _download_image_direct(url: str, save_path: str) -> str:
    """Download an image from *url* using aiohttp and save it to *save_path*.

    Returns *save_path* on success.  Raises RuntimeError on HTTP or I/O errors.
    """
    async with aiohttp.ClientSession() as session:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as response:
            if response.status != 200:
                raise RuntimeError(
                    f"HTTP {response.status} when downloading image from {url}"
                )
            data = await response.read()

    async with aiofiles.open(save_path, "wb") as fh:
        await fh.write(data)

    return save_path


# ---------------------------------------------------------------------------
# Type / file detection helpers
# ---------------------------------------------------------------------------

def _determine_content_type(info_dict: dict) -> str:
    """Infer content type from a yt-dlp info dict.

    Returns one of: 'video', 'image', 'carousel', 'text'.

    Heuristics applied in order:
    1. Presence of 'entries' key (playlist / carousel) → 'carousel'
    2. Any format with vcodec not 'none' → 'video'
    3. File extension is a common image type → 'image'
    4. Fallback → 'text'
    """
    if not info_dict:
        return "text"

    # Carousel / multi-item playlist
    if info_dict.get("entries") or info_dict.get("_type") == "playlist":
        return "carousel"

    # Check formats for a video stream
    formats: list = info_dict.get("formats") or []
    for fmt in formats:
        vcodec = fmt.get("vcodec", "none")
        if vcodec and vcodec != "none":
            return "video"

    # Top-level vcodec (single-format posts)
    top_vcodec = info_dict.get("vcodec", "none")
    if top_vcodec and top_vcodec != "none":
        return "video"

    # Extension-based image detection
    image_exts = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".heic"}
    ext = (info_dict.get("ext") or "").lower()
    if f".{ext}" in image_exts:
        return "image"

    filename = info_dict.get("_filename") or ""
    if any(filename.lower().endswith(e) for e in image_exts):
        return "image"

    # Check requested_downloads
    for dl in info_dict.get("requested_downloads") or []:
        dl_filename = dl.get("filename") or dl.get("_filename") or ""
        if any(dl_filename.lower().endswith(e) for e in image_exts):
            return "image"
        dl_vcodec = dl.get("vcodec", "none")
        if dl_vcodec and dl_vcodec != "none":
            return "video"

    return "text"


def _find_downloaded_files(download_dir: str, video_id: str) -> list[str]:
    """Return absolute paths of all files in *download_dir* whose stem starts
    with *video_id*, excluding info JSON files and thumbnail-only files."""
    result: list[str] = []
    skip_suffixes = {".json", ".part"}
    try:
        for entry in Path(download_dir).iterdir():
            if not entry.is_file():
                continue
            if entry.suffix.lower() in skip_suffixes:
                continue
            # Accept files that begin with video_id
            if entry.stem.startswith(video_id):
                result.append(str(entry.resolve()))
    except FileNotFoundError:
        pass
    return sorted(result)


def _find_thumbnail(download_dir: str, video_id: str) -> Optional[str]:
    """Return the path of the thumbnail for *video_id*, or None."""
    image_exts = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
    try:
        for entry in Path(download_dir).iterdir():
            if not entry.is_file():
                continue
            if entry.suffix.lower() not in image_exts:
                continue
            if entry.stem.startswith(video_id):
                return str(entry.resolve())
    except FileNotFoundError:
        pass
    return None


def _find_media_files(download_dir: str, video_id: str) -> list[str]:
    """Return media files (video + images) for *video_id*, excluding thumbnails
    that appear to be yt-dlp-written thumbnail files (named ``*.(jpg|webp)``
    when a companion ``.mp4`` also exists)."""
    all_files = _find_downloaded_files(download_dir, video_id)
    video_exts = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v"}
    image_exts = {".jpg", ".jpeg", ".png", ".webp", ".gif"}

    has_video = any(Path(f).suffix.lower() in video_exts for f in all_files)

    media: list[str] = []
    for f in all_files:
        suffix = Path(f).suffix.lower()
        if suffix in video_exts:
            media.append(f)
        elif suffix in image_exts and not has_video:
            # Only include standalone images when there is no video file
            media.append(f)

    return media if media else all_files


# ---------------------------------------------------------------------------
# ContentData assembly
# ---------------------------------------------------------------------------

def _build_content_data(original_url: str, info: dict, downloads_root: str) -> dict:
    """Assemble and return a ContentData dict from yt-dlp *info*."""
    download_dir: str = info.get("_download_dir", downloads_root)
    video_id: str = info.get("id") or "unknown"

    # --- Caption / description ---
    description: str = info.get("description") or ""
    title: str = info.get("title") or (description.split("\n")[0] if description else "")

    # --- Hashtags ---
    hashtags: list[str] = info.get("tags") or []
    if not hashtags:
        hashtags = _extract_hashtags(description)
    # yt-dlp may return Tag objects; coerce to strings
    hashtags = [str(h).lstrip("#") for h in hashtags]

    # --- Username ---
    username: str = (
        info.get("uploader")
        or info.get("uploader_id")
        or info.get("channel")
        or ""
    )

    # --- Timestamp ---
    ts_raw = info.get("timestamp")
    if ts_raw:
        try:
            ts_str = datetime.fromtimestamp(int(ts_raw), tz=timezone.utc).isoformat()
        except (ValueError, OSError):
            ts_str = ""
    else:
        ts_str = ""

    # --- Counts ---
    likes: Optional[int] = info.get("like_count")
    views: Optional[int] = info.get("view_count")

    # --- Content type ---
    content_type: str = _determine_content_type(info)

    # --- Media paths ---
    media_paths: list[str] = []
    if content_type == "carousel":
        # yt-dlp downloads each entry separately; collect all
        for entry in info.get("entries") or []:
            entry_id = entry.get("id") or video_id
            media_paths.extend(_find_media_files(download_dir, entry_id))
        if not media_paths:
            # Fallback: scan download dir for anything related
            media_paths = _find_media_files(download_dir, video_id)
    else:
        # For single video/image, check requested_downloads first
        req_downloads = info.get("requested_downloads") or []
        if req_downloads:
            for dl in req_downloads:
                filename = dl.get("filename") or dl.get("_filename") or ""
                if filename and os.path.isfile(filename):
                    media_paths.append(os.path.abspath(filename))
        if not media_paths:
            media_paths = _find_media_files(download_dir, video_id)

    # --- Thumbnail ---
    thumbnail_path: Optional[str] = _find_thumbnail(download_dir, video_id)
    # If media_paths contains only an image and no separate thumbnail, use that
    if not thumbnail_path and content_type == "image" and media_paths:
        thumbnail_path = media_paths[0]

    return {
        "url": original_url,
        "type": content_type,
        "media_paths": media_paths,
        "thumbnail_path": thumbnail_path,
        "caption": description,
        "hashtags": hashtags,
        "username": username,
        "timestamp": ts_str,
        "likes": likes,
        "views": views,
        "title": title,
    }
