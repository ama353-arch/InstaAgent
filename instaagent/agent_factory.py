"""Agent Factory — dynamic routing, spawning, and processing of content agents.

Replaces the static categorizer.  All content routing goes through here.

Pipeline (called from app.py):
  1. factory.route(processed_data, content_data)  → (agent_def, confidence)
  2. factory.process_with_agent(agent_def, ...)   → extracted_data dict

Starter agents are seeded on first run from _STARTER_AGENTS below.
For novel content, spawn_agent() asks Claude to invent a new agent definition.
"""

import asyncio
import json
import re
import time
from typing import Optional

from instaagent.config import Config
from instaagent.database import Database


# ---------------------------------------------------------------------------
# Starter agent definitions (seeded into agent_definitions table on first run)
# ---------------------------------------------------------------------------

_STARTER_AGENTS = [
    {
        "slug": "ai_tools",
        "name": "AI & Claude Tools",
        "icon_emoji": "🤖",
        "description": (
            "AI tools, GitHub repositories, MCP servers, Claude tricks, "
            "developer resources, code assistants, LLM products, automation tools, "
            "prompt techniques, AI startups"
        ),
        "extraction_schema": json.dumps({
            "fields": [
                {"name": "tool_name",        "type": "string",      "description": "Name of the tool, repo, or resource"},
                {"name": "tool_type",        "type": "enum",        "description": "mcp_server|github_repo|claude_trick|prompt_technique|ai_product|tutorial|other"},
                {"name": "github_url",       "type": "string|null", "description": "Full GitHub URL if present, else null"},
                {"name": "install_command",  "type": "string|null", "description": "Installation command if mentioned, else null"},
                {"name": "description",      "type": "string",      "description": "What this tool does in 1-2 sentences"},
                {"name": "key_features",     "type": "array",       "description": "List of key features"},
                {"name": "use_cases",        "type": "array",       "description": "List of use cases"},
                {"name": "demo_prompt",      "type": "string|null", "description": "Example prompt or usage example"},
            ]
        }),
        "output_template": (
            "{tool_name}\n"
            "{description}\n"
            "GitHub: {github_url}\n"
            "Install: {install_command}"
        ),
        "is_builtin": 1,
    },
    {
        "slug": "wishlist",
        "name": "Wishlist",
        "icon_emoji": "🛒",
        "description": (
            "Products to buy, shopping links, pricing, sponsored content, "
            "unboxing, reviews, brand collaborations, limited-edition drops"
        ),
        "extraction_schema": json.dumps({
            "fields": [
                {"name": "product_name",    "type": "string",      "description": "Full product name"},
                {"name": "brand",           "type": "string|null", "description": "Brand or manufacturer"},
                {"name": "estimated_price", "type": "string|null", "description": "Price string e.g. '$49.99'"},
                {"name": "purchase_url",    "type": "string|null", "description": "Purchase or product page URL"},
                {"name": "category",        "type": "string",      "description": "tech|fashion|home|beauty|food|fitness|other"},
                {"name": "description",     "type": "string",      "description": "What the product is in 1-2 sentences"},
                {"name": "key_features",    "type": "array",       "description": "Key product features"},
                {"name": "priority",        "type": "string",      "description": "high|medium|low"},
            ]
        }),
        "output_template": "{product_name}\t{estimated_price}\t{purchase_url}",
        "is_builtin": 1,
    },
    {
        "slug": "quotes",
        "name": "Quotes",
        "icon_emoji": "💬",
        "description": (
            "Inspiring quotes, wisdom, motivational content, mindset, philosophy, "
            "life lessons, affirmations, words of wisdom, thought-provoking text"
        ),
        "extraction_schema": json.dumps({
            "fields": [
                {"name": "quote_text",  "type": "string",      "description": "The exact quote text"},
                {"name": "author",      "type": "string|null", "description": "Person the quote is attributed to"},
                {"name": "source",      "type": "string|null", "description": "Book, speech, or context it's from"},
                {"name": "themes",      "type": "array",       "description": "Themes e.g. resilience, gratitude"},
                {"name": "context",     "type": "string|null", "description": "Brief context or commentary"},
            ]
        }),
        "output_template": '"{quote_text}"\n— {author}',
        "is_builtin": 1,
    },
    {
        "slug": "food",
        "name": "Food & Restaurants",
        "icon_emoji": "🍽️",
        "description": (
            "Restaurants, cafes, recipes, food content, dining recommendations, "
            "chefs, dishes, cuisine types, food reviews, street food, fine dining"
        ),
        "extraction_schema": json.dumps({
            "fields": [
                {"name": "restaurant_name",    "type": "string",      "description": "Restaurant or food establishment name"},
                {"name": "cuisine_type",       "type": "string",      "description": "Type of cuisine e.g. Italian, Thai"},
                {"name": "location",           "type": "string|null", "description": "City or neighbourhood"},
                {"name": "address",            "type": "string|null", "description": "Full address if visible"},
                {"name": "price_range",        "type": "string|null", "description": "$|$$|$$$|$$$$ or description"},
                {"name": "must_try_dishes",    "type": "array",       "description": "Dishes worth ordering"},
                {"name": "vibe",               "type": "string|null", "description": "Atmosphere description"},
                {"name": "reservation_needed", "type": "string|null", "description": "yes|no|recommended"},
            ]
        }),
        "output_template": "{restaurant_name} · {cuisine_type} · {location}",
        "is_builtin": 1,
    },
    {
        "slug": "travel",
        "name": "Travel",
        "icon_emoji": "✈️",
        "description": (
            "Travel destinations, itineraries, hotels, flights, tips, vacation spots, "
            "hidden gems, bucket list places, adventure travel, city guides"
        ),
        "extraction_schema": json.dumps({
            "fields": [
                {"name": "destination_name", "type": "string",      "description": "Name of the place or destination"},
                {"name": "country",          "type": "string|null", "description": "Country"},
                {"name": "place_type",       "type": "string",      "description": "city|beach|mountain|island|rural|other"},
                {"name": "best_time",        "type": "string|null", "description": "Best time of year to visit"},
                {"name": "must_do",          "type": "array",       "description": "Must-do activities or sights"},
                {"name": "accommodation",    "type": "string|null", "description": "Hotel or accommodation tips"},
                {"name": "budget_level",     "type": "string|null", "description": "budget|mid-range|luxury"},
                {"name": "booking_url",      "type": "string|null", "description": "Booking or info URL"},
            ]
        }),
        "output_template": "{destination_name} · {country}\n{source_url}",
        "is_builtin": 1,
    },
    {
        "slug": "custom",
        "name": "Custom",
        "icon_emoji": "📦",
        "description": "Fallback for uncategorized content that does not fit other agents",
        "extraction_schema": json.dumps({
            "fields": [
                {"name": "summary",     "type": "string", "description": "Brief summary of the content"},
                {"name": "key_points",  "type": "array",  "description": "Main points or takeaways"},
                {"name": "urls",        "type": "array",  "description": "Any URLs found in the content"},
            ]
        }),
        "output_template": "{title}\n{description}\n{source_url}",
        "is_builtin": 1,
    },
]

# Routing confidence threshold: below this, use the slow-path Claude call or spawn
_FAST_PATH_THRESHOLD = 0.75
# Below this after slow-path routing: consider spawning a new agent
_SPAWN_THRESHOLD = 0.45


# ---------------------------------------------------------------------------
# AgentFactory
# ---------------------------------------------------------------------------

class AgentFactory:
    """Dynamic agent router, spawner, and processor.

    Usage:
        factory = AgentFactory(config, db)
        agent_def, confidence = await factory.route(processed_data, content_data)
        extracted = await factory.process_with_agent(agent_def, item_id, ...)
    """

    def __init__(self, config: Config, db: Database) -> None:
        self.config = config
        self.db = db
        self._ensure_starter_agents()

    # ------------------------------------------------------------------
    # Seeding
    # ------------------------------------------------------------------

    def _ensure_starter_agents(self) -> None:
        """Seed the 6 starter agents if the table is empty."""
        existing = self.db.get_agent_definitions()
        existing_slugs = {d["slug"] for d in existing}
        for agent_data in _STARTER_AGENTS:
            if agent_data["slug"] not in existing_slugs:
                self.db.upsert_agent_definition(**agent_data)

    # ------------------------------------------------------------------
    # Routing
    # ------------------------------------------------------------------

    async def route(
        self, processed_data: dict, content_data: dict
    ) -> tuple[dict, float]:
        """Return (agent_def, confidence) for the best-matching agent.

        Fast path: uses category_hint from the processor when confidence ≥ 0.75.
        Slow path: asks Claude to route when the hint is uncertain.
        """
        agent_defs = self.db.get_agent_definitions()

        # Fast path: trust the processor's category_hint at high confidence
        hint = str(processed_data.get("category_hint") or "custom").lower().strip()
        conf = float(processed_data.get("category_confidence") or 0.0)

        if conf >= _FAST_PATH_THRESHOLD:
            match = next((d for d in agent_defs if d["slug"] == hint), None)
            if match:
                return match, conf

        # Slow path: ask Claude
        return await self._claude_route(processed_data, content_data, agent_defs)

    async def _claude_route(
        self,
        processed_data: dict,
        content_data: dict,
        agent_defs: list,
    ) -> tuple[dict, float]:
        """Call Claude to route content to the best agent."""
        title   = str(processed_data.get("title") or content_data.get("title") or "")
        summary = str(processed_data.get("summary") or processed_data.get("description") or "")
        topics  = ", ".join(processed_data.get("topics") or [])
        hint    = str(processed_data.get("category_hint") or "unknown")
        conf    = float(processed_data.get("category_confidence") or 0.0)

        agent_list = "\n".join(
            f'- "{d["slug"]}": {d["description"]}' for d in agent_defs
        )

        prompt = (
            f"Route this Instagram content to the best agent.\n\n"
            f"Available agents:\n{agent_list}\n\n"
            f"Content:\n"
            f"Title: {title}\n"
            f"Summary: {summary}\n"
            f"Topics: {topics}\n"
            f"Previous AI hint: {hint} (confidence {conf:.0%})\n\n"
            f'Respond with ONLY a JSON object:\n'
            f'{{"slug": "<agent slug or \\"new\\" if no agent fits>", "confidence": <0.0-1.0>}}\n\n'
            f"Rules:\n"
            f'- Use "new" only if the content is clearly a distinct new category\n'
            f'- When uncertain, prefer "custom"\n'
            f"- confidence reflects how well the content matches"
        )

        try:
            raw = await self._call_ai(prompt)
            result = self._parse_json(raw)
        except Exception:
            result = {}

        slug = str(result.get("slug") or "custom").lower().strip()
        confidence = float(result.get("confidence") or 0.0)

        # Spawn a new agent when Claude says "new" and confidence is genuinely low
        if slug == "new" and confidence < _SPAWN_THRESHOLD:
            try:
                new_def = await self.spawn_agent(processed_data, content_data)
                return new_def, confidence
            except Exception:
                slug = "custom"

        match = next((d for d in agent_defs if d["slug"] == slug), None)
        if not match:
            match = next((d for d in agent_defs if d["slug"] == "custom"), agent_defs[-1])

        return match, confidence

    # ------------------------------------------------------------------
    # Spawning
    # ------------------------------------------------------------------

    async def spawn_agent(
        self, processed_data: dict, content_data: dict
    ) -> dict:
        """Ask Claude to invent a new agent definition for novel content.

        Inserts into agent_definitions and returns the new dict.
        """
        title   = str(processed_data.get("title") or content_data.get("title") or "")
        summary = str(processed_data.get("summary") or "")
        topics  = ", ".join(processed_data.get("topics") or [])

        prompt = (
            f"Create a new content-agent definition for this Instagram content.\n\n"
            f"Content example:\n"
            f"Title: {title}\n"
            f"Summary: {summary}\n"
            f"Topics: {topics}\n\n"
            f"Return ONLY a JSON object:\n"
            f"{{\n"
            f'  "name": "<human-readable name, e.g. Fitness & Workouts>",\n'
            f'  "slug": "<lowercase_snake_case, e.g. fitness>",\n'
            f'  "icon_emoji": "<single emoji>",\n'
            f'  "description": "<one sentence: what content belongs here>",\n'
            f'  "extraction_schema": {{\n'
            f'    "fields": [\n'
            f'      {{"name": "field_name", "type": "string", "description": "what to extract"}}\n'
            f'    ]\n'
            f'  }},\n'
            f'  "output_template": "<template with {{field}} placeholders>"\n'
            f"}}\n\n"
            f"Rules:\n"
            f"- slug: lowercase, underscores only, no spaces\n"
            f"- icon_emoji: single emoji\n"
            f"- extraction_schema: 4-8 fields relevant to this type\n"
            f"- output_template: format the most useful 2-3 fields for clipboard pasting"
        )

        try:
            raw = await self._call_ai(prompt)
            data = self._parse_json(raw)
        except Exception:
            data = {}

        # Sanitise slug
        slug = re.sub(r"[^a-z0-9_]", "_", str(data.get("slug") or "").lower()).strip("_")
        if not slug:
            slug = f"agent_{int(time.time())}"

        name        = str(data.get("name") or slug.replace("_", " ").title())
        icon        = str(data.get("icon_emoji") or "📁")
        description = str(data.get("description") or "")
        schema_raw  = data.get("extraction_schema") or {}
        template    = str(data.get("output_template") or "{title}\n{description}\n{source_url}")

        self.db.upsert_agent_definition(
            slug=slug,
            name=name,
            icon_emoji=icon,
            description=description,
            extraction_schema=json.dumps(schema_raw),
            output_template=template,
            is_builtin=0,
        )

        return self.db.get_agent_definition_by_slug(slug) or {
            "slug": slug, "name": name, "icon_emoji": icon,
            "description": description, "output_template": template,
            "extraction_schema": schema_raw, "is_builtin": 0,
        }

    # ------------------------------------------------------------------
    # Processing
    # ------------------------------------------------------------------

    async def process_with_agent(
        self,
        agent_def: dict,
        item_id: int,
        content_data: dict,
        processed_data: dict,
    ) -> dict:
        """Extract structured data and update the item in DB.

        For builtin agents: delegates to the corresponding Python agent class
        (which has rich extra logic — GitHub API, MCP config, etc.).
        For dynamic agents: uses generic AI extraction from the schema.
        """
        slug = agent_def.get("slug", "custom")

        if agent_def.get("is_builtin"):
            extracted = await self._run_builtin_agent(slug, item_id, content_data, processed_data)
        else:
            extracted = await self._generic_extract(agent_def, item_id, content_data, processed_data)

        self.db.increment_agent_item_count(slug)
        return extracted

    async def _run_builtin_agent(
        self, slug: str, item_id: int, content_data: dict, processed_data: dict
    ) -> dict:
        """Delegate to the Python agent class for a builtin slug."""
        # Lazy imports avoid circular deps and only load what's needed
        from instaagent.agents.ai_tools import AIToolsAgent      # noqa: PLC0415
        from instaagent.agents.wishlist import WishlistAgent      # noqa: PLC0415
        from instaagent.agents.quotes   import QuotesAgent        # noqa: PLC0415
        from instaagent.agents.food     import FoodAgent          # noqa: PLC0415
        from instaagent.agents.travel   import TravelAgent        # noqa: PLC0415
        from instaagent.agents.custom   import CustomAgent        # noqa: PLC0415

        _CLASS_MAP = {
            "ai_tools": AIToolsAgent,
            "wishlist":  WishlistAgent,
            "quotes":    QuotesAgent,
            "food":      FoodAgent,
            "travel":    TravelAgent,
            "custom":    CustomAgent,
        }
        agent_class = _CLASS_MAP.get(slug, CustomAgent)
        agent_instance = agent_class(self.config, self.db)
        return await agent_instance.process(item_id, content_data, processed_data)

    async def _generic_extract(
        self,
        agent_def: dict,
        item_id: int,
        content_data: dict,
        processed_data: dict,
    ) -> dict:
        """Generic AI extraction for dynamically created agents."""
        schema = agent_def.get("extraction_schema") or {}
        if isinstance(schema, str):
            try:
                schema = json.loads(schema)
            except Exception:
                schema = {}

        fields = schema.get("fields") or []

        if fields:
            json_template = (
                "{\n"
                + ",\n".join(
                    f'  "{f["name"]}": <{f.get("type", "string")} — {f.get("description", "")}>'
                    for f in fields
                )
                + "\n}"
            )
        else:
            json_template = (
                '{"summary": "<string>", "key_points": ["..."], "url": "<string|null>"}'
            )

        title    = str(processed_data.get("title") or content_data.get("title") or "")
        caption  = str(content_data.get("caption") or "")
        summary  = str(processed_data.get("summary") or "")
        kp       = ", ".join(processed_data.get("key_points") or [])
        ext_text = str(processed_data.get("extracted_text") or "")
        urls     = ", ".join(processed_data.get("urls_found") or [])
        tags     = ", ".join(content_data.get("hashtags") or [])

        prompt = (
            f'Extract structured data from this Instagram content for the "{agent_def["name"]}" category.\n\n'
            f"Content:\n"
            f"Title: {title}\n"
            f"Caption: {caption}\n"
            f"Summary: {summary}\n"
            f"Key Points: {kp}\n"
            f"Extracted Text: {ext_text}\n"
            f"URLs: {urls}\n"
            f"Hashtags: {tags}\n\n"
            f"Extract the following and return ONLY a valid JSON object:\n"
            f"{json_template}\n\n"
            f"Rules: null for missing fields; arrays as JSON arrays; no prose outside JSON."
        )
        system = (
            f"You are extracting structured data for the '{agent_def['name']}' category. "
            f"Respond with valid JSON only."
        )

        try:
            raw = await self._call_ai(prompt, system=system)
            extracted = self._parse_json(raw)
        except Exception:
            extracted = {}

        from datetime import datetime  # noqa: PLC0415
        self.db.update_item(
            item_id,
            extracted_data=extracted,
            processed_at=datetime.utcnow().isoformat(),
        )
        self.db.log_processing(item_id, "agent", "completed", f"{agent_def['slug']} generic extract")
        return extracted

    # ------------------------------------------------------------------
    # CRUD helpers
    # ------------------------------------------------------------------

    def get_all_agents(self) -> list:
        return self.db.get_agent_definitions()

    def rename_agent(self, agent_id: int, new_name: str) -> bool:
        return self.db.update_agent_definition(agent_id, name=new_name)

    def delete_agent(self, agent_id: int) -> bool:
        """Delete a non-builtin agent. Returns True on success."""
        agents = self.db.get_agent_definitions()
        target = next((a for a in agents if a["id"] == agent_id), None)
        if not target or target.get("is_builtin"):
            return False
        return self.db.delete_agent_definition(agent_id)

    # ------------------------------------------------------------------
    # AI helpers
    # ------------------------------------------------------------------

    async def _call_ai(self, prompt: str, system: str = "") -> str:
        provider = (self.config.ai_provider or "anthropic").lower()
        if provider == "openai":
            return await self._call_openai(prompt, system)
        return await self._call_claude(prompt, system)

    async def _call_claude(self, prompt: str, system: str = "") -> str:
        import anthropic  # noqa: PLC0415

        client = anthropic.Anthropic(api_key=self.config.anthropic_api_key)
        model  = self.config.model or "claude-opus-4-6"
        kwargs = {
            "model": model,
            "max_tokens": 2048,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            kwargs["system"] = system

        loop = asyncio.get_event_loop()
        def _call():
            resp = client.messages.create(**kwargs)
            return resp.content[0].text if resp.content else ""
        return await loop.run_in_executor(None, _call)

    async def _call_openai(self, prompt: str, system: str = "") -> str:
        from openai import OpenAI  # noqa: PLC0415

        client   = OpenAI(api_key=self.config.openai_api_key)
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        loop = asyncio.get_event_loop()
        def _call():
            resp = client.chat.completions.create(
                model="gpt-4o", messages=messages, max_tokens=2048
            )
            return resp.choices[0].message.content if resp.choices else ""
        return await loop.run_in_executor(None, _call)

    def _parse_json(self, text: str) -> dict:
        """Parse JSON from an AI response, tolerating code fences and whitespace."""
        if not text:
            return {}
        text = text.strip()

        # Strip ```json ... ``` fences
        fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text)
        if fenced:
            try:
                return json.loads(fenced.group(1))
            except Exception:
                pass

        try:
            result = json.loads(text)
            if isinstance(result, dict):
                return result
        except Exception:
            pass

        # Locate first { ... } block
        start = text.find("{")
        if start != -1:
            try:
                return json.loads(text[start:])
            except Exception:
                pass
            depth, end = 0, -1
            for i, ch in enumerate(text[start:]):
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        end = i + 1
                        break
            if end != -1:
                try:
                    return json.loads(text[start: start + end])
                except Exception:
                    pass

        return {}
