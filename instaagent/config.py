"""Configuration management for InstaAgent."""

import os
import yaml
from dataclasses import dataclass, field, asdict
from typing import Optional
from pathlib import Path

CONFIG_DIR = os.path.expanduser("~/.instaagent")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.yaml")

_DEFAULT_COMMENTED_YAML = """\
# InstaAgent Configuration
# Edit this file or set environment variables (ANTHROPIC_API_KEY, OPENAI_API_KEY)

ai:
  provider: anthropic          # 'anthropic' or 'openai'
  anthropic_api_key: ""        # Get from https://console.anthropic.com
  openai_api_key: ""           # Get from https://platform.openai.com (needed for Whisper)
  model: claude-opus-4-6       # Claude model to use for analysis
  whisper_model: whisper-1     # OpenAI Whisper model for video transcription

paths:
  downloads: ~/.instaagent/downloads   # Where downloaded media is stored
  db: ~/.instaagent/instaagent.db      # SQLite database path

web:
  host: 127.0.0.1   # Dashboard host (127.0.0.1 = local only)
  port: 5757        # Dashboard port — http://localhost:5757

folders:
  ai_tools_auto_install: false  # Automatically act on AI tool posts (true = install, false = ask first)

notifications:
  enabled: true  # Show macOS notifications on download/processing completion

processing:
  max_retries: 3                    # Number of times to retry failed downloads
  download_timeout: 60              # Seconds before a download attempt times out
  category_confidence_threshold: 0.5  # Minimum AI confidence to accept a category
"""


@dataclass
class Config:
    # AI settings
    ai_provider: str = "anthropic"          # 'anthropic' or 'openai'
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    model: str = "claude-opus-4-6"
    whisper_model: str = "whisper-1"

    # Paths
    downloads_path: str = os.path.join(CONFIG_DIR, "downloads")
    db_path: str = os.path.join(CONFIG_DIR, "instaagent.db")

    # Web dashboard
    web_port: int = 5757
    web_host: str = "127.0.0.1"

    # Folder agent settings
    ai_tools_auto_install: bool = False     # ask-first by default

    # Notifications
    notifications_enabled: bool = True

    # Output / clipboard
    output_mode: str = "copy_and_save"   # "copy_and_save" | "copy_only" | "save_only"

    # Processing
    max_retries: int = 3
    download_timeout: int = 60
    category_confidence_threshold: float = 0.5


def load_config() -> Config:
    """Load config from ~/.instaagent/config.yaml, creating defaults if not found."""
    # Ensure the config directory exists
    os.makedirs(CONFIG_DIR, exist_ok=True)

    # Create default config file if it does not exist
    if not os.path.exists(CONFIG_FILE):
        create_default_config()

    with open(CONFIG_FILE, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}

    cfg = Config()

    # --- ai section ---
    ai = raw.get("ai", {}) or {}
    if "provider" in ai:
        cfg.ai_provider = str(ai["provider"])
    if "anthropic_api_key" in ai:
        cfg.anthropic_api_key = str(ai["anthropic_api_key"])
    if "openai_api_key" in ai:
        cfg.openai_api_key = str(ai["openai_api_key"])
    if "model" in ai:
        cfg.model = str(ai["model"])
    if "whisper_model" in ai:
        cfg.whisper_model = str(ai["whisper_model"])

    # --- paths section ---
    paths = raw.get("paths", {}) or {}
    if "downloads" in paths:
        cfg.downloads_path = os.path.expanduser(str(paths["downloads"]))
    if "db" in paths:
        cfg.db_path = os.path.expanduser(str(paths["db"]))

    # --- web section ---
    web = raw.get("web", {}) or {}
    if "port" in web:
        cfg.web_port = int(web["port"])
    if "host" in web:
        cfg.web_host = str(web["host"])

    # --- folders section ---
    folders = raw.get("folders", {}) or {}
    if "ai_tools_auto_install" in folders:
        cfg.ai_tools_auto_install = bool(folders["ai_tools_auto_install"])

    # --- notifications section ---
    notifications = raw.get("notifications", {}) or {}
    if "enabled" in notifications:
        cfg.notifications_enabled = bool(notifications["enabled"])

    # --- output section ---
    output = raw.get("output", {}) or {}
    if "mode" in output:
        cfg.output_mode = str(output["mode"])

    # --- processing section ---
    processing = raw.get("processing", {}) or {}
    if "max_retries" in processing:
        cfg.max_retries = int(processing["max_retries"])
    if "download_timeout" in processing:
        cfg.download_timeout = int(processing["download_timeout"])
    if "category_confidence_threshold" in processing:
        cfg.category_confidence_threshold = float(
            processing["category_confidence_threshold"]
        )

    # Ensure derived directories exist
    os.makedirs(cfg.downloads_path, exist_ok=True)

    return cfg


def save_config(config: Config) -> None:
    """Save Config instance to ~/.instaagent/config.yaml."""
    os.makedirs(CONFIG_DIR, exist_ok=True)

    data = {
        "ai": {
            "provider": config.ai_provider,
            "anthropic_api_key": config.anthropic_api_key,
            "openai_api_key": config.openai_api_key,
            "model": config.model,
            "whisper_model": config.whisper_model,
        },
        "paths": {
            "downloads": config.downloads_path,
            "db": config.db_path,
        },
        "web": {
            "host": config.web_host,
            "port": config.web_port,
        },
        "folders": {
            "ai_tools_auto_install": config.ai_tools_auto_install,
        },
        "notifications": {
            "enabled": config.notifications_enabled,
        },
        "output": {
            "mode": config.output_mode,
        },
        "processing": {
            "max_retries": config.max_retries,
            "download_timeout": config.download_timeout,
            "category_confidence_threshold": config.category_confidence_threshold,
        },
    }

    with open(CONFIG_FILE, "w", encoding="utf-8") as fh:
        yaml.dump(data, fh, default_flow_style=False, allow_unicode=True, sort_keys=False)


def create_default_config() -> None:
    """Create default config.yaml with comments explaining each field."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as fh:
        fh.write(_DEFAULT_COMMENTED_YAML)


def get_env_config() -> Config:
    """Load config, preferring environment variables over file config.

    ANTHROPIC_API_KEY and OPENAI_API_KEY environment variables override the
    values stored in the config file.
    """
    cfg = load_config()

    anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
    if anthropic_key:
        cfg.anthropic_api_key = anthropic_key

    openai_key = os.environ.get("OPENAI_API_KEY")
    if openai_key:
        cfg.openai_api_key = openai_key

    # Allow overriding provider via env var as well
    ai_provider = os.environ.get("INSTAAGENT_AI_PROVIDER")
    if ai_provider:
        cfg.ai_provider = ai_provider

    return cfg
