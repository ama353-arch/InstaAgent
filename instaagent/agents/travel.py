"""Travel agent — extracts destination info, tips, and itinerary data from Instagram content."""
import time
from datetime import datetime

from instaagent.agents.base_agent import BaseAgent
from instaagent.config import Config
from instaagent.database import Database


_SYSTEM_PROMPT = (
    "You are an expert travel writer and destination researcher. "
    "Extract comprehensive travel information from social-media posts — "
    "including destinations, practical tips, budgets, and warnings. "
    "Always respond with valid JSON only — no prose, no markdown fences."
)


class TravelAgent(BaseAgent):
    folder_name = "travel"
    folder_display_name = "Travel"
    folder_icon = "✈️"
    folder_description = "Travel destinations and tips"

    async def process(self, item_id: int, content_data: dict, processed_data: dict) -> dict:
        """
        Extract travel destination and itinerary data using AI, persist to DB,
        and return extracted_data.
        """
        start_ts = time.time()

        prompt = self._build_travel_prompt(content_data, processed_data)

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
        extracted.setdefault("destination", content_data.get("title", "Unknown Destination"))
        extracted.setdefault("destinations", [extracted["destination"]])
        extracted.setdefault("country", None)
        extracted.setdefault("continent", None)
        extracted.setdefault("trip_type", "city")
        extracted.setdefault("duration_mentioned", None)
        extracted.setdefault("best_time_to_visit", None)
        extracted.setdefault("highlights", [])
        extracted.setdefault("practical_tips", [])
        extracted.setdefault("estimated_budget", None)
        extracted.setdefault("accommodation_tips", None)
        extracted.setdefault("transportation_tips", None)
        extracted.setdefault("booking_links", [])
        extracted.setdefault("warnings", [])
        extracted.setdefault("visa_info", None)
        extracted.setdefault("language_tips", None)

        # Validate trip_type
        valid_trip_types = {
            "city", "beach", "mountain", "adventure",
            "cultural", "food_tour", "road_trip",
        }
        if extracted.get("trip_type") not in valid_trip_types:
            extracted["trip_type"] = "city"

        # Ensure list fields are actually lists
        for list_field in (
            "destinations", "highlights", "practical_tips",
            "booking_links", "warnings",
        ):
            if not isinstance(extracted.get(list_field), list):
                extracted[list_field] = []

        # Ensure primary destination is in destinations list
        primary = extracted["destination"]
        if primary and primary not in extracted["destinations"]:
            extracted["destinations"].insert(0, primary)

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

    def _build_travel_prompt(self, content_data: dict, processed_data: dict) -> str:
        """Build a prompt asking the AI to extract travel-specific fields as JSON."""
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
            location_hint = f"Locations detected: {', '.join(str(l) for l in locations[:8])}\n"

        return f"""Analyze this Instagram post about travel, a destination, or a trip.

Content:
Title: {title}
Caption: {caption}
Hashtags: {hashtags}
Summary: {summary}
Key Points: {key_points}
Extracted Text: {extracted_text}
URLs found: {urls_found}
{location_hint}

Extract comprehensive travel information and return ONLY a JSON object with these exact keys:
{{
  "destination": "<primary destination name — city, country, or region>",
  "destinations": ["<all destinations mentioned>"],
  "country": "<country name — null if not determinable>",
  "continent": "<continent name — null if not determinable>",
  "trip_type": "<one of: city | beach | mountain | adventure | cultural | food_tour | road_trip>",
  "duration_mentioned": "<e.g. '3 days', '2 weeks' — null if not mentioned>",
  "best_time_to_visit": "<e.g. 'Spring (March-May)' — null if not mentioned>",
  "highlights": ["<must-see or must-do item 1>", "<item 2>"],
  "practical_tips": ["<tip 1>", "<tip 2>"],
  "estimated_budget": "<e.g. '$100/day', 'budget trip', '$2000 total' — null if not mentioned>",
  "accommodation_tips": "<hotel/hostel/Airbnb advice — null if not mentioned>",
  "transportation_tips": "<how to get there and get around — null if not mentioned>",
  "booking_links": ["<booking or travel site URL>"],
  "warnings": ["<tourist trap, scam, or thing to avoid>"],
  "visa_info": "<visa requirements or notes — null if not mentioned>",
  "language_tips": "<useful phrases or language advice — null if not mentioned>"
}}

Rules:
- trip_type must be exactly one of the listed values
- destinations should list every named place mentioned (cities, countries, landmarks)
- warnings are about negative experiences, tourist traps, scams, or things to avoid
- Return only the JSON object, nothing else
"""

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "destination": {"type": "string"},
                "destinations": {"type": "array", "items": {"type": "string"}},
                "country": {"type": ["string", "null"]},
                "continent": {"type": ["string", "null"]},
                "trip_type": {
                    "type": "string",
                    "enum": [
                        "city", "beach", "mountain", "adventure",
                        "cultural", "food_tour", "road_trip",
                    ],
                },
                "duration_mentioned": {"type": ["string", "null"]},
                "best_time_to_visit": {"type": ["string", "null"]},
                "highlights": {"type": "array", "items": {"type": "string"}},
                "practical_tips": {"type": "array", "items": {"type": "string"}},
                "estimated_budget": {"type": ["string", "null"]},
                "accommodation_tips": {"type": ["string", "null"]},
                "transportation_tips": {"type": ["string", "null"]},
                "booking_links": {"type": "array", "items": {"type": "string"}},
                "warnings": {"type": "array", "items": {"type": "string"}},
                "visa_info": {"type": ["string", "null"]},
                "language_tips": {"type": ["string", "null"]},
            },
            "required": ["destination", "destinations", "trip_type"],
        }
