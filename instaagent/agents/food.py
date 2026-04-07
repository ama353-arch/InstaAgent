"""Food agent — extracts restaurant info, recipes, and food tips from Instagram content."""
import time
from datetime import datetime

from instaagent.agents.base_agent import BaseAgent
from instaagent.config import Config
from instaagent.database import Database


_SYSTEM_PROMPT = (
    "You are a food and restaurant expert. Extract structured culinary information "
    "from social-media content — whether it's a restaurant recommendation, a recipe, "
    "a food product review, or a cooking tip. "
    "Always respond with valid JSON only — no prose, no markdown fences."
)


class FoodAgent(BaseAgent):
    folder_name = "food"
    folder_display_name = "Food"
    folder_icon = "🍽️"
    folder_description = "Restaurants, recipes, and food content"

    async def process(self, item_id: int, content_data: dict, processed_data: dict) -> dict:
        """
        Extract food/restaurant data using AI, persist to DB, return extracted_data.
        """
        start_ts = time.time()

        prompt = self._build_food_prompt(content_data, processed_data)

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
        extracted.setdefault(
            "type", self._infer_type(content_data, processed_data)
        )
        extracted.setdefault("name", content_data.get("title", "Unknown"))
        extracted.setdefault("location", None)
        extracted.setdefault("cuisine_type", None)
        extracted.setdefault("price_range", None)
        extracted.setdefault("must_try", [])
        extracted.setdefault("website", None)
        extracted.setdefault("reservation_needed", None)
        extracted.setdefault("rating_mentioned", None)
        # Recipe-specific
        extracted.setdefault("ingredients", [])
        extracted.setdefault("cooking_time", None)
        extracted.setdefault("difficulty", None)
        extracted.setdefault("serves", None)
        extracted.setdefault("dietary_info", [])

        # Validate enum fields
        valid_types = {
            "restaurant", "recipe", "food_product", "cooking_tip", "food_review"
        }
        if extracted.get("type") not in valid_types:
            extracted["type"] = "food_review"

        valid_price_ranges = {"$", "$$", "$$$", "$$$$", None}
        if extracted.get("price_range") not in valid_price_ranges:
            extracted["price_range"] = None

        valid_difficulties = {"easy", "medium", "hard", None}
        if extracted.get("difficulty") not in valid_difficulties:
            extracted["difficulty"] = None

        # Ensure list fields are actually lists
        for list_field in ("must_try", "ingredients", "dietary_info"):
            if not isinstance(extracted.get(list_field), list):
                extracted[list_field] = []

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

    def _build_food_prompt(self, content_data: dict, processed_data: dict) -> str:
        """Build a prompt asking the AI to extract food-specific fields as JSON."""
        caption = content_data.get("caption", "")
        hashtags = ", ".join(content_data.get("hashtags", []))
        title = processed_data.get("title", content_data.get("title", ""))
        summary = processed_data.get("summary", "")
        key_points = ", ".join(processed_data.get("key_points", []))
        extracted_text = processed_data.get("extracted_text", "")
        urls_found = ", ".join(processed_data.get("urls_found", []))
        entities = processed_data.get("entities", {})

        location_hint = ""
        locations = entities.get("locations", []) or entities.get("gpe", [])
        if locations:
            location_hint = f"Locations mentioned: {', '.join(str(l) for l in locations[:5])}\n"

        return f"""Analyze this Instagram post about food, a restaurant, or a recipe.

Content:
Title: {title}
Caption: {caption}
Hashtags: {hashtags}
Summary: {summary}
Key Points: {key_points}
Extracted Text: {extracted_text}
URLs found: {urls_found}
{location_hint}

Determine whether this is a restaurant recommendation, a recipe, a food product, a cooking tip,
or a food review, then extract the relevant details.

Return ONLY a JSON object with these exact keys (use null for fields that don't apply):
{{
  "type": "<one of: restaurant | recipe | food_product | cooking_tip | food_review>",
  "name": "<restaurant name, dish name, product name, or tip title>",
  "location": "<city, neighbourhood, or address — null if not mentioned>",
  "cuisine_type": "<e.g. Italian, Japanese, Mexican — null if not applicable>",
  "price_range": "<one of: $ | $$ | $$$ | $$$$ — null if not mentioned>",
  "must_try": ["<must-order dish or item 1>", "<must-order item 2>"],
  "website": "<URL of restaurant or product website — null if not mentioned>",
  "reservation_needed": <true | false | null>,
  "rating_mentioned": "<e.g. '4.5/5' or 'Michelin star' — null if not mentioned>",
  "ingredients": ["<ingredient 1>", "<ingredient 2>"],
  "cooking_time": "<e.g. '30 minutes' — null if not applicable>",
  "difficulty": "<one of: easy | medium | hard — null if not applicable>",
  "serves": "<e.g. '4 people' or '2 servings' — null if not mentioned>",
  "dietary_info": ["<e.g. vegan | gluten-free | nut-free>"]
}}

Rules:
- type must be exactly one of the listed values
- price_range must be one of $, $$, $$$, $$$$ or null
- difficulty must be easy, medium, hard or null
- For restaurants, ingredients/cooking_time/difficulty/serves are typically null
- For recipes, location/price_range/website/reservation_needed are typically null
- Return only the JSON object, nothing else
"""

    def _infer_type(self, content_data: dict, processed_data: dict) -> str:
        """
        Heuristic fallback to guess content type from hashtags and keywords
        when AI extraction fails.
        """
        all_text = " ".join([
            content_data.get("caption", ""),
            " ".join(content_data.get("hashtags", [])),
            processed_data.get("summary", ""),
        ]).lower()

        if any(w in all_text for w in ("recipe", "ingredients", "tablespoon", "cup of", "bake", "cook")):
            return "recipe"
        if any(w in all_text for w in ("restaurant", "cafe", "bistro", "reservation", "menu")):
            return "restaurant"
        if any(w in all_text for w in ("tip", "hack", "trick", "technique")):
            return "cooking_tip"
        if any(w in all_text for w in ("product", "brand", "launch", "buy")):
            return "food_product"
        return "food_review"

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "type": {
                    "type": "string",
                    "enum": ["restaurant", "recipe", "food_product", "cooking_tip", "food_review"],
                },
                "name": {"type": "string"},
                "location": {"type": ["string", "null"]},
                "cuisine_type": {"type": ["string", "null"]},
                "price_range": {"type": ["string", "null"], "enum": ["$", "$$", "$$$", "$$$$", None]},
                "must_try": {"type": "array", "items": {"type": "string"}},
                "website": {"type": ["string", "null"]},
                "reservation_needed": {"type": ["boolean", "null"]},
                "rating_mentioned": {"type": ["string", "null"]},
                "ingredients": {"type": "array", "items": {"type": "string"}},
                "cooking_time": {"type": ["string", "null"]},
                "difficulty": {"type": ["string", "null"], "enum": ["easy", "medium", "hard", None]},
                "serves": {"type": ["string", "null"]},
                "dietary_info": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["type", "name"],
        }
