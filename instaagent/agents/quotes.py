"""Quotes agent — extracts quote text, attribution, and metadata from Instagram content."""
import time
from datetime import datetime

from instaagent.agents.base_agent import BaseAgent
from instaagent.config import Config
from instaagent.database import Database


_SYSTEM_PROMPT = (
    "You are an expert at identifying and extracting quotations from social-media posts. "
    "You can distinguish between original statements, attributed quotes, and misattributions. "
    "Always respond with valid JSON only — no prose, no markdown fences."
)

_EXTRACT_PROMPT_TEMPLATE = """Analyze this Instagram post that contains a quote or inspiring words.

Content:
Title: {title}
Caption: {caption}
Hashtags: {hashtags}
Summary: {summary}
Extracted Text (from image/video): {extracted_text}
Username / Poster: {username}
Key Points: {key_points}

Extract the quote and its metadata. Return ONLY a JSON object with these exact keys:
{{
  "quote_text": "<the exact quote text as it appears in the content>",
  "attribution": "<who is credited with the quote — person's name, or the poster's username if it's their own words, or null if unclear>",
  "context": "<when/where/why this was said, or the situation it refers to — null if not mentioned>",
  "theme": "<one of: motivation | wisdom | humor | business | relationship | health | other>",
  "tags": ["<tag 1>", "<tag 2>", "<tag 3>"],
  "source_type": "<one of: original | attributed | misattributed | unknown>",
  "is_original_content": <true if the poster is saying this themselves, false if quoting someone else>,
  "language": "<ISO 639-1 language code, e.g. 'en', 'es', 'fr'>"
}}

Rules:
- quote_text should be the primary quote; if multiple quotes are present, use the most prominent one
- theme and source_type must be exactly one of the listed values
- is_original_content is true only when there is no attribution to another person
- language must be a valid ISO 639-1 code
- tags should be lowercase, descriptive keywords (3-6 tags)
- Return only the JSON object, nothing else
"""


class QuotesAgent(BaseAgent):
    folder_name = "quotes"
    folder_display_name = "Quotes"
    folder_icon = "💬"
    folder_description = "Inspiring quotes and wisdom"

    async def process(self, item_id: int, content_data: dict, processed_data: dict) -> dict:
        """
        Extract quote text and attribution using AI, persist to DB, return extracted_data.
        """
        start_ts = time.time()

        prompt = _EXTRACT_PROMPT_TEMPLATE.format(
            title=processed_data.get("title", content_data.get("title", "")),
            caption=content_data.get("caption", ""),
            hashtags=", ".join(content_data.get("hashtags", [])),
            summary=processed_data.get("summary", ""),
            extracted_text=processed_data.get("extracted_text", ""),
            username=content_data.get("username", ""),
            key_points=", ".join(processed_data.get("key_points", [])),
        )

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
        # Best-effort quote text: prefer extracted_text or caption
        fallback_quote = (
            processed_data.get("extracted_text")
            or content_data.get("caption", "")
        ).strip()
        extracted.setdefault("quote_text", fallback_quote)
        extracted.setdefault("attribution", None)
        extracted.setdefault("context", None)
        extracted.setdefault("theme", "other")
        extracted.setdefault("tags", [])
        extracted.setdefault("source_type", "unknown")
        extracted.setdefault("is_original_content", False)
        extracted.setdefault("language", "en")

        # Validate enum fields
        valid_themes = {
            "motivation", "wisdom", "humor", "business",
            "relationship", "health", "other",
        }
        if extracted.get("theme") not in valid_themes:
            extracted["theme"] = "other"

        valid_source_types = {"original", "attributed", "misattributed", "unknown"}
        if extracted.get("source_type") not in valid_source_types:
            extracted["source_type"] = "unknown"

        # Ensure is_original_content is a bool
        if not isinstance(extracted.get("is_original_content"), bool):
            extracted["is_original_content"] = bool(extracted.get("is_original_content"))

        # Ensure tags is a list of strings
        if not isinstance(extracted.get("tags"), list):
            extracted["tags"] = []
        extracted["tags"] = [str(t).lower() for t in extracted["tags"] if t]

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

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "quote_text": {"type": "string"},
                "attribution": {"type": ["string", "null"]},
                "context": {"type": ["string", "null"]},
                "theme": {
                    "type": "string",
                    "enum": [
                        "motivation", "wisdom", "humor", "business",
                        "relationship", "health", "other",
                    ],
                },
                "tags": {"type": "array", "items": {"type": "string"}},
                "source_type": {
                    "type": "string",
                    "enum": ["original", "attributed", "misattributed", "unknown"],
                },
                "is_original_content": {"type": "boolean"},
                "language": {"type": "string"},
            },
            "required": ["quote_text", "theme", "source_type", "is_original_content", "language"],
        }
