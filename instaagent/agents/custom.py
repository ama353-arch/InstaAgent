"""Custom agent — handles uncategorized content and learns patterns for future routing."""
import time
from datetime import datetime

from instaagent.agents.base_agent import BaseAgent
from instaagent.config import Config
from instaagent.database import Database


_SYSTEM_PROMPT = (
    "You are an intelligent content analyst. Analyze social-media posts and extract "
    "whatever structured information is meaningful, regardless of topic. "
    "Also suggest the most appropriate content category and explain your reasoning. "
    "Always respond with valid JSON only — no prose, no markdown fences."
)

# Known InstaAgent folder names used for suggested_folder
_KNOWN_FOLDERS = ("ai_tools", "wishlist", "quotes", "food", "travel", "custom")

_EXTRACT_PROMPT_TEMPLATE = """Analyze this uncategorized Instagram post and extract all useful information from it.

Content:
Title: {title}
Caption: {caption}
Hashtags: {hashtags}
Summary: {summary}
Key Points: {key_points}
Extracted Text: {extracted_text}
Topics: {topics}
Action Items: {action_items}
URLs found: {urls_found}
Username: {username}

Return ONLY a JSON object with these exact keys:
{{
  "content_type": "<your best guess at the content type, e.g. 'meme', 'motivation', 'news', 'tutorial', 'product_review', 'announcement', 'lifestyle', 'humor', 'educational', etc.>",
  "key_info": {{
    "<relevant_field>": "<value>",
    "...": "..."
  }},
  "tags": ["<tag 1>", "<tag 2>", "<tag 3>"],
  "notes": "<1-2 sentence summary of what was found in this post>",
  "suggested_folder": "<one of: ai_tools | wishlist | quotes | food | travel | custom — the folder this content best fits>",
  "suggested_folder_confidence": <0.0 to 1.0 — how confident you are in the suggested folder>,
  "learning_keywords": ["<keyword 1>", "<keyword 2>", "<keyword 3>"]
}}

Rules:
- key_info is a flexible object — use whatever fields make sense for this content type
- suggested_folder must be one of the listed values
- suggested_folder_confidence must be a float between 0.0 and 1.0
- tags should be lowercase descriptive keywords (3-8 tags)
- learning_keywords are the most distinctive words/phrases that identify this content type (3-8 keywords)
- Return only the JSON object, nothing else
"""


class CustomAgent(BaseAgent):
    folder_name = "custom"
    folder_display_name = "Custom"
    folder_icon = "📦"
    folder_description = "Uncategorized content"

    async def process(self, item_id: int, content_data: dict, processed_data: dict) -> dict:
        """
        1. Use AI to extract whatever is in the content.
        2. Save learning_keywords as a pattern to DB (save_pattern()).
        3. Persist the item to DB.
        4. Return extracted_data.
        """
        start_ts = time.time()

        prompt = _EXTRACT_PROMPT_TEMPLATE.format(
            title=processed_data.get("title", content_data.get("title", "")),
            caption=content_data.get("caption", ""),
            hashtags=", ".join(content_data.get("hashtags", [])),
            summary=processed_data.get("summary", ""),
            key_points=", ".join(processed_data.get("key_points", [])),
            extracted_text=processed_data.get("extracted_text", ""),
            topics=", ".join(processed_data.get("topics", [])),
            action_items=", ".join(processed_data.get("action_items", [])),
            urls_found=", ".join(processed_data.get("urls_found", [])),
            username=content_data.get("username", ""),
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
        extracted.setdefault("content_type", "unknown")
        extracted.setdefault("key_info", {})
        extracted.setdefault("tags", [])
        extracted.setdefault("notes", processed_data.get("summary", ""))
        extracted.setdefault("suggested_folder", "custom")
        extracted.setdefault("suggested_folder_confidence", 0.0)
        extracted.setdefault("user_feedback", None)
        extracted.setdefault("learning_keywords", [])

        # Validate suggested_folder
        if extracted.get("suggested_folder") not in _KNOWN_FOLDERS:
            extracted["suggested_folder"] = "custom"

        # Clamp confidence to [0.0, 1.0]
        try:
            conf = float(extracted["suggested_folder_confidence"])
            extracted["suggested_folder_confidence"] = max(0.0, min(1.0, conf))
        except (TypeError, ValueError):
            extracted["suggested_folder_confidence"] = 0.0

        # Ensure list/dict fields are correct types
        if not isinstance(extracted.get("tags"), list):
            extracted["tags"] = []
        if not isinstance(extracted.get("key_info"), dict):
            extracted["key_info"] = {}
        if not isinstance(extracted.get("learning_keywords"), list):
            extracted["learning_keywords"] = []

        # Normalise tags and keywords to lowercase strings
        extracted["tags"] = [str(t).lower() for t in extracted["tags"] if t]
        extracted["learning_keywords"] = [
            str(k).lower() for k in extracted["learning_keywords"] if k
        ]

        # ── Save pattern so future categorization learns from this ────────────
        keywords = extracted["learning_keywords"]
        if keywords:
            try:
                self.db.save_pattern(
                    folder=extracted["suggested_folder"],
                    keywords=keywords,
                    confidence=extracted["suggested_folder_confidence"],
                )
            except Exception:
                pass  # Non-fatal: don't let pattern saving break the pipeline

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

    def get_notification_summary(self, extracted_data: dict) -> str:
        """
        Return a user-friendly string for the 'what do you want to do with this?'
        notification.

        Example:
            "Saved a meme about AI to Custom. Suggested folder: AI Tools (72% confident). Move it?"
        """
        content_type = extracted_data.get("content_type", "post")
        notes = extracted_data.get("notes", "")
        suggested = extracted_data.get("suggested_folder", "")
        confidence = extracted_data.get("suggested_folder_confidence", 0.0)

        # Build a human-readable folder display name
        folder_display_names = {
            "ai_tools": "AI & Claude Tools",
            "wishlist": "Wishlist",
            "quotes": "Quotes",
            "food": "Food",
            "travel": "Travel",
            "custom": "Custom",
        }
        suggested_display = folder_display_names.get(suggested, suggested.replace("_", " ").title())

        # Start with what was saved
        base = f"Saved a {content_type}"
        if notes:
            # Keep it short — first sentence only
            first_sentence = notes.split(".")[0].strip()
            if first_sentence and len(first_sentence) < 80:
                base = f"Saved: {first_sentence}"

        base += " to Custom."

        # Append suggestion only if it's not Custom or has decent confidence
        if suggested and suggested != "custom" and confidence >= 0.4:
            pct = int(confidence * 100)
            base += f" Suggested folder: {suggested_display} ({pct}% confident). Move it?"
        elif suggested and suggested != "custom":
            base += f" Might belong in: {suggested_display}."

        return base

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "content_type": {"type": "string"},
                "key_info": {"type": "object"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "notes": {"type": "string"},
                "suggested_folder": {
                    "type": "string",
                    "enum": list(_KNOWN_FOLDERS),
                },
                "suggested_folder_confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                "user_feedback": {"type": ["string", "null"]},
                "learning_keywords": {"type": "array", "items": {"type": "string"}},
            },
            "required": [
                "content_type", "key_info", "tags", "notes",
                "suggested_folder", "suggested_folder_confidence",
            ],
        }
