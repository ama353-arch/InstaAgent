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
from typing import Optional

import rumps
from rich.console import Console

from instaagent.config import Config, load_config, save_config
from instaagent.database import Database

console = Console()

# Output mode display labels
_OUTPUT_MODE_LABELS = {
    "copy_and_save": "Copy + Save",
    "copy_only":     "Copy Only",
    "save_only":     "Save Only",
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
       Output Mode  (submenu: Copy + Save ✓ / Copy Only / Save Only)
       ──────
       Web Dashboard: Running ✓ (:5757)
    ─────────────────
    📋  Recent Clips  (submenu, last 10 processed)
    🕐  Recent Items  (submenu, last 5)
    ─────────────────
    ❓  About
    🚪  Quit
    """

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def __init__(self) -> None:
        super().__init__(name="InstaAgent", title="🤖", quit_button=None)
        self.config: Config = load_config()
        self.db: Database = Database(self.config.db_path)

        self._processing: bool = False
        self._dashboard_thread: Optional[threading.Thread] = None
        self._dashboard_running: bool = False

        # Recent clips: list of (label, clipboard_text) for re-copy
        self._recent_clips: list[tuple[str, str]] = []

        # Declared here for type-checker; populated in _setup_menu
        self._anthropic_item: rumps.MenuItem = None       # type: ignore
        self._openai_item: rumps.MenuItem = None           # type: ignore
        self._auto_install_item: rumps.MenuItem = None     # type: ignore
        self._dashboard_status_item: rumps.MenuItem = None # type: ignore
        self._recent_menu: rumps.MenuItem = None           # type: ignore
        self._recent_clips_menu: rumps.MenuItem = None     # type: ignore
        self._stats_total_item: rumps.MenuItem = None      # type: ignore
        self._output_mode_items: dict[str, rumps.MenuItem] = {}

        self._setup_menu()
        self._start_dashboard()
        self._update_recent_items()

    # ------------------------------------------------------------------
    # Menu setup
    # ------------------------------------------------------------------

    def _setup_menu(self) -> None:
        paste_item = rumps.MenuItem("📋 Paste Instagram URL", callback=self.paste_url)
        dashboard_item = rumps.MenuItem("📊 Open Dashboard", callback=self.open_dashboard)

        # Stats submenu
        stats_menu = rumps.MenuItem("📈 Stats")
        stats = self._safe_get_stats()
        self._stats_total_item = rumps.MenuItem(f"Total saved: {stats.get('total', 0)}")
        folder_items = self._build_folder_breakdown_items(stats.get("by_folder", {}))
        stats_menu.update(
            [self._stats_total_item, None]
            + folder_items
            + [None, rumps.MenuItem("Refresh stats", callback=self.refresh_stats)]
        )

        # Settings submenu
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

        # Output mode submenu
        output_mode_menu = rumps.MenuItem("Output Mode")
        current_mode = self.config.output_mode
        for mode_key, mode_label in _OUTPUT_MODE_LABELS.items():
            label = f"{mode_label}{'  ✓' if mode_key == current_mode else ''}"
            item = rumps.MenuItem(label, callback=self._make_output_mode_callback(mode_key))
            self._output_mode_items[mode_key] = item
        output_mode_menu.update(list(self._output_mode_items.values()))

        self._dashboard_status_item = rumps.MenuItem("Web Dashboard: Starting…")

        settings_menu.update([
            self._anthropic_item,
            self._openai_item,
            None,
            self._auto_install_item,
            None,
            output_mode_menu,
            None,
            self._dashboard_status_item,
        ])

        # Recent Clips submenu
        self._recent_clips_menu = rumps.MenuItem("📋 Recent Clips")
        self._recent_clips_menu.update([rumps.MenuItem("No clips yet")])

        # Recent Items submenu
        self._recent_menu = rumps.MenuItem("🕐 Recent Items")

        about_item = rumps.MenuItem("❓ About", callback=self.show_about)
        quit_item  = rumps.MenuItem("🚪 Quit",  callback=rumps.quit_application)

        self.menu = [
            paste_item,
            None,
            dashboard_item,
            stats_menu,
            None,
            settings_menu,
            None,
            self._recent_clips_menu,
            self._recent_menu,
            None,
            about_item,
            quit_item,
        ]

    # ------------------------------------------------------------------
    # Dashboard
    # ------------------------------------------------------------------

    def _start_dashboard(self) -> None:
        def _run() -> None:
            try:
                from instaagent.web.dashboard import run_dashboard  # noqa: PLC0415
                self._dashboard_running = True
                self._dashboard_status_item.title = (
                    f"Web Dashboard: Running ✓  (:{self.config.web_port})"
                )
                run_dashboard(self.config, self.db)
            except Exception as exc:
                self._dashboard_running = False
                self._dashboard_status_item.title = "Web Dashboard: Error ✗"
                console.print(f"[red]Dashboard error: {exc}[/red]")

        self._dashboard_thread = threading.Thread(target=_run, daemon=True, name="dashboard")
        self._dashboard_thread.start()

    # ------------------------------------------------------------------
    # Recent items + clips submenus
    # ------------------------------------------------------------------

    def _update_recent_items(self) -> None:
        try:
            stats = self._safe_get_stats()
            recent = stats.get("recent", [])
            items: list[rumps.MenuItem] = []
            if recent:
                for item in recent[:5]:
                    raw_title = item.get("title") or "Untitled"
                    title = (raw_title[:42] + "…") if len(raw_title) > 42 else raw_title
                    icon = self._agent_icon_for_folder(item.get("folder", "custom"))
                    label = f"{icon} {title}"
                    items.append(
                        rumps.MenuItem(label, callback=self._make_item_callback(item.get("id")))
                    )
            else:
                items.append(rumps.MenuItem("No items yet"))
            self._recent_menu.update(items)
        except Exception as exc:
            console.print(f"[yellow]Could not update recent items: {exc}[/yellow]")

    def _update_recent_clips_menu(self) -> None:
        """Rebuild the Recent Clips submenu from self._recent_clips (last 10)."""
        if not self._recent_clips:
            self._recent_clips_menu.update([rumps.MenuItem("No clips yet")])
            return
        items = []
        for label, clip_text in self._recent_clips[:10]:
            items.append(
                rumps.MenuItem(label, callback=self._make_recopy_callback(clip_text))
            )
        self._recent_clips_menu.update(items)

    def _push_recent_clip(self, label: str, text: str) -> None:
        """Add a clip to the front of self._recent_clips, cap at 10."""
        self._recent_clips.insert(0, (label, text))
        self._recent_clips = self._recent_clips[:10]
        self._update_recent_clips_menu()

    def _make_item_callback(self, item_id: Optional[int]):
        def _cb(sender: rumps.MenuItem) -> None:
            url = f"http://{self.config.web_host}:{self.config.web_port}/item/{item_id}"
            webbrowser.open(url)
        return _cb

    def _make_recopy_callback(self, clip_text: str):
        def _cb(sender: rumps.MenuItem) -> None:
            from instaagent.clipboard_output import copy_to_clipboard  # noqa: PLC0415
            if copy_to_clipboard(clip_text):
                if self.config.notifications_enabled:
                    rumps.notification(
                        "InstaAgent", "Re-copied",
                        clip_text[:80].replace("\n", " "),
                        sound=False,
                    )
        return _cb

    def _make_output_mode_callback(self, mode_key: str):
        def _cb(sender: rumps.MenuItem) -> None:
            self.config.output_mode = mode_key
            save_config(self.config)
            for key, item in self._output_mode_items.items():
                label = _OUTPUT_MODE_LABELS[key]
                item.title = f"{label}{'  ✓' if key == mode_key else ''}"
            console.print(f"[green]Output mode: {mode_key}[/green]")
        return _cb

    # ------------------------------------------------------------------
    # Stats helpers
    # ------------------------------------------------------------------

    def _safe_get_stats(self) -> dict:
        try:
            return self.db.get_stats()
        except Exception as exc:
            console.print(f"[yellow]Stats error: {exc}[/yellow]")
            return {"total": 0, "by_folder": {}, "recent": [], "total_tags": 0}

    def _build_folder_breakdown_items(self, by_folder: dict) -> list:
        items = []
        try:
            for agent_def in self.db.get_agent_definitions():
                slug  = agent_def["name"]
                icon  = agent_def.get("icon_emoji", "📁")
                count = by_folder.get(agent_def["slug"], 0)
                items.append(rumps.MenuItem(f"  {icon} {slug}: {count}"))
        except Exception:
            pass
        return items

    def _refresh_stats_submenu(self) -> None:
        try:
            stats = self._safe_get_stats()
            self._stats_total_item.title = f"Total saved: {stats.get('total', 0)}"
        except Exception:
            pass

    def _agent_icon_for_folder(self, slug: str) -> str:
        """Return the emoji icon for a folder slug from agent_definitions."""
        try:
            agent_def = self.db.get_agent_definition_by_slug(slug)
            if agent_def:
                return agent_def.get("icon_emoji", "📁")
        except Exception:
            pass
        return "📁"

    # ------------------------------------------------------------------
    # URL paste & processing pipeline
    # ------------------------------------------------------------------

    @rumps.clicked("📋 Paste Instagram URL")
    def paste_url(self, sender: rumps.MenuItem) -> None:
        if self._processing:
            rumps.alert(title="Already Processing", message="Please wait for the current item to finish.")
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
        if response.clicked != 1:
            return

        url = response.text.strip()
        if not url:
            return

        if not self._is_instagram_url(url):
            rumps.alert(
                title="Invalid URL",
                message=f"'{url}' doesn't look like an Instagram URL.\nPlease enter a URL containing instagram.com",
            )
            return

        if self.db.item_exists(url):
            rumps.alert(title="Already Saved", message="This Instagram post is already in your collection.")
            return

        self._processing = True
        ProcessingThread(url, self).start()

    async def _process_url_async(self, url: str) -> None:
        """
        Full async processing pipeline.

        Stages:
          1. Fetch      – download content metadata & media
          2. Process    – AI description / summary / tags
          3. Route      – AgentFactory finds the best agent
          4. Confirm    – ask user if confidence is low
          5. Persist    – write to database
          6. Agent      – agent-specific enrichment via factory
          7. Clipboard  – copy formatted output (if mode includes copy)
          8. Notify     – macOS notification on success
        """
        from instaagent.fetcher import fetch_instagram_content   # noqa: PLC0415
        from instaagent.processor import process_content          # noqa: PLC0415
        from instaagent.agent_factory import AgentFactory         # noqa: PLC0415
        from instaagent.clipboard_output import (                 # noqa: PLC0415
            format_for_clipboard, copy_to_clipboard, preview_text,
        )

        start_ts = time.monotonic()

        try:
            # ── 1. Fetch ────────────────────────────────────────────
            self.title = "⏳"
            console.print(f"[blue]Fetching: {url}[/blue]")
            content_data: dict = await fetch_instagram_content(url, self.config)
            if not isinstance(content_data, dict):
                raise TypeError(f"fetch_instagram_content returned {type(content_data).__name__}")

            # ── 2. Process ──────────────────────────────────────────
            self.title = "🔍"
            console.print("[blue]Analyzing content…[/blue]")
            processed_data: dict = await process_content(content_data, self.config)
            if not isinstance(processed_data, dict):
                raise TypeError(f"process_content returned {type(processed_data).__name__}")

            # ── 3. Route via factory ────────────────────────────────
            self.title = "🗂️"
            factory = AgentFactory(self.config, self.db)
            agent_def, confidence = await factory.route(processed_data, content_data)
            console.print(
                f"[blue]Routed to: {agent_def['slug']}  "
                f"({confidence:.0%})[/blue]"
            )

            # ── 4. Ask user when confidence is low ──────────────────
            threshold = self.config.category_confidence_threshold
            if confidence < threshold:
                agent_def = self._ask_user_agent(agent_def, confidence, factory)

            folder = agent_def["slug"]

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
                item_id, "route", "ok",
                message=f"{folder} @ {confidence:.2f}",
            )

            # ── 6. Agent processing via factory ─────────────────────
            self.title = "⚙️"
            try:
                extracted_data: dict = await factory.process_with_agent(
                    agent_def, item_id, content_data, processed_data
                )
                if extracted_data:
                    self.db.update_item(item_id, extracted_data=extracted_data)
                self.db.log_processing(item_id, "agent", "ok")
            except Exception as agent_exc:
                console.print(f"[yellow]Agent warning: {agent_exc}[/yellow]")
                self.db.log_processing(item_id, "agent", "warning", message=str(agent_exc))
                extracted_data = {}

            # ── 7. Clipboard ────────────────────────────────────────
            output_mode = self.config.output_mode
            clip_text   = ""
            if "copy" in output_mode:
                item_row = self.db.get_item(item_id) or {}
                clip_text = format_for_clipboard(agent_def, extracted_data or {}, item_row)
                copied = copy_to_clipboard(clip_text)
                if copied:
                    console.print("[green]Copied to clipboard.[/green]")

            # ── 8. Notify ───────────────────────────────────────────
            elapsed = time.monotonic() - start_ts
            agent_name = agent_def.get("name") or folder.replace("_", " ").title()
            short_title = str(processed_data.get("title") or "Item saved successfully")[:80]

            console.print(f"[green]Saved item #{item_id} → {folder}  ({elapsed:.1f}s)[/green]")

            if self.config.notifications_enabled:
                if clip_text and "copy" in output_mode:
                    preview = preview_text(clip_text)
                    rumps.notification(
                        title="InstaAgent ✅",
                        subtitle="Copied to clipboard — paste anywhere",
                        message=preview or short_title,
                        sound=False,
                    )
                else:
                    rumps.notification(
                        title="InstaAgent ✅",
                        subtitle=f"Saved to {agent_name}",
                        message=short_title,
                        sound=False,
                    )

            # Update recent clips
            if clip_text:
                clip_label = (short_title[:40] + "…") if len(short_title) > 40 else short_title
                icon = agent_def.get("icon_emoji", "📁")
                self._push_recent_clip(f"{icon} {clip_label}", clip_text)

            # Refresh UI
            self._update_recent_items()
            self._refresh_stats_submenu()

        except ValueError as exc:
            console.print(f"[yellow]Skipped: {exc}[/yellow]")
            if self.config.notifications_enabled:
                rumps.notification("InstaAgent", "Skipped", str(exc)[:120], sound=False)

        except Exception as exc:
            console.print(f"[red]Error processing URL: {exc}[/red]")
            self._notify_error(exc)

        finally:
            self._processing = False
            self.title = "🤖"

    def _notify_error(self, exc: Exception) -> None:
        if not self.config.notifications_enabled:
            return
        msg = str(exc)
        low = msg.lower()
        if any(k in low for k in ("network", "connection", "timeout", "unreachable")):
            rumps.notification("InstaAgent ❌", "Network Error",
                               "Could not connect. Check your internet connection.", sound=False)
        elif any(k in low for k in ("api key", "apikey", "unauthorized", "401", "403")):
            rumps.notification("InstaAgent ❌", "API Key Error",
                               "Check your API key in ~/.instaagent/config.yaml", sound=False)
        elif any(k in low for k in ("rate limit", "429", "quota")):
            rumps.notification("InstaAgent ❌", "Rate Limit",
                               "API rate limit hit. Try again in a moment.", sound=False)
        elif any(k in low for k in ("private", "not found", "404", "login")):
            rumps.notification("InstaAgent ❌", "Content Unavailable",
                               "This post may be private or no longer available.", sound=False)
        else:
            rumps.notification("InstaAgent ❌", "Processing Error", msg[:120], sound=False)

    def _ask_user_agent(
        self,
        suggested_def: dict,
        confidence: float,
        factory,
    ) -> dict:
        """Show a dialog letting the user pick an agent when confidence is low."""
        agent_defs = factory.get_all_agents()

        lines = []
        for i, d in enumerate(agent_defs, start=1):
            lines.append(f"  {i}: {d['icon_emoji']} {d['name']}")
        folder_list = "\n".join(lines)

        summary = str(suggested_def.get("description") or "")[:200]
        suggested_label = (
            f"{suggested_def.get('icon_emoji', '📁')} {suggested_def.get('name', suggested_def['slug'])}"
        )

        msg = (
            f"AI confidence is low ({confidence:.0%}).\n\n"
            f"Suggested: {suggested_label}\n\n"
            f"Enter a number to pick a different agent,\n"
            f"or leave blank to accept the suggestion:\n\n"
            f"{folder_list}"
        )

        window = rumps.Window(
            message=msg,
            title="InstaAgent — Choose Agent",
            default_text="",
            ok="Save",
            cancel="Use Suggestion",
            dimensions=(320, 28),
        )
        response = window.run()

        if response.clicked != 1:
            return suggested_def

        choice = response.text.strip()
        if not choice:
            return suggested_def

        # Numeric choice
        if choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(agent_defs):
                return agent_defs[idx]

        # Slug or name typed directly
        choice_lower = choice.lower()
        for d in agent_defs:
            if d["slug"] == choice_lower or d["name"].lower() == choice_lower:
                return d

        console.print(f"[yellow]Unrecognised choice '{choice}'; keeping suggestion[/yellow]")
        return suggested_def

    # ------------------------------------------------------------------
    # Menu callbacks
    # ------------------------------------------------------------------

    @rumps.clicked("📊 Open Dashboard")
    def open_dashboard(self, sender: rumps.MenuItem) -> None:
        webbrowser.open(f"http://{self.config.web_host}:{self.config.web_port}")

    def refresh_stats(self, sender: rumps.MenuItem) -> None:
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
        self.config.ai_provider = "anthropic"
        save_config(self.config)
        self._anthropic_item.title = "AI: Anthropic  ✓"
        self._openai_item.title = "AI: OpenAI"
        console.print("[green]AI provider set to Anthropic[/green]")

    def switch_to_openai(self, sender: rumps.MenuItem) -> None:
        self.config.ai_provider = "openai"
        save_config(self.config)
        self._anthropic_item.title = "AI: Anthropic"
        self._openai_item.title = "AI: OpenAI  ✓"
        console.print("[green]AI provider set to OpenAI[/green]")

    def toggle_auto_install(self, sender: rumps.MenuItem) -> None:
        self.config.ai_tools_auto_install = not self.config.ai_tools_auto_install
        save_config(self.config)
        status = "ON" if self.config.ai_tools_auto_install else "OFF"
        self._auto_install_item.title = f"Auto-install AI Tools: {status}"

    def show_about(self, sender: rumps.MenuItem) -> None:
        stats   = self._safe_get_stats()
        total   = stats.get("total", 0)
        by_folder = stats.get("by_folder", {})

        agent_lines = []
        for d in self.db.get_agent_definitions():
            count = by_folder.get(d["slug"], 0)
            agent_lines.append(f"  {d['icon_emoji']} {d['name']}: {count}")

        rumps.alert(
            title="About InstaAgent",
            message=(
                "InstaAgent  v0.2.0\n\n"
                "Paste an Instagram URL → AI analysis → Smart agents\n\n"
                f"Items saved: {total}\n"
                + "\n".join(agent_lines) + "\n\n"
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
        try:
            result = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=2)
            return result.stdout.strip()
        except Exception:
            return ""

    @staticmethod
    def _is_instagram_url(url: str) -> bool:
        url = url.lower()
        if "instagram.com" not in url:
            return False
        return url.startswith("http://") or url.startswith("https://") or url.startswith("instagram.com")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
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
