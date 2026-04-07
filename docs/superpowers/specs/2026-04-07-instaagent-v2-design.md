# InstaAgent v0.2 — Three Major Upgrades Design Spec

**Date:** 2026-04-07
**Status:** Approved — building

---

## Overview

Three independent but complementary upgrades to InstaAgent:

1. **Agent Factory** — replace static categorizer + hardcoded agents with a SQLite-backed dynamic factory
2. **Clipboard-First Output** — format processed content and copy to clipboard after every save
3. **Assets** — SVG logo, menubar icon, and per-agent icons

---

## 1. Agent Factory System

### Problem

`categorizer.py` is a static keyword/AI-hint scorer over 6 hardcoded folders. `agents/__init__.py` maps folder names to Python classes. Adding a new content type requires editing both files and writing a new Python class.

### Architecture (Option B — full replacement)

The Agent Factory takes over the entire categorize → process pipeline:

```
URL → fetch → processor (vision/transcript) → AgentFactory.route() → agent.process() → DB
```

`categorizer.py` is retired. `agents/__init__.py` gets a thin bridge to the factory.

### Components

**`instaagent/agent_factory.py`** — the core class:

- On init: seeds 6 starter agent definitions into `agent_definitions` table if empty
- `route(content_analysis: dict) → AgentDefinition`: finds best-matching agent by calling Claude with all known agent descriptions + content summary; returns the match or calls `spawn_agent()` if nothing fits with confidence ≥ threshold
- `spawn_agent(content_analysis: dict) → AgentDefinition`: asks Claude to generate a name, emoji, description, and extraction schema for a new type; inserts into DB
- `process_with_agent(agent_def: AgentDefinition, item_id, content_data, processed_data) → dict`: builds a prompt from the agent's `extraction_schema` JSON and calls Claude; returns structured extracted_data
- CRUD helpers: `get_all_agents()`, `get_agent(id)`, `rename_agent(id, name)`, `delete_agent(id)`

**`agent_definitions` table** (new column in `database.py`):

```sql
CREATE TABLE agent_definitions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    slug        TEXT UNIQUE NOT NULL,         -- e.g. "ai_tools", "cooking_recipes"
    icon_emoji  TEXT DEFAULT '📁',
    description TEXT NOT NULL,               -- used for routing: what kind of content fits here
    extraction_schema  TEXT DEFAULT '{}',    -- JSON: field definitions for this agent
    output_template    TEXT DEFAULT '',      -- clipboard format string
    is_builtin  INTEGER DEFAULT 0,           -- 1 = starter template, can't delete
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    item_count  INTEGER DEFAULT 0
);
```

**Starter agent definitions** seeded on first run (mapped from existing Python agents):

| slug | name | icon | description |
|------|------|------|-------------|
| `ai_tools` | AI & Claude Tools | 🤖 | AI tools, GitHub repos, MCP servers, Claude tricks, developer resources |
| `wishlist` | Wishlist | 🛒 | Products to buy, pricing, shopping links, sponsored content |
| `quotes` | Quotes | 💬 | Inspiring quotes, wisdom, motivational content, mindset |
| `food` | Food & Restaurants | 🍽️ | Restaurants, recipes, food content, dining recommendations |
| `travel` | Travel | ✈️ | Travel destinations, itineraries, hotels, tips |
| `custom` | Custom | 📦 | Fallback for uncategorized content |

**Routing logic:**

1. Build a prompt: "Here are the available agents and their descriptions. Given this content summary, which agent fits best? If none fit with >60% confidence, say 'new'."
2. Claude returns `{agent_slug: "...", confidence: 0.85}` or `{agent_slug: "new", confidence: 0.0}`
3. If "new": call `spawn_agent()` which asks Claude to invent a new agent definition
4. Threshold: 0.60 confidence to match; below that → spawn new or fallback to "custom"

**Backward compatibility:**

- The 6 Python agent files (`ai_tools.py`, etc.) are kept but their `process()` logic is absorbed into the factory's `process_with_agent()` via their extraction schemas stored in DB
- `agents/__init__.py` `get_agent()` is updated to return a factory-backed agent shim
- `app.py` `_FOLDERS` dict is rebuilt dynamically from `db.get_agent_definitions()`

### Data flow for existing content

Items already in DB with folder names matching old slugs continue to work — slugs are preserved.

---

## 2. Clipboard-First Output

### Design

New file: **`instaagent/clipboard_output.py`**

- `format_for_clipboard(agent_def: AgentDefinition, extracted_data: dict, item: dict) → str`: renders the agent's `output_template` with extracted data
- `copy_to_clipboard(text: str) → bool`: uses `pyperclip` (cross-platform), falls back to `pbcopy` on macOS
- Built-in format templates per starter agent slug (stored in `output_template` column):
  - `ai_tools`: `{tool_name}\n{description}\nInstall: {install_command}\n{github_url}`
  - `wishlist`: `{name}\t{price}\t{link}` (tab-separated, Excel-ready)
  - `quotes`: `"{quote_text}" — {author}`
  - `food`: `{restaurant_name} | {cuisine} | {location}`
  - `travel`: `{destination} | {place_type}\n{url}`
  - `custom`: `{title}\n{description}\n{source_url}`
- For dynamically spawned agents: factory generates an `output_template` during `spawn_agent()`

**`app.py` changes:**

- Add `output_mode` config field: `"copy_and_save"` (default), `"copy_only"`, `"save_only"`
- After step 6 (agent processing), call `clipboard_output.format_for_clipboard()` and copy if mode includes "copy"
- Notification subtitle changes to "Copied to clipboard — paste anywhere" when mode includes "copy"
- Add **"Output Mode"** submenu to Settings: three radio-style items
- Add **"Recent Clips"** submenu (last 10 processed items, click to re-copy)

**`output_mode` persistence:** stored in `~/.instaagent/config.yaml` via the existing `Config` dataclass (new field `output_mode: str = "copy_and_save"`).

**`output_template` format:** Python `str.format_map()` with `{field_name}` placeholders matching keys in `extracted_data` plus `{title}`, `{source_url}`, `{description}` from the item row.

**Dependency addition:** `pyperclip>=1.8.2` added to `requirements.txt`

---

## 3. Logo and Agent Icons

### Assets structure

```
assets/
  logo.svg              # 512×512 main logo
  menubar_icon.svg      # 16×16 simplified version
  menubar_icon.png      # 16×16 PNG (for rumps)
  agents/
    ai_tools.svg        # circuit/chip
    wishlist.svg        # shopping bag + star
    quotes.svg          # quotation marks
    food.svg            # fork + knife
    travel.svg          # compass
    custom.svg          # puzzle piece
    factory.svg         # gear/cog for the factory itself
```

### Design language

- **Gradient:** purple `#8B5CF6` → blue `#3B82F6` (left-to-right or radial)
- **Style:** clean geometric, rounded corners, single-path where possible
- **Main logo concept:** stylized bookmark/save icon with a neural-network dot pattern overlaid — suggests "smart saving"
- **All icons:** 48×48 viewBox, gradient fill, suitable for display at 16–512px

### Menubar PNG generation

`assets/menubar_icon.png` is generated directly as a 32×32 PNG using Pillow (no cairosvg dependency). The SVG is the canonical source; the PNG is committed alongside it for `rumps` consumption.

---

## 4. Web Dashboard Updates

- **Agents page** (`/agents`): lists all agent definitions with name, icon, item count, edit/rename/delete controls
- **Item detail** (`/item/<id>`): shows which agent processed it and the clipboard output preview
- `FOLDER_ICONS` in `dashboard.py` rebuilt from `db.get_agent_definitions()` dynamically

---

## Non-goals / out of scope

- User-facing agent schema editor UI (rename/delete only in v0.2)
- Agent merging or splitting
- Cloud sync of agent definitions
- Per-item agent reassignment

---

## File change summary

| File | Change |
|------|--------|
| `instaagent/agent_factory.py` | **New** — core factory class |
| `instaagent/clipboard_output.py` | **New** — clipboard formatting |
| `instaagent/database.py` | Add `agent_definitions` table + CRUD methods |
| `instaagent/app.py` | Use factory for routing; add clipboard + output mode menu |
| `instaagent/categorizer.py` | Retired (kept as dead code with deprecation comment) |
| `instaagent/agents/__init__.py` | Thin bridge to factory |
| `instaagent/web/dashboard.py` | Dynamic folder icons; new /agents route |
| `requirements.txt` | Add `pyperclip` |
| `assets/logo.svg` | **New** |
| `assets/menubar_icon.svg` | **New** |
| `assets/menubar_icon.png` | **New** |
| `assets/agents/*.svg` | **New** (7 icons) |
