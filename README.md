# InstaAgent

![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue?logo=python&logoColor=white)
![Swift 5.9+](https://img.shields.io/badge/swift-5.9%2B-orange?logo=swift&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Platform: macOS](https://img.shields.io/badge/platform-macOS%2013%2B-lightgrey?logo=apple)
![Status: Alpha](https://img.shields.io/badge/status-alpha-orange)

**Paste an Instagram URL — AI analysis — smart agent routing — web dashboard.**

InstaAgent is a macOS menu bar application that watches your clipboard for Instagram URLs. Drop in a link and it automatically downloads the content, runs it through Claude AI, routes it to a purpose-built agent (AI tools, wishlist, food, travel, quotes, and more), and surfaces everything in a Notion-style dashboard at `http://localhost:5757`.

---

## Features

- **macOS menu bar integration** — one-click URL submission via clipboard, powered by [rumps](https://github.com/jaredks/rumps)
- **Native Swift companion app** — SwiftUI popover with URL input, processing status, and recent-items feed
- **Agent factory** — dynamic agent system that routes content to purpose-built agents; can spawn new agents on demand by asking Claude to invent one
- **Clipboard-first workflow** — copy an Instagram URL, click Paste URL; macOS notifications replace modal dialogs throughout
- **Smart agent categories:**
  - AI & Claude Tools — GitHub repos, MCP servers, developer tools
  - Wishlist — products and items to buy
  - Quotes — inspiring quotes and wisdom
  - Food & Restaurants — recipes, restaurant finds, food content
  - Travel — destinations, tips, travel inspiration
  - Custom — everything else, or manually placed items
- **Structured AI extraction** — each agent has a typed extraction schema; Claude returns structured JSON, not raw text
- **Video transcription** — audio extracted and transcribed with OpenAI Whisper
- **Image and video analysis** — Claude Vision understands content at a semantic level
- **Local SQLite database** — your data stays on your machine, no cloud sync required
- **Notion-style web dashboard** — browse, search, filter, and tag all saved content at `http://localhost:5757`
- **Export to CSV / Markdown** — portable data, no lock-in

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Menu bar app (Python) | [rumps](https://github.com/jaredks/rumps) |
| Menu bar app (Swift) | SwiftUI + AppKit, Swift Package Manager |
| AI analysis | Anthropic Claude (claude-opus-4-6 default) |
| Audio transcription | OpenAI Whisper |
| Media download | [yt-dlp](https://github.com/yt-dlp/yt-dlp) |
| Web dashboard | Flask + Jinja2 |
| Database | SQLite (via Python stdlib) |
| Configuration | PyYAML |

---

## Installation

### Prerequisites

- macOS 13 Ventura or later
- Python 3.9+
- An [Anthropic API key](https://console.anthropic.com) (required)
- An [OpenAI API key](https://platform.openai.com) (optional — only needed for Whisper transcription)

### Quick start

```bash
# Clone the repo
git clone https://github.com/aananthandey/InstaAgent.git
cd InstaAgent

# Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Install the package in editable mode
pip install -e .

# Set your API key
export ANTHROPIC_API_KEY="your-key-here"

# Launch
./run.sh          # menu bar app (background, logs to /tmp/instaagent_py.log)
# — or —
python3 -m instaagent.app   # foreground
```

---

## Configuration

InstaAgent stores its configuration in `~/.instaagent/config.yaml`, created automatically on first run.

```yaml
ai:
  provider: anthropic          # 'anthropic' or 'openai'
  anthropic_api_key: ""        # or set ANTHROPIC_API_KEY env var
  openai_api_key: ""           # or set OPENAI_API_KEY env var
  model: claude-opus-4-6
  whisper_model: whisper-1

paths:
  downloads: ~/.instaagent/downloads
  db: ~/.instaagent/instaagent.db

web:
  host: 127.0.0.1
  port: 5757

folders:
  ai_tools_auto_install: false

notifications:
  enabled: true

processing:
  max_retries: 3
  download_timeout: 60
  category_confidence_threshold: 0.5
```

Environment variables (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`) always take precedence over `config.yaml`.

---

## Usage

### Menu bar (Python app)

After launching, a camera icon appears in the macOS menu bar.

| Action | How |
|--------|-----|
| Save a post | Copy an Instagram URL → click menu bar icon → **Paste URL** |
| Open dashboard | Click menu bar icon → **Open Dashboard** |
| View recent saves | Click menu bar icon → **Recent Items** |
| Quit | Click menu bar icon → **Quit InstaAgent** |

All feedback (errors, status) is delivered via macOS system notifications — no modal dialogs.

### Native Swift app (`InstaAgentApp/`)

A SwiftUI companion app that lives in the menu bar and provides:
- URL input field with a Run button
- Live processing indicator
- Recent items feed with success/failure status badges
- One-click dashboard button (`http://localhost:5757`)

Build with Swift Package Manager:

```bash
cd InstaAgentApp
swift build -c release
```

### Web dashboard (`http://localhost:5757`)

- **All Items** — sortable, filterable feed of every saved post
- **Agents sidebar** — navigate by agent / smart folder
- **Full-text search** — across titles, descriptions, and AI-extracted fields
- **Tag cloud** — browse content by AI-generated tags
- **Export** — CSV or Markdown

### Command-line interface

```bash
python3 -m instaagent.app save https://www.instagram.com/p/CxaBcDefGh/
python3 -m instaagent.app list --limit 20
python3 -m instaagent.app search "pasta recipe"
python3 -m instaagent.app stats
```

---

## Agent Factory

The agent factory is the core routing layer (`instaagent/agent_factory.py`). It replaces a static categorizer with a dynamic system:

1. **Route** — given processed content, ask Claude to match against known agent definitions (cosine similarity over embedding + LLM re-rank)
2. **Extract** — run the matched agent's typed extraction schema against the content to produce structured JSON
3. **Spawn** — if no agent matches with sufficient confidence, ask Claude to invent a new agent definition, persist it, and process the item

Agent definitions are stored in SQLite and editable at runtime. Starter agents (AI tools, wishlist, food, travel, quotes) are seeded on first run.

---

## Directory Layout

```
InstaAgent/
├── instaagent/               — core Python package
│   ├── app.py                — menu bar app + entry point (rumps)
│   ├── agent_factory.py      — dynamic agent routing and spawning
│   ├── clipboard_output.py   — clipboard write helpers
│   ├── categorizer.py        — legacy static categorizer (deprecated)
│   ├── config.py             — configuration management
│   ├── database.py           — SQLite data layer + agent definitions
│   ├── fetcher.py            — yt-dlp wrapper for Instagram downloads
│   ├── processor.py          — Claude Vision + Whisper analysis pipeline
│   └── agents/               — per-agent extraction logic
│       ├── base_agent.py
│       ├── ai_tools.py
│       ├── wishlist.py
│       ├── food.py
│       ├── travel.py
│       ├── quotes.py
│       └── custom.py
│   └── web/                  — Flask dashboard
│       ├── dashboard.py
│       ├── templates/
│       └── static/
├── InstaAgentApp/            — native Swift menu bar companion
│   ├── Package.swift
│   └── Sources/InstaAgentApp/
│       └── main.swift        — SwiftUI popover app
├── assets/                   — SVG logo, agent icons
├── docs/                     — design specs
├── tests/
│   └── test_processor.py
├── run.sh                    — launch script (Python app, background)
├── requirements.txt
├── setup.py
└── LICENSE
```

---

## Running Tests

```bash
python -m pytest tests/ -v
```

---

## License

MIT License — see [LICENSE](LICENSE) for details.

Copyright (c) 2026 Aananth Andey
