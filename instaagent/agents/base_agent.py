"""Base agent class with shared AI calling utilities."""
import json
import re
import time
from abc import ABC, abstractmethod
from instaagent.config import Config
from instaagent.database import Database


class BaseAgent(ABC):
    folder_name: str = "base"
    folder_display_name: str = "Base"
    folder_icon: str = "📁"
    folder_description: str = ""

    def __init__(self, config: Config, db: Database):
        self.config = config
        self.db = db
        self._ensure_folder()

    def _ensure_folder(self):
        """Register this folder in the database."""
        self.db.ensure_folder(
            name=self.folder_name,
            display_name=self.folder_display_name,
            description=self.folder_description,
            icon=self.folder_icon,
        )

    @abstractmethod
    async def process(self, item_id: int, content_data: dict, processed_data: dict) -> dict:
        """
        Process content for this folder.
        Must call self.db.update_item(item_id, extracted_data=result) before returning.
        Returns the extracted_data dict stored in the item.
        """

    async def _call_claude(self, prompt: str, system: str = "") -> str:
        """
        Call Claude API using the configured model (default: claude-opus-4-6).
        Returns response text. Raises on API error.
        """
        import anthropic

        client = anthropic.Anthropic(api_key=self.config.anthropic_api_key)
        model = self.config.model or "claude-opus-4-6"

        kwargs = {
            "model": model,
            "max_tokens": 4096,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            kwargs["system"] = system

        response = client.messages.create(**kwargs)
        return response.content[0].text

    async def _call_openai(self, prompt: str, system: str = "") -> str:
        """
        Call OpenAI chat completion API (gpt-4o).
        Returns response text. Raises on API error.
        """
        from openai import OpenAI

        client = OpenAI(api_key=self.config.openai_api_key)

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        response = client.chat.completions.create(
            model="gpt-4o",
            messages=messages,
            max_tokens=4096,
        )
        return response.choices[0].message.content

    async def _call_ai(self, prompt: str, system: str = "") -> str:
        """
        Call the configured AI provider.
        Dispatches to _call_claude or _call_openai based on config.ai_provider.
        """
        provider = (self.config.ai_provider or "anthropic").lower()
        if provider == "openai":
            return await self._call_openai(prompt, system)
        return await self._call_claude(prompt, system)

    def _parse_json_response(self, text: str) -> dict:
        """
        Parse JSON from AI response text.
        Handles: ```json ... ```, bare JSON, partial/truncated JSON.
        Returns {} if completely unparseable.
        """
        if not text or not text.strip():
            return {}

        # Strip markdown code fences (```json ... ``` or ``` ... ```)
        fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text)
        if fenced:
            candidate = fenced.group(1)
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                pass

        # Try the whole response as JSON
        stripped = text.strip()
        try:
            result = json.loads(stripped)
            if isinstance(result, dict):
                return result
        except json.JSONDecodeError:
            pass

        # Find the first '{' and try progressively longer substrings
        start = stripped.find('{')
        if start == -1:
            return {}

        candidate = stripped[start:]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass

        # Last resort: find balanced braces
        depth = 0
        end = -1
        for i, ch in enumerate(candidate):
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break

        if end != -1:
            try:
                return json.loads(candidate[:end])
            except json.JSONDecodeError:
                pass

        return {}

    def get_schema(self) -> dict:
        """Return the JSON schema for extracted_data. Override in subclasses."""
        return {}
