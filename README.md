# InstaAgent 🤖

![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue?logo=python&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![macOS](https://img.shields.io/badge/platform-macOS-lightgrey?logo=apple)
![Status: Alpha](https://img.shields.io/badge/status-alpha-orange)

**Paste an Instagram URL → AI analysis → smart folders → web dashboard.**

InstaAgent is a macOS menu bar app that sits quietly in your menu bar, waiting for Instagram URLs. Drop in a link and it automatically downloads the content, runs it through Claude or GPT-4, categorizes it into a smart folder, and surfaces everything in a clean Notion-style dashboard at [http://localhost:5757](http://localhost:5757).

---

## Features

- **macOS menu bar integration** — always one click away, powered by [rumps](https://github.com/jaredks/rumps)
- **Smart folder auto-categorization** — AI routes content into purpose-built folders:
  - 🤖 AI Tools — GitHub repos, MCP servers, developer tools
  - 🛒 Wishlist — products and items to buy
  - 💬 Quotes — inspiring quotes and wisdom
  - 🍽️ Food & Restaurants — recipes, restaurant finds, food content
  - ✈️ Travel — destinations, tips, travel inspiration
  - 📦 Custom — everything else
- **Video transcription** — audio extracted and transcribed with OpenAI Whisper
- **Image & video analysis** — content understood with Claude Vision or GPT-4 Vision
- **Local SQLite database** — your data, on your machine, no cloud required
- **Notion-style web dashboard** — browse, search, filter, and tag all your saved content at `http://localhost:5757`
- **Export to CSV / Markdown** — take your data wherever you need it
- **Learned patterns** — InstaAgent gets smarter the more you use it

---

## Installation

### Quick start

```bash
# Clone the repo
git clone https://github.com/instaagent/instaagent.git
cd instaagent

# Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Install the package
pip install -e .

# Run
instaagent
```

### Automated installer

```bash
bash install.sh
```

`install.sh` creates a virtual environment, installs all dependencies, and optionally adds InstaAgent to your macOS Login Items.

---

## Configuration

InstaAgent stores its configuration in `~/.instaagent/config.yaml`.
The file is created automatically on first run with sensible defaults.

### Example `~/.instaagent/config.yaml`

```yaml
# InstaAgent Configuration
# Edit this file or set environment variables (ANTHROPIC_API_KEY, OPENAI_API_KEY)

ai:
  provider: anthropic          # 'anthropic' or 'openai'
  anthropic_api_key: ""        # Get from https://console.anthropic.com
  openai_api_key: ""           # Get from https://platform.openai.com (needed for Whisper)
  model: claude-opus-4-6       # Claude model used for analysis
  whisper_model: whisper-1     # OpenAI Whisper model for transcription

paths:
  downloads: ~/.instaagent/downloads   # Where downloaded media is stored
  db: ~/.instaagent/instaagent.db      # SQLite database path

web:
  host: 127.0.0.1   # Dashboard host (127.0.0.1 = local only)
  port: 5757        # Dashboard port — http://localhost:5757

folders:
  ai_tools_auto_install: false  # Automatically act on AI tool posts (true/false)

notifications:
  enabled: true  # macOS notifications on download completion

processing:
  max_retries: 3                      # Retry attempts for failed downloads
  download_timeout: 60                # Download timeout in seconds
  category_confidence_threshold: 0.5  # Minimum AI confidence to accept a category
```

### Environment variable overrides

You can set API keys without editing the YAML file:

```bash
export ANTHROPIC_API_KEY="your-key-here"
export OPENAI_API_KEY="sk-your-key-here"
```

Environment variables always take precedence over `config.yaml`.

---

## API Key Setup

### Anthropic (Claude)

1. Go to [https://console.anthropic.com](https://console.anthropic.com)
2. Create an account or sign in
3. Navigate to **API Keys** and create a new key
4. Set it in `~/.instaagent/config.yaml` or via `export ANTHROPIC_API_KEY="your-key"`

Claude powers content analysis and smart categorization.

### OpenAI (Whisper)

1. Go to [https://platform.openai.com](https://platform.openai.com)
2. Navigate to **API Keys** and create a new key
3. Set it in `config.yaml` or via `export OPENAI_API_KEY="sk-your-key"`

OpenAI Whisper is used for video audio transcription. If you only want image analysis, you can skip this.

---

## Usage Guide

### Menu bar

After launching InstaAgent, a 📸 icon appears in your macOS menu bar.

| Action | How |
|--------|-----|
| Save a post | Click the menu bar icon → **Paste URL** → paste the Instagram link |
| Open dashboard | Click the menu bar icon → **Open Dashboard** |
| View recent saves | Click the menu bar icon → **Recent Items** |
| Quit | Click the menu bar icon → **Quit InstaAgent** |

### Web dashboard (`http://localhost:5757`)

The dashboard gives you a full view of everything InstaAgent has saved:

- **All Items** — sortable, filterable feed of every saved post
- **Folders** — sidebar navigation between smart folders
- **Search** — full-text search across titles, descriptions, and tags
- **Tag cloud** — browse content by AI-generated tags
- **Export** — download your library as CSV or Markdown

### Command-line interface

```bash
# Save a URL from the terminal
instaagent save https://www.instagram.com/p/CxaBcDefGh/

# List recent items
instaagent list --limit 20

# Search
instaagent search "pasta recipe"

# Start the web dashboard only
instaagent web

# Show stats
instaagent stats
```

---

## Folder Descriptions

| Folder | Icon | Purpose |
|--------|------|---------|
| AI & Claude Tools | 🤖 | GitHub repos, MCP servers, Claude integrations, developer tools |
| Wishlist | 🛒 | Products, fashion, gadgets, anything you want to buy |
| Quotes | 💬 | Motivational quotes, wisdom, affirmations |
| Food & Restaurants | 🍽️ | Recipes, restaurant recommendations, food photography |
| Travel | ✈️ | Destinations, travel tips, hotel and activity recommendations |
| Custom | 📦 | Content that doesn't fit elsewhere, or manually placed items |

---

## Directory Layout

```
~/InstaAgent/
├── instaagent/
│   ├── __init__.py       — package metadata
│   ├── app.py            — menu bar app + CLI entry point
│   ├── config.py         — configuration management
│   ├── database.py       — SQLite data layer
│   ├── downloader.py     — yt-dlp wrapper for Instagram downloads
│   ├── analyzer.py       — Claude/OpenAI content analysis
│   ├── categorizer.py    — AI-powered smart folder routing
│   ├── transcriber.py    — Whisper audio transcription
│   └── web/
│       ├── server.py     — Flask dashboard server
│       ├── templates/    — Jinja2 HTML templates
│       └── static/       — CSS, JS assets
├── tests/
│   ├── __init__.py
│   └── test_processor.py — unit tests
├── requirements.txt
├── setup.py
├── install.sh
├── LICENSE
└── README.md

~/.instaagent/             — user data (gitignored)
├── config.yaml
├── instaagent.db
└── downloads/
```

---

## Running Tests

```bash
# From the repo root
python -m pytest tests/ -v

# Or with unittest directly
python -m unittest discover tests/ -v
```

---

## Contributing

Contributions are welcome! Here's how to get started:

1. Fork the repository
2. Create a feature branch: `git checkout -b feature/my-feature`
3. Make your changes with tests
4. Run the test suite: `python -m pytest tests/ -v`
5. Submit a pull request

Please follow these guidelines:

- Write tests for new features
- Keep functions focused and documented
- Use type hints throughout
- Format with `black` and lint with `ruff`

---

## License

MIT License — see [LICENSE](LICENSE) for details.

Copyright (c) 2025 InstaAgent Contributors
