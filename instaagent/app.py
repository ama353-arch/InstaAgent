"""
InstaAgent - macOS Menu Bar App
Paste an Instagram URL, get AI-powered content organization.
"""
import asyncio
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from typing import Optional

import rumps
from rich.console import Console

from instaagent.config import Config, load_config
from instaagent.database import Database

console = Console()

# ---------------------------------------------------------------------------
# Folder metadata: canonical set shared across the module
# ---------------------------------------------------------------------------

_FOLDERS: dict[str, tuple[str, str]] = {
    "ai_tools": ("🤖", "AI Tools"),
    "wishlist":  ("🛒", "Wishlist"),
    "quotes":    ("💬", "Quotes"),
    "food":      ("🍽️", "Food"),
    "travel":    ("✈️", "Travel"),
    "custom":    ("📦", "Custom"),
}

_FOLDER_BY_NUMBER = {
    "1": "ai_tools",
    "2": "wishlist",
    "3": "quotes",
    "4": "food",
    "5": "travel",
    "6": "custom",
}


# ---------------------------------------------------------------------------
# Background processing thread
# ---------------------------------------------------------------------------

class ProcessingThread(threading.Thread):
    """Background thread that drives the async processing pipeline."""

    def __init__(self, url: str, app: "InstaAgentApp") -> None:
        super().__init__(daemon=True, name=f"process-{url[:30]}")
        self.url = url
        self.app = app

    def run(self) -> None:
        """Create a fresh event loop and run the async pipeline to completion."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self.app._process_url_async(self.url))
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                pass
            loop.close()


# ---------------------------------------------------------------------------
# Menu bar application
# ---------------------------------------------------------------------------

class InstaAgentApp(rumps.App):
    """
    macOS menu bar application for InstaAgent.

    Menu structure:
    🤖  [title]
    ─────────────────
    📋  Paste Instagram URL
    ─────────────────
    📊  Open Dashboard
    📈  Stats  (submenu)
    ─────────────────
    ⚙️  Settings  (submenu)
       AI: Anthropic ✓ / AI: OpenAI
       Auto-install AI Tools: OFF / ON
       ──────
       Web Dashboard: Running ✓ (:5757) / Starting… / Error
    ─────────────────
    🕐  Recent Items  (submenu, last 5)
    ─────────────────
    ❓  About
    🚪  Quit
    """

    # ------------------------------------------------------------------
    # Construction / setup
    # ------------------------------------------------------------------

    def __init__(self) -> None:
        super().__init__(
            name="InstaAgent",
            title="🤖",
            quit_button=None,   # custom Quit entry so we control placement
        )
        self.config: Config = load_config()
        self.db: Database = Database(self.config.db_path)

        self._processing: bool = False
        self._dashboard_thread: Optional[threading.Thread] = None
        self._dashboard_running: bool = False

        # Built during _setup_menu; declared here for type-checker clarity
        self._anthropic_item: rumps.MenuItem = None   # type: ignore[assignment]
        self._openai_item: rumps.MenuItem = None       # type: ignore[assignment]
        self._auto_install_item: rumps.MenuItem = None # type: ignore[assignment]
        self._dashboard_status_item: rumps.MenuItem = None  # type: ignore[assignment]
        self._recent_menu: rumps.MenuItem = None       # type: ignore[assignment]
        self._stats_total_item: rumps.MenuItem = None  # type: ignore[assignment]

        self._setup_menu()
        self._start_dashboard()
        self._update_recent_items()

    def _setup_menu(self) -> None:
        """Build the full menu structure and bind it to self.menu."""

        # --- Top action ---
        paste_item = rumps.MenuItem(
            "📋 Paste Instagram URL", callback=self.paste_url
        )

        # --- Dashboard ---
        dashboard_item = rumps.MenuItem(
            "📊 Open Dashboard", callback=self.open_dashboard
        )

        # --- Stats submenu ---
        stats_menu = rumps.MenuItem("📈 Stats")
        stats = self._safe_get_stats()
        self._stats_total_item = rumps.MenuItem(
            f"Total saved: {stats.get('total', 0)}"
        )
        by_folder = stats.get("by_folder", {})
        folder_breakdown_items = self._build_folder_breakdown_items(by_folder)
        stats_menu.update(
            [self._stats_total_item, None]
            + folder_breakdown_items
            + [None, rumps.MenuItem("Refresh stats", callback=self.refresh_stats)]
        )

        # --- Settings submenu ---
        settings_menu = rumps.MenuItem("⚙️ Settings")

        provider = self.config.ai_provider
        self._anthropic_item = rumps.MenuItem(
            f"AI: Anthropic{'  ✓' if provider == 'anthropic' else ''}",
            callback=self.switch_to_anthropic,
        )
        self._openai_item = rumps.MenuItem(
            f"AI: OpenAI{'  ✓' if provider == 'openai' else ''}",
            callback=self.switch_to_openai,
        )
        auto_status = "ON" if self.config.ai_tools_auto_install else "OFF"
        self._auto_install_item = rumps.MenuItem(
            f"Auto-install AI Tools: {auto_status}",
            callback=self.toggle_auto_install,
        )
        self._dashboard_status_item = rumps.MenuItem(
            "Web Dashboard: Starting…"
        )

        settings_menu.update(
            [
                self._anthropic_item,
                self._openai_item,
                None,
                self._auto_install_item,
                None,
                self._dashboard_status_item,
            ]
        )

        # --- Recent items submenu (populated later) ---
        self._recent_menu = rumps.MenuItem("🕐 Recent Items")

        # --- About / Quit ---
        about_item = rumps.MenuItem("❓ About", callback=self.show_about)
        quit_item = rumps.MenuItem("🚪 Quit", callback=rumps.quit_application)

        self.menu = [
            paste_item,
            None,
            dashboard_item,
            stats_menu,
            None,
            settings_menu,
            None,
            self._recent_menu,
            None,
            about_item,
            quit_item,
        ]

    # ------------------------------------------------------------------
    # Dashboard
    # ------------------------------------------------------------------

    def _start_dashboard(self) -> None:
        """Start the Flask dashboard in a background daemon thread."""

        def _run() -> None:
            try:
                from instaagent.web.dashboard import run_dashboard  # noqa: PLC0415

                self._dashboard_running = True
                self._dashboard_status_item.title = (
                    f"Web Dashboard: Running ✓  (:{self.config.web_port})"
                )
                run_dashboard(self.config, self.db)   # blocking
            except Exception as exc:
                self._dashboard_running = False
                self._dashboard_status_item.title = "Web Dashboard: Error ✗"
                console.print(f"[red]Dashboard error: {exc}[/red]")

        self._dashboard_thread = threading.Thread(
            target=_run, daemon=True, name="dashboard"
        )
        self._dashboard_thread.start()

    # ------------------------------------------------------------------
    # Recent-items submenu
    # ------------------------------------------------------------------

    def _update_recent_items(self) -> None:
        """Rebuild the Recent Items submenu with the five most recently saved items."""
        try:
            stats = self._safe_get_stats()
            recent = stats.get("recent", [])

            items: list[rumps.MenuItem] = []
            if recent:
                for item in recent[:5]:
                    raw_title = item.get("title") or "Untitled"
                    title = raw_title[:42]
                    if len(raw_title) > 42:
                        title += "…"

                    folder = item.get("folder", "custom")
                    icon = _FOLDERS.get(folder, ("📦", ""))[0]
                    label = f"{icon} {title}"
                    item_id = item.get("id")

                    items.append(
                        rumps.MenuItem(label, callback=self._make_item_callback(item_id))
                    )
            else:
                items.append(rumps.MenuItem("No items yet"))

            self._recent_menu.update(items)

        except Exception as exc:
            console.print(f"[yellow]Could not update recent items: {exc}[/yellow]")

    def _make_item_callback(self, item_id: Optional[int]):
        """Return a closure that opens the dashboard detail page for *item_id*."""
        def _cb(sender: rumps.MenuItem) -> None:
            url = (
                f"http://{self.config.web_host}:{self.config.web_port}"
                f"/item/{item_id}"
            )
            webbrowser.open(url)

        return _cb

    # ------------------------------------------------------------------
    # Stats helpers
    # ------------------------------------------------------------------

    def _safe_get_stats(self) -> dict:
        """Return db stats, or a safe empty dict on any error."""
        try:
            return self.db.get_stats()
        except Exception as exc:
            console.print(f"[yellow]Stats error: {exc}[/yellow]")
            return {"total": 0, "by_folder": {}, "recent": [], "total_tags": 0}

    def _build_folder_breakdown_items(self, by_folder: dict) -> list:
        """Build one MenuItem per folder, showing its item count."""
        items = []
        for folder_name, (icon, display) in _FOLDERS.items():
            count = by_folder.get(folder_name, 0)
            items.append(rumps.MenuItem(f"  {icon} {display}: {count}"))
        return items

    def _refresh_stats_submenu(self) -> None:
        """Update the total-saved label in the Stats submenu."""
        try:
            stats = self._safe_get_stats()
            self._stats_total_item.title = f"Total saved: {stats.get('total', 0)}"
        except Exception:
            pass

    # ------------------------------------------------------------------
    # URL paste & processing pipeline
    # ------------------------------------------------------------------

    @rumps.clicked("📋 Paste Instagram URL")
    def paste_url(self, sender: rumps.MenuItem) -> None:
        """Show the URL input dialog and kick off background processing."""
        if self._processing:
            rumps.alert(
                title="Already Processing",
                message="Please wait for the current item to finish.",
            )
            return

        clipboard = self._read_clipboard()

        window = rumps.Window(
            message="Enter an Instagram URL to process:",
            title="InstaAgent — Paste URL",
            default_text=clipboard if "instagram.com" in clipboard else "",
            ok="Process",
            cancel="Cancel",
            dimensions=(420, 28),
        )
        response = window.run()

        if response.clicked != 1:   # cancelled or dismissed
            return

        url = response.text.strip()
        if not url:
            return

        if not self._is_instagram_url(url):
            rumps.alert(
                title="Invalid URL",
                message=(
                    f"'{url}' doesn't look like an Instagram URL.\n\n"
                    "Please enter a URL containing instagram.com"
                ),
            )
            return

        if self.db.item_exists(url):
            rumps.alert(
                title="Already Saved",
                message="This Instagram post is already in your collection.",
            )
            return

        self._processing = True
        ProcessingThread(url, self).start()

    async def _process_url_async(self, url: str) -> None:
        """
        Full async processing pipeline (runs in ProcessingThread's event loop).

        Stages:
          1. Fetch      – download content metadata & media
          2. Process    – AI description / summary / tags
          3. Categorize – assign folder + confidence score
          4. Confirm    – ask user if confidence is low
          5. Persist    – write to database
          6. Agent      – folder-specific enrichment
          7. Notify     – macOS notification on success
        """
        from instaagent.fetcher import fetch_instagram_content     # noqa: PLC0415
        from instaagent.processor import process_content           # noqa: PLC0415
        from instaagent.categorizer import categorize              # noqa: PLC0415
        from instaagent.agents import get_agent                    # noqa: PLC0415

        start_ts = time.monotonic()

        try:
            # ── 1. Fetch ────────────────────────────────────────────
            self.title = "⏳"
            console.print(f"[blue]Fetching: {url}[/blue]")
            content_data: dict = await fetch_instagram_content(url, self.config)

            if not isinstance(content_data, dict):
                raise TypeError(
                    f"fetch_instagram_content returned {type(content_data).__name__}, expected dict"
                )

            # ── 2. Process ──────────────────────────────────────────
            self.title = "🔍"
            console.print("[blue]Analyzing content…[/blue]")
            processed_data: dict = await process_content(content_data, self.config)

            if not isinstance(processed_data, dict):
                raise TypeError(
                    f"process_content returned {type(processed_data).__name__}, expected dict"
                )

            # ── 3. Categorize ───────────────────────────────────────
            self.title = "🗂️"
            folder, confidence = categorize(processed_data, content_data)
            folder = str(folder).strip() or "custom"
            confidence = float(confidence)
            console.print(
                f"[blue]Categorized as: {folder}  ({confidence:.0%})[/blue]"
            )

            # ── 4. Ask user when AI confidence is too low ───────────
            threshold = self.config.category_confidence_threshold
            if confidence < threshold:
                folder = self._ask_user_folder(processed_data, folder, confidence)

            # Ensure the folder is one we know about; fall back to custom
            if folder not in _FOLDERS:
                console.print(
                    f"[yellow]Unknown folder '{folder}', falling back to 'custom'[/yellow]"
                )
                folder = "custom"

            # ── 5. Persist ──────────────────────────────────────────
            title = (
                processed_data.get("title")
                or content_data.get("title")
                or "Untitled"
            )
            item_id: int = self.db.add_item(
                title=str(title).strip(),
                description=str(processed_data.get("description") or ""),
                source_url=url,
                folder=folder,
                username=str(content_data.get("username") or ""),
                media_type=str(content_data.get("type") or "unknown"),
                extracted_data={},
                tags=list(processed_data.get("topics") or []),
                thumbnail_path=content_data.get("thumbnail_path"),
            )
            self.db.log_processing(
                item_id, "categorize", "ok",
                message=f"{folder} @ {confidence:.2f}",
            )

            # ── 6. Folder-specific agent ────────────────────────────
            self.title = "⚙️"
            agent = get_agent(folder, self.config, self.db)
            try:
                extracted_data: dict = await agent.process(
                    item_id, content_data, processed_data
                )
                if extracted_data:
                    self.db.update_item(item_id, extracted_data=extracted_data)
                self.db.log_processing(item_id, "agent", "ok")
            except Exception as agent_exc:
                # Agent failure is non-fatal: log and continue
                console.print(f"[yellow]Agent warning: {agent_exc}[/yellow]")
                self.db.log_processing(
                    item_id, "agent", "warning", message=str(agent_exc)
                )

            # ── 7. Notify ───────────────────────────────────────────
            elapsed = time.monotonic() - start_ts
            folder_display = _FOLDERS.get(folder, ("📦", folder.replace("_", " ").title()))[1]
            short_title = str(processed_data.get("title") or "Item saved successfully")[:80]
            console.print(
                f"[green]Saved item #{item_id} → {folder}  "
                f"({elapsed:.1f}s)[/green]"
            )

            if self.config.notifications_enabled:
                rumps.notification(
                    title="InstaAgent ✅",
                    subtitle=f"Saved to {folder_display}",
                    message=short_title,
                    sound=False,
                )

            # Refresh UI
            self._update_recent_items()
            self._refresh_stats_submenu()

        except ValueError as exc:
            # e.g. duplicate URL race condition (shouldn't normally happen)
            console.print(f"[yellow]Skipped: {exc}[/yellow]")
            if self.config.notifications_enabled:
                rumps.notification(
                    "InstaAgent",
                    "Skipped",
                    str(exc)[:120],
                    sound=False,
                )

        except Exception as exc:
            console.print(f"[red]Error processing URL: {exc}[/red]")
            self._notify_error(exc)

        finally:
            self._processing = False
            self.title = "🤖"

    def _notify_error(self, exc: Exception) -> None:
        """Fire an error notification appropriate to the exception type."""
        if not self.config.notifications_enabled:
            return
        msg = str(exc)
        low = msg.lower()
        if any(k in low for k in ("network", "connection", "timeout", "unreachable")):
            rumps.notification(
                "InstaAgent ❌", "Network Error",
                "Could not connect. Check your internet connection.",
                sound=False,
            )
        elif any(k in low for k in ("api key", "apikey", "unauthorized", "401", "403")):
            rumps.notification(
                "InstaAgent ❌", "API Key Error",
                "Check your API key in ~/.instaagent/config.yaml",
                sound=False,
            )
        elif any(k in low for k in ("rate limit", "429", "quota")):
            rumps.notification(
                "InstaAgent ❌", "Rate Limit",
                "API rate limit hit. Try again in a moment.",
                sound=False,
            )
        elif any(k in low for k in ("private", "not found", "404", "login")):
            rumps.notification(
                "InstaAgent ❌", "Content Unavailable",
                "This post may be private or no longer available.",
                sound=False,
            )
        else:
            rumps.notification(
                "InstaAgent ❌", "Processing Error",
                msg[:120],
                sound=False,
            )

    def _ask_user_folder(
        self, processed_data: dict, suggested_folder: str, confidence: float
    ) -> str:
        """
        Show a dialog asking the user to confirm or override the folder when
        the AI confidence score falls below the configured threshold.

        Accepts: a folder number ("1"–"6"), a folder slug ("ai_tools"), or
        empty input (keeps the suggestion).
        """
        folder_lines = "\n".join(
            f"  {num}: {_FOLDERS[slug][0]} {_FOLDERS[slug][1]}"
            for num, slug in _FOLDER_BY_NUMBER.items()
        )
        summary = str(processed_data.get("summary") or "")[:200]
        suggested_display = (
            f"{_FOLDERS[suggested_folder][0]} {_FOLDERS[suggested_folder][1]}"
            if suggested_folder in _FOLDERS
            else suggested_folder
        )

        msg = (
            f"AI confidence is low ({confidence:.0%}).\n\n"
            f"Suggested folder: {suggested_display}\n\n"
            f"Summary:\n{summary}\n\n"
            f"Enter a number to pick a different folder,\n"
            f"or leave blank to accept the suggestion:\n\n"
            f"{folder_lines}"
        )

        window = rumps.Window(
            message=msg,
            title="InstaAgent — Choose Folder",
            default_text="",
            ok="Save",
            cancel="Use Suggestion",
            dimensions=(320, 28),
        )
        response = window.run()

        # Cancel button → accept AI suggestion
        if response.clicked != 1:
            return suggested_folder

        choice = response.text.strip()
        if not choice:
            return suggested_folder

        # Accept numeric choice
        if choice in _FOLDER_BY_NUMBER:
            return _FOLDER_BY_NUMBER[choice]

        # Accept folder slug typed directly
        if choice in _FOLDERS:
            return choice

        # Accept display name (case-insensitive)
        choice_lower = choice.lower()
        for slug, (_, display) in _FOLDERS.items():
            if display.lower() == choice_lower:
                return slug

        # Unknown input: keep the AI suggestion
        console.print(
            f"[yellow]Unrecognised folder choice '{choice}'; "
            f"keeping '{suggested_folder}'[/yellow]"
        )
        return suggested_folder

    # ------------------------------------------------------------------
    # Menu callbacks
    # ------------------------------------------------------------------

    @rumps.clicked("📊 Open Dashboard")
    def open_dashboard(self, sender: rumps.MenuItem) -> None:
        """Open the web dashboard in the system browser."""
        url = f"http://{self.config.web_host}:{self.config.web_port}"
        webbrowser.open(url)

    def refresh_stats(self, sender: rumps.MenuItem) -> None:
        """Refresh statistics and update the submenu."""
        self._update_recent_items()
        self._refresh_stats_submenu()
        stats = self._safe_get_stats()
        total = stats.get("total", 0)
        if self.config.notifications_enabled:
            rumps.notification(
                "InstaAgent", "Stats Refreshed",
                f"Total: {total} item{'s' if total != 1 else ''}",
                sound=False,
            )

    def switch_to_anthropic(self, sender: rumps.MenuItem) -> None:
        """Set the AI provider to Anthropic and persist the change."""
        from instaagent.config import save_config  # noqa: PLC0415

        self.config.ai_provider = "anthropic"
        save_config(self.config)
        self._anthropic_item.title = "AI: Anthropic  ✓"
        self._openai_item.title = "AI: OpenAI"
        console.print("[green]AI provider set to Anthropic[/green]")

    def switch_to_openai(self, sender: rumps.MenuItem) -> None:
        """Set the AI provider to OpenAI and persist the change."""
        from instaagent.config import save_config  # noqa: PLC0415

        self.config.ai_provider = "openai"
        save_config(self.config)
        self._anthropic_item.title = "AI: Anthropic"
        self._openai_item.title = "AI: OpenAI  ✓"
        console.print("[green]AI provider set to OpenAI[/green]")

    def toggle_auto_install(self, sender: rumps.MenuItem) -> None:
        """Toggle the auto-install behaviour for AI-tool posts."""
        from instaagent.config import save_config  # noqa: PLC0415

        self.config.ai_tools_auto_install = not self.config.ai_tools_auto_install
        save_config(self.config)
        status = "ON" if self.config.ai_tools_auto_install else "OFF"
        self._auto_install_item.title = f"Auto-install AI Tools: {status}"
        console.print(f"[green]Auto-install AI Tools: {status}[/green]")

    def show_about(self, sender: rumps.MenuItem) -> None:
        """Show the About dialog."""
        stats = self._safe_get_stats()
        total = stats.get("total", 0)
        by_folder = stats.get("by_folder", {})

        folder_lines = "\n".join(
            f"  {_FOLDERS[slug][0]} {_FOLDERS[slug][1]}: {by_folder.get(slug, 0)}"
            for slug in _FOLDERS
        )

        rumps.alert(
            title="About InstaAgent",
            message=(
                "InstaAgent  v0.1.0\n\n"
                "Paste an Instagram URL → AI analysis → Smart folders\n\n"
                f"Items saved: {total}\n"
                f"{folder_lines}\n\n"
                f"Web Dashboard: http://localhost:{self.config.web_port}\n"
                "Config: ~/.instaagent/config.yaml\n\n"
                "MIT License — Open Source"
            ),
        )

    # ------------------------------------------------------------------
    # Utility helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _read_clipboard() -> str:
        """Return the current clipboard text, or empty string on any error."""
        try:
            result = subprocess.run(
                ["pbpaste"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            return result.stdout.strip()
        except Exception:
            return ""

    @staticmethod
    def _is_instagram_url(url: str) -> bool:
        """Return True if *url* looks like a valid Instagram post/reel/story URL."""
        url = url.lower()
        if "instagram.com" not in url:
            return False
        # Must start with http(s):// or be a bare domain
        if not (url.startswith("http://") or url.startswith("https://") or url.startswith("instagram.com")):
            return False
        return True


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """Entry point registered in setup.py console_scripts."""
    console.print("[bold green]Starting InstaAgent…[/bold green]")

    try:
        app = InstaAgentApp()
        app.run()
    except KeyboardInterrupt:
        console.print("\n[yellow]InstaAgent stopped.[/yellow]")
    except Exception as exc:
        console.print(f"[bold red]Fatal error: {exc}[/bold red]")
        sys.exit(1)


if __name__ == "__main__":
    main()
