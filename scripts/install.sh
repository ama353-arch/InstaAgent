#!/usr/bin/env bash
# InstaAgent Installer
# Run from the repo root:  bash scripts/install.sh
# Or pipe from the web:    curl -fsSL <URL> | bash
#
# What this script does:
#   1. Verifies macOS + Python 3.9+
#   2. Creates ~/.instaagent/{downloads,venv}
#   3. Creates a virtualenv and installs InstaAgent from source
#   4. Writes a default ~/.instaagent/config.yaml if one doesn't exist
#   5. Optionally launches InstaAgent immediately

set -euo pipefail

# ---------------------------------------------------------------------------
# ANSI colours (disabled automatically when stdout is not a tty)
# ---------------------------------------------------------------------------
if [[ -t 1 ]]; then
    RED='\033[0;31m'
    GREEN='\033[0;32m'
    YELLOW='\033[1;33m'
    BLUE='\033[0;34m'
    BOLD='\033[1m'
    NC='\033[0m'
else
    RED='' GREEN='' YELLOW='' BLUE='' BOLD='' NC=''
fi

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

info()    { echo -e "${BLUE}→ ${*}${NC}"; }
success() { echo -e "${GREEN}✓ ${*}${NC}"; }
warn()    { echo -e "${YELLOW}⚠  ${*}${NC}"; }
die()     {
    echo -e "${RED}✗ ${*}${NC}" >&2
    exit 1
}

# Print a horizontal rule
hr() { echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"; }

# ---------------------------------------------------------------------------
# Banner
# ---------------------------------------------------------------------------
echo ""
echo -e "${BOLD}🤖  InstaAgent Installer${NC}"
hr
echo ""

# ---------------------------------------------------------------------------
# 1. macOS check
# ---------------------------------------------------------------------------
info "Checking operating system…"
if [[ "$(uname -s)" != "Darwin" ]]; then
    die "InstaAgent requires macOS. Detected: $(uname -s)"
fi
success "macOS $(sw_vers -productVersion) detected"

# ---------------------------------------------------------------------------
# 2. Python version check (≥ 3.9)
# ---------------------------------------------------------------------------
info "Checking Python version…"

# Prefer python3 from PATH; also try common pyenv/Homebrew locations
PYTHON_CMD=""
for candidate in python3 python3.12 python3.11 python3.10 python3.9; do
    if command -v "$candidate" &>/dev/null; then
        PYTHON_CMD="$candidate"
        break
    fi
done

if [[ -z "$PYTHON_CMD" ]]; then
    die "Python 3 not found.\nInstall from https://python.org or via Homebrew: brew install python"
fi

# Parse major.minor from the chosen interpreter
PYTHON_VERSION="$("$PYTHON_CMD" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
PYTHON_MAJOR="${PYTHON_VERSION%%.*}"
PYTHON_MINOR="${PYTHON_VERSION##*.}"

if [[ "$PYTHON_MAJOR" -lt 3 ]] || { [[ "$PYTHON_MAJOR" -eq 3 ]] && [[ "$PYTHON_MINOR" -lt 9 ]]; }; then
    die "Python 3.9+ required. Found Python ${PYTHON_VERSION} at $(command -v "$PYTHON_CMD").\nInstall a newer version from https://python.org or use pyenv."
fi

success "Python ${PYTHON_VERSION} at $(command -v "$PYTHON_CMD")"

# ---------------------------------------------------------------------------
# 3. Locate repo root
# ---------------------------------------------------------------------------
# Works whether the script is run directly (BASH_SOURCE is set) or piped
# through bash (BASH_SOURCE is empty / unavailable).
if [[ -n "${BASH_SOURCE[0]:-}" ]]; then
    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    REPO_DIR="$(dirname "$SCRIPT_DIR")"
else
    # Piped execution — try the current working directory
    REPO_DIR="$(pwd)"
fi

if [[ ! -f "$REPO_DIR/setup.py" ]]; then
    die "Cannot find InstaAgent source (setup.py not found at $REPO_DIR).\nRun this script from the repository root:\n  bash scripts/install.sh"
fi

success "Source directory: $REPO_DIR"

# ---------------------------------------------------------------------------
# 4. Create ~/.instaagent directories
# ---------------------------------------------------------------------------
INSTAAGENT_DIR="$HOME/.instaagent"
VENV_DIR="$INSTAAGENT_DIR/venv"
CONFIG_FILE="$INSTAAGENT_DIR/config.yaml"
DOWNLOADS_DIR="$INSTAAGENT_DIR/downloads"

echo ""
info "Creating ~/.instaagent directory structure…"
mkdir -p "$INSTAAGENT_DIR" "$DOWNLOADS_DIR"
success "~/.instaagent/ ready"

# ---------------------------------------------------------------------------
# 5. (Re-)create virtualenv
# ---------------------------------------------------------------------------
echo ""
info "Setting up virtual environment at ~/.instaagent/venv/ …"

# If an existing venv's Python is wrong (e.g. outdated), recreate it
if [[ -d "$VENV_DIR" ]]; then
    VENV_PYTHON="$VENV_DIR/bin/python"
    if [[ -x "$VENV_PYTHON" ]]; then
        VENV_VER="$("$VENV_PYTHON" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo "0.0")"
        VENV_MAJOR="${VENV_VER%%.*}"
        VENV_MINOR="${VENV_VER##*.}"
        if [[ "$VENV_MAJOR" -lt 3 ]] || { [[ "$VENV_MAJOR" -eq 3 ]] && [[ "$VENV_MINOR" -lt 9 ]]; }; then
            warn "Existing venv uses Python ${VENV_VER} (too old). Recreating…"
            rm -rf "$VENV_DIR"
        fi
    else
        warn "Existing venv is broken. Recreating…"
        rm -rf "$VENV_DIR"
    fi
fi

if [[ ! -d "$VENV_DIR" ]]; then
    "$PYTHON_CMD" -m venv "$VENV_DIR"
fi
success "Virtual environment ready"

# Activate for the remainder of the script
# shellcheck source=/dev/null
source "$VENV_DIR/bin/activate"

# ---------------------------------------------------------------------------
# 6. Upgrade pip, wheel, setuptools quietly
# ---------------------------------------------------------------------------
echo ""
info "Upgrading pip / setuptools / wheel…"
pip install --upgrade pip setuptools wheel -q
success "pip $(pip --version | awk '{print $2}') ready"

# ---------------------------------------------------------------------------
# 7. Install InstaAgent from source
# ---------------------------------------------------------------------------
echo ""
info "Installing InstaAgent from source ($REPO_DIR)…"

# editable install so local changes are reflected immediately
if pip install -e "$REPO_DIR" -q; then
    success "InstaAgent installed"
else
    # Verbose retry so the user can see what failed
    warn "Silent install failed — retrying with verbose output…"
    pip install -e "$REPO_DIR"
    # If this also fails, set -e will abort the script
fi

# Sanity-check the entry point is available
if ! command -v instaagent &>/dev/null; then
    die "'instaagent' command not found after install. Check that $VENV_DIR/bin is on PATH."
fi
success "Entry point: $(command -v instaagent)"

# ---------------------------------------------------------------------------
# 8. Write default config.yaml (skipped if it already exists)
# ---------------------------------------------------------------------------
echo ""
info "Setting up configuration…"

if [[ -f "$CONFIG_FILE" ]]; then
    warn "Config already exists — skipping creation:  $CONFIG_FILE"
else
    cat > "$CONFIG_FILE" << 'EOF'
# InstaAgent Configuration
# Edit this file to configure InstaAgent.
# API keys can also be supplied via environment variables:
#   ANTHROPIC_API_KEY, OPENAI_API_KEY, INSTAAGENT_AI_PROVIDER

ai:
  # AI backend: 'anthropic' (Claude, default) or 'openai' (GPT-4)
  provider: anthropic

  # Get your key from https://console.anthropic.com
  anthropic_api_key: ""

  # Get your key from https://platform.openai.com
  # Also used for Whisper audio transcription regardless of AI provider.
  openai_api_key: ""

  # Claude model (used when provider = anthropic)
  model: claude-opus-4-6

  # OpenAI Whisper model (used for video transcription)
  whisper_model: whisper-1

paths:
  # Where downloaded media files are stored
  downloads: ~/.instaagent/downloads

  # SQLite database path
  db: ~/.instaagent/instaagent.db

web:
  # Web dashboard bind address (127.0.0.1 = localhost only; 0.0.0.0 = all interfaces)
  host: 127.0.0.1
  # Web dashboard port — open http://localhost:5757 in your browser
  port: 5757

folders:
  # Set to true to let InstaAgent automatically act on AI-tool posts
  # (install MCP servers, clone repos, etc.) without prompting first.
  ai_tools_auto_install: false

notifications:
  # Show macOS notifications when an item is saved or an error occurs
  enabled: true

processing:
  # Retry failed downloads up to this many times
  max_retries: 3
  # Seconds before a download attempt is aborted
  download_timeout: 60
  # Minimum AI confidence score to auto-accept a category (0.0 – 1.0).
  # Below this value the app will ask you to confirm the folder.
  category_confidence_threshold: 0.5
EOF
    success "Config written to ~/.instaagent/config.yaml"
fi

# ---------------------------------------------------------------------------
# 9. API key reminder (non-fatal)
# ---------------------------------------------------------------------------
echo ""
# Check whether either key is populated
ANTHROPIC_CONFIGURED=false
OPENAI_CONFIGURED=false

if grep -q 'anthropic_api_key:' "$CONFIG_FILE" 2>/dev/null; then
    KEY_LINE="$(grep 'anthropic_api_key:' "$CONFIG_FILE" | head -1)"
    KEY_VALUE="${KEY_LINE#*:}"
    KEY_VALUE="$(echo "$KEY_VALUE" | tr -d ' "'\'')')"
    [[ -n "$KEY_VALUE" ]] && ANTHROPIC_CONFIGURED=true
fi

if [[ "${ANTHROPIC_API_KEY:-}" != "" ]]; then
    ANTHROPIC_CONFIGURED=true
fi

if [[ "$ANTHROPIC_CONFIGURED" == "false" ]]; then
    warn "No Anthropic API key found."
    warn "Add it to ~/.instaagent/config.yaml or set the ANTHROPIC_API_KEY env var."
fi

# ---------------------------------------------------------------------------
# 10. Print summary
# ---------------------------------------------------------------------------
echo ""
hr
echo -e "${BOLD}${GREEN}Installation complete!${NC}"
hr
echo ""
echo -e "${BOLD}Next steps:${NC}"
echo ""
echo -e "  1. Add your API key to ${YELLOW}~/.instaagent/config.yaml${NC}:"
echo -e "     ${BLUE}nano ~/.instaagent/config.yaml${NC}"
echo ""
echo -e "  2. Launch InstaAgent:"
echo -e "     ${BLUE}source ~/.instaagent/venv/bin/activate${NC}"
echo -e "     ${BLUE}instaagent${NC}"
echo ""
echo -e "  3. Open the web dashboard:"
echo -e "     ${BLUE}http://localhost:5757${NC}"
echo ""
echo -e "  4. Click ${BOLD}🤖${NC} in the menu bar → 📋 Paste Instagram URL"
echo ""
hr
echo ""

# ---------------------------------------------------------------------------
# 11. Optional immediate launch
# ---------------------------------------------------------------------------
# Skip the prompt when stdin is not a terminal (piped install).
if [[ -t 0 ]]; then
    read -r -p "Start InstaAgent now? [y/N] " _response
    echo ""
    if [[ "${_response:-}" =~ ^[Yy]$ ]]; then
        echo -e "${GREEN}Starting InstaAgent…${NC}"
        # Activate again so the launched process inherits the venv
        source "$VENV_DIR/bin/activate"
        # Detach completely from the terminal so closing the shell doesn't stop the app
        nohup instaagent > "$INSTAAGENT_DIR/instaagent.log" 2>&1 &
        INSTAAGENT_PID=$!
        echo -e "${GREEN}✓ InstaAgent started (PID ${INSTAAGENT_PID}).${NC}"
        echo -e "  Look for ${BOLD}🤖${NC} in your menu bar."
        echo -e "  Logs: ${BLUE}~/.instaagent/instaagent.log${NC}"
        echo ""
    fi
fi
