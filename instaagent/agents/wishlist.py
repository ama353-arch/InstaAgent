"""Wishlist agent — extracts product/shopping data from Instagram content."""
import time
from datetime import datetime

from instaagent.agents.base_agent import BaseAgent
from instaagent.config import Config
from instaagent.database import Database


_SYSTEM_PROMPT = (
    "You are an expert product researcher and shopping assistant. "
    "Extract structured product information from social-media content. "
    "Always respond with valid JSON only — no prose, no markdown fences."
)


class WishlistAgent(BaseAgent):
    folder_name = "wishlist"
    folder_display_name = "Wishlist"
    folder_icon = "🛒"
    folder_description = "Products and items to buy"

    async def process(self, item_id: int, content_data: dict, processed_data: dict) -> dict:
        """
        Extract product info using AI, persist to DB, and return extracted_data.
        """
        start_ts = time.time()

        prompt = self._build_wishlist_prompt(content_data, processed_data)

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
        extracted.setdefault("product_name", content_data.get("title", "Unknown Product"))
        extracted.setdefault("brand", None)
        extracted.setdefault("estimated_price", None)
        extracted.setdefault("purchase_url", None)
        extracted.setdefault("category", "other")
        extracted.setdefault("description", processed_data.get("summary", ""))
        extracted.setdefault("key_features", [])
        extracted.setdefault("pros", [])
        extracted.setdefault("cons", [])
        extracted.setdefault("priority", "medium")
        extracted.setdefault("available_at", [])
        extracted.setdefault("color_options", [])
        extracted.setdefault("rating_mentioned", None)

        # Validate enum fields
        valid_categories = {"tech", "fashion", "home", "beauty", "food", "fitness", "other"}
        if extracted.get("category") not in valid_categories:
            extracted["category"] = "other"

        valid_priorities = {"high", "medium", "low"}
        if extracted.get("priority") not in valid_priorities:
            extracted["priority"] = "medium"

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

    def _build_wishlist_prompt(self, content_data: dict, processed_data: dict) -> str:
        """
        Build a prompt that asks the AI to extract wishlist-specific fields as JSON.
        """
        caption = content_data.get("caption", "")
        hashtags = ", ".join(content_data.get("hashtags", []))
        title = processed_data.get("title", content_data.get("title", ""))
        summary = processed_data.get("summary", "")
        key_points = ", ".join(processed_data.get("key_points", []))
        extracted_text = processed_data.get("extracted_text", "")
        urls_found = ", ".join(processed_data.get("urls_found", []))
        entities = processed_data.get("entities", {})

        # Pull any price / brand hints from entities
        entity_hints = ""
        if entities:
            brands = entities.get("brands", []) or entities.get("organizations", [])
            prices = entities.get("prices", []) or entities.get("money", [])
            if brands:
                entity_hints += f"Brands mentioned: {', '.join(str(b) for b in brands[:5])}\n"
            if prices:
                entity_hints += f"Prices mentioned: {', '.join(str(p) for p in prices[:5])}\n"

        return f"""Analyze this Instagram post about a product or item someone might want to buy.

Content:
Title: {title}
Caption: {caption}
Hashtags: {hashtags}
Summary: {summary}
Key Points: {key_points}
Extracted Text: {extracted_text}
URLs found: {urls_found}
{entity_hints}

Extract the following information and return ONLY a JSON object with these exact keys:
{{
  "product_name": "<full product name>",
  "brand": "<brand or manufacturer name, or null if unknown>",
  "estimated_price": "<price string like '$49.99' or 'around $50', or null if not mentioned>",
  "purchase_url": "<direct purchase or product page URL if visible, or null>",
  "category": "<one of: tech | fashion | home | beauty | food | fitness | other>",
  "description": "<what this product is and does in 1-2 sentences>",
  "key_features": ["<feature 1>", "<feature 2>"],
  "pros": ["<pro 1>", "<pro 2>"],
  "cons": ["<con 1>", "<con 2>"],
  "priority": "<one of: high | medium | low — based on how desirable the item appears>",
  "available_at": ["<store or platform name>"],
  "color_options": ["<color 1>", "<color 2>"],
  "rating_mentioned": "<rating string like '4.5/5' if mentioned, else null>"
}}

Rules:
- category and priority must be exactly one of the listed values
- Use null (not empty string) for fields that are not mentioned
- Return only the JSON object, nothing else
"""

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "product_name": {"type": "string"},
                "brand": {"type": ["string", "null"]},
                "estimated_price": {"type": ["string", "null"]},
                "purchase_url": {"type": ["string", "null"]},
                "category": {
                    "type": "string",
                    "enum": ["tech", "fashion", "home", "beauty", "food", "fitness", "other"],
                },
                "description": {"type": "string"},
                "key_features": {"type": "array", "items": {"type": "string"}},
                "pros": {"type": "array", "items": {"type": "string"}},
                "cons": {"type": "array", "items": {"type": "string"}},
                "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                "available_at": {"type": "array", "items": {"type": "string"}},
                "color_options": {"type": "array", "items": {"type": "string"}},
                "rating_mentioned": {"type": ["string", "null"]},
            },
            "required": ["product_name", "category", "description", "priority"],
        }
