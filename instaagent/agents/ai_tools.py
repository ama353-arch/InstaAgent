"""AI Tools agent — extracts structured data from AI tool / GitHub / MCP content."""
import json
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from instaagent.agents.base_agent import BaseAgent
from instaagent.config import Config
from instaagent.database import Database


_SYSTEM_PROMPT = (
    "You are an expert at identifying and extracting information about AI tools, "
    "GitHub repositories, MCP servers, and developer resources. "
    "Always respond with valid JSON only — no prose, no markdown fences."
)

_EXTRACT_PROMPT_TEMPLATE = """Analyze this Instagram content about an AI tool, GitHub repo, MCP server, or developer resource.

Content:
Title: {title}
Caption: {caption}
Hashtags: {hashtags}
Summary: {summary}
Key Points: {key_points}
Extracted Text: {extracted_text}
URLs found: {urls_found}

Extract the following information and return ONLY a JSON object with these exact keys:
{{
  "tool_name": "<name of the tool, repo, or resource>",
  "tool_type": "<one of: mcp_server | github_repo | claude_trick | prompt_technique | ai_product | tutorial | other>",
  "github_url": "<full GitHub URL if present, else null>",
  "install_command": "<installation command if mentioned, else null>",
  "description": "<what this tool does in 1-2 sentences>",
  "key_features": ["<feature 1>", "<feature 2>"],
  "use_cases": ["<use case 1>", "<use case 2>"],
  "demo_prompt": "<example prompt or usage example if applicable, else null>"
}}

Rules:
- tool_type must be exactly one of the listed values
- github_url must be a full https://github.com/... URL or null
- Return only the JSON object, nothing else
"""


class AIToolsAgent(BaseAgent):
    folder_name = "ai_tools"
    folder_display_name = "AI & Claude Tools"
    folder_icon = "🤖"
    folder_description = "AI tools, GitHub repos, MCP servers, Claude tricks"

    async def process(self, item_id: int, content_data: dict, processed_data: dict) -> dict:
        """
        1. Build a prompt combining all available content text.
        2. Call AI to extract tool details (JSON matching the schema).
        3. If a GitHub URL is detected, enrich with repo info from GitHub API.
        4. Determine install_notes based on tool_type.
        5. If config.ai_tools_auto_install is True AND tool_type == 'mcp_server':
               auto-install via auto_install_mcp().
           Else: set install_status='pending'.
        6. Persist to DB and return extracted_data.
        """
        start_ts = time.time()

        # ── Build prompt ──────────────────────────────────────────────────────
        prompt = _EXTRACT_PROMPT_TEMPLATE.format(
            title=processed_data.get("title", content_data.get("title", "")),
            caption=content_data.get("caption", ""),
            hashtags=", ".join(content_data.get("hashtags", [])),
            summary=processed_data.get("summary", ""),
            key_points=", ".join(processed_data.get("key_points", [])),
            extracted_text=processed_data.get("extracted_text", ""),
            urls_found=", ".join(processed_data.get("urls_found", [])),
        )

        # ── AI extraction ─────────────────────────────────────────────────────
        extracted: dict = {}
        try:
            raw = await self._call_ai(prompt, system=_SYSTEM_PROMPT)
            extracted = self._parse_json_response(raw)
        except Exception as exc:
            self.db.log_processing(
                item_id, "agent", "error",
                f"AI call failed: {exc}",
                int((time.time() - start_ts) * 1000),
            )
            extracted = {}

        # ── Defaults / normalisation ──────────────────────────────────────────
        extracted.setdefault("tool_name", content_data.get("title", "Unknown Tool"))
        extracted.setdefault("tool_type", "other")
        extracted.setdefault("github_url", None)
        extracted.setdefault("install_command", None)
        extracted.setdefault("description", processed_data.get("summary", ""))
        extracted.setdefault("key_features", [])
        extracted.setdefault("use_cases", [])
        extracted.setdefault("demo_prompt", None)
        extracted["mcp_config"] = None
        extracted["install_status"] = "not_installed"
        extracted["auto_install_enabled"] = self.config.ai_tools_auto_install
        extracted["install_notes"] = ""

        # ── Detect GitHub URL from text if AI missed it ───────────────────────
        if not extracted["github_url"]:
            all_text = " ".join([
                content_data.get("caption", ""),
                processed_data.get("extracted_text", ""),
                " ".join(processed_data.get("urls_found", [])),
            ])
            extracted["github_url"] = self._extract_github_url(all_text)

        # ── GitHub API enrichment ─────────────────────────────────────────────
        if extracted["github_url"]:
            try:
                gh_info = await self._fetch_github_info(extracted["github_url"])
                if gh_info:
                    if gh_info.get("description") and not extracted["description"]:
                        extracted["description"] = gh_info["description"]
                    extracted["github_stars"] = gh_info.get("stars", 0)
                    extracted["github_language"] = gh_info.get("language", "")
                    topics = gh_info.get("topics", [])
                    if topics and not extracted["key_features"]:
                        extracted["key_features"] = topics[:5]
            except Exception:
                pass

        # ── MCP config ────────────────────────────────────────────────────────
        if extracted["tool_type"] == "mcp_server":
            extracted["mcp_config"] = self._extract_mcp_config(
                extracted["tool_name"],
                extracted["install_command"],
            )

        # ── Install notes ─────────────────────────────────────────────────────
        extracted["install_notes"] = self._build_install_notes(extracted)

        # ── Auto-install or mark pending ──────────────────────────────────────
        if self.config.ai_tools_auto_install and extracted["tool_type"] == "mcp_server":
            mcp_cfg = extracted.get("mcp_config") or {}
            success = await self.auto_install_mcp(extracted["tool_name"], mcp_cfg)
            extracted["install_status"] = "installed" if success else "failed"
        elif extracted["tool_type"] in ("mcp_server", "github_repo"):
            extracted["install_status"] = "pending"
        else:
            extracted["install_status"] = "not_installed"

        # ── Persist ───────────────────────────────────────────────────────────
        duration_ms = int((time.time() - start_ts) * 1000)
        self.db.update_item(
            item_id,
            extracted_data=extracted,
            processed_at=datetime.utcnow().isoformat(),
        )
        self.db.log_processing(
            item_id, "agent", "completed",
            f"{self.folder_name} processing complete",
            duration_ms,
        )
        return extracted

    # ── Helpers ───────────────────────────────────────────────────────────────

    async def _fetch_github_info(self, github_url: str) -> dict:
        """
        Fetch repo metadata from the GitHub REST API (no auth, public repos).
        Returns {'stars': int, 'description': str, 'topics': list, 'language': str}
        or {} on any failure.
        """
        match = re.search(
            r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git|/.*)?$",
            github_url,
        )
        if not match:
            return {}

        owner, repo = match.group(1), match.group(2)
        api_url = f"https://api.github.com/repos/{owner}/{repo}"

        try:
            import requests  # noqa: PLC0415
            headers = {
                "Accept": "application/vnd.github.mercy-preview+json",
                "User-Agent": "InstaAgent/1.0",
            }
            resp = requests.get(api_url, headers=headers, timeout=10)
            if resp.status_code != 200:
                return {}
            data = resp.json()
            return {
                "stars": data.get("stargazers_count", 0),
                "description": data.get("description") or "",
                "topics": data.get("topics", []),
                "language": data.get("language") or "",
            }
        except Exception:
            return {}

    def _extract_github_url(self, text: str) -> Optional[str]:
        """Extract the first GitHub URL found in arbitrary text."""
        pattern = r"https?://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[^\s]*)?"
        match = re.search(pattern, text)
        if match:
            # Trim trailing punctuation that may have been included
            url = match.group(0).rstrip(".,;:)'\"")
            return url
        return None

    def _extract_mcp_config(
        self, tool_name: str, install_command: Optional[str]
    ) -> Optional[dict]:
        """
        Build a minimal MCP server config dict suitable for ~/.claude/settings.json.
        Returns None if the config cannot be reasonably determined.
        """
        if not tool_name:
            return None

        config: dict = {"env": {}}

        if install_command:
            # npm / npx pattern: "npx -y @scope/pkg" or "npm install -g pkg"
            npx_match = re.search(r"npx\s+(?:-y\s+)?(@?[\w/@-]+)", install_command)
            npm_global = re.search(r"npm\s+install\s+-g\s+([\w/@-]+)", install_command)
            # uvx / pipx pattern
            uvx_match = re.search(r"uvx\s+([\w-]+)", install_command)
            pipx_match = re.search(r"pipx\s+run\s+([\w-]+)", install_command)

            if npx_match:
                config["command"] = "npx"
                config["args"] = ["-y", npx_match.group(1)]
                return config
            if npm_global:
                pkg = npm_global.group(1)
                # After global install the binary name is typically the last segment
                binary = pkg.split("/")[-1]
                config["command"] = binary
                config["args"] = []
                return config
            if uvx_match:
                config["command"] = "uvx"
                config["args"] = [uvx_match.group(1)]
                return config
            if pipx_match:
                config["command"] = "pipx"
                config["args"] = ["run", pipx_match.group(1)]
                return config

        # Fallback: use tool_name as the command (best guess)
        safe_name = re.sub(r"[^a-z0-9-]", "-", tool_name.lower()).strip("-")
        if safe_name:
            config["command"] = safe_name
            config["args"] = []
            return config

        return None

    def _build_install_notes(self, extracted: dict) -> str:
        """
        Generate a human-readable description of what installing this tool would do.
        """
        tool_type = extracted.get("tool_type", "other")
        tool_name = extracted.get("tool_name", "this tool")
        github_url = extracted.get("github_url")
        install_command = extracted.get("install_command")

        lines: list[str] = []

        if tool_type == "mcp_server":
            lines.append(f"Add MCP server '{tool_name}' to ~/.claude/settings.json.")
            if install_command:
                lines.append(f"Run: {install_command}")
            mcp_cfg = extracted.get("mcp_config")
            if mcp_cfg:
                cmd = mcp_cfg.get("command", "")
                args = " ".join(mcp_cfg.get("args", []))
                lines.append(f"Server command: {cmd} {args}".strip())

        elif tool_type == "github_repo":
            if github_url:
                repo_name = github_url.rstrip("/").split("/")[-1]
                lines.append(
                    f"Clone {github_url} to ~/ai-tools/{repo_name}/."
                )
            if install_command:
                lines.append(f"Then run: {install_command}")

        elif tool_type in ("ai_product", "tutorial"):
            lines.append(f"Open and bookmark information about '{tool_name}'.")
            if github_url:
                lines.append(f"Repository: {github_url}")

        else:
            lines.append(f"Save '{tool_name}' as a reference.")
            if install_command:
                lines.append(f"Install command: {install_command}")

        return " ".join(lines) if lines else f"No specific install steps identified for '{tool_name}'."

    async def auto_install_mcp(self, tool_name: str, mcp_config: dict) -> bool:
        """
        Add or update an MCP server entry in ~/.claude/settings.json under 'mcpServers'.
        Reads the existing JSON (or starts fresh), merges the entry, and writes it back.
        Returns True on success, False on any failure.
        """
        settings_path = Path.home() / ".claude" / "settings.json"
        try:
            settings_path.parent.mkdir(parents=True, exist_ok=True)

            if settings_path.exists():
                with settings_path.open("r", encoding="utf-8") as fh:
                    settings: dict = json.load(fh)
            else:
                settings = {}

            settings.setdefault("mcpServers", {})
            # Use a safe key derived from the tool name
            key = re.sub(r"[^a-zA-Z0-9_-]", "_", tool_name).strip("_") or "unknown_tool"
            settings["mcpServers"][key] = mcp_config

            with settings_path.open("w", encoding="utf-8") as fh:
                json.dump(settings, fh, indent=2)

            return True
        except Exception:
            return False

    async def auto_install_repo(self, github_url: str) -> bool:
        """
        Clone a public GitHub repository to ~/ai-tools/{repo_name}/.
        Skips the clone if the directory already exists.
        Returns True on success, False on failure.
        """
        repo_name = github_url.rstrip("/").split("/")[-1]
        target = Path.home() / "ai-tools" / repo_name

        if target.exists():
            return True  # Already cloned

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            result = subprocess.run(
                ["git", "clone", "--depth", "1", github_url, str(target)],
                capture_output=True,
                text=True,
                timeout=120,
            )
            return result.returncode == 0
        except Exception:
            return False

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "tool_name": {"type": "string"},
                "tool_type": {
                    "type": "string",
                    "enum": [
                        "mcp_server", "github_repo", "claude_trick",
                        "prompt_technique", "ai_product", "tutorial", "other",
                    ],
                },
                "github_url": {"type": ["string", "null"]},
                "install_command": {"type": ["string", "null"]},
                "mcp_config": {"type": ["object", "null"]},
                "description": {"type": "string"},
                "key_features": {"type": "array", "items": {"type": "string"}},
                "use_cases": {"type": "array", "items": {"type": "string"}},
                "demo_prompt": {"type": ["string", "null"]},
                "install_status": {
                    "type": "string",
                    "enum": ["not_installed", "pending", "installed", "failed"],
                },
                "auto_install_enabled": {"type": "boolean"},
                "install_notes": {"type": "string"},
            },
            "required": ["tool_name", "tool_type", "description", "install_status"],
        }
