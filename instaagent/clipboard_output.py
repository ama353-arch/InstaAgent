"""Clipboard-first output for InstaAgent — format and copy processed content."""

import subprocess
from typing import Optional


# ---------------------------------------------------------------------------
# Fallback output templates used when an agent_def has no output_template
# ---------------------------------------------------------------------------

_DEFAULT_TEMPLATES: dict[str, str] = {
    "ai_tools": (
        "{tool_name}\n"
        "{description}\n"
        "GitHub: {github_url}\n"
        "Install: {install_command}"
    ),
    "wishlist": "{product_name}\t{estimated_price}\t{purchase_url}",
    "quotes":   '"{quote_text}"\n— {author}',
    "food":     "{restaurant_name} · {cuisine_type} · {location}",
    "travel":   "{destination_name} · {country}\n{source_url}",
    "custom":   "{title}\n{description}\n{source_url}",
}

_GENERIC_TEMPLATE = "{title}\n{description}\n{source_url}"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def format_for_clipboard(
    agent_def: dict,
    extracted_data: dict,
    item: dict,
) -> str:
    """Render the agent's output_template with extracted + item data.

    Falls back to the built-in template for the agent's slug, then to a
    generic title/description/url template.

    All {placeholders} that are missing or None are replaced with an empty
    string so the output is always clean.
    """
    slug = agent_def.get("slug", "custom")

    # Pick template: agent_def first, then hardcoded defaults, then generic
    template: str = (
        agent_def.get("output_template")
        or _DEFAULT_TEMPLATES.get(slug, "")
        or _GENERIC_TEMPLATE
    )

    # Build the substitution context
    ctx: dict = {}
    ctx.update({k: "" if v is None else str(v) for k, v in extracted_data.items()})
    ctx.update({
        "title":       str(item.get("title") or ""),
        "description": str(item.get("description") or ""),
        "source_url":  str(item.get("source_url") or ""),
        "folder":      str(item.get("folder") or slug),
    })

    try:
        return template.format_map(_DefaultDict(ctx))
    except Exception:
        # If the template is broken, emit a safe fallback
        return "\n".join(filter(None, [
            ctx.get("title"),
            ctx.get("description"),
            ctx.get("source_url"),
        ]))


def copy_to_clipboard(text: str) -> bool:
    """Copy *text* to the system clipboard.

    Tries pyperclip first (cross-platform); falls back to pbcopy on macOS.
    Returns True on success.
    """
    if not text:
        return False

    # Primary: pyperclip
    try:
        import pyperclip  # type: ignore
        pyperclip.copy(text)
        return True
    except Exception:
        pass

    # Fallback: macOS pbcopy
    try:
        subprocess.run(
            ["pbcopy"],
            input=text.encode("utf-8"),
            check=True,
            timeout=3,
        )
        return True
    except Exception:
        return False


def preview_text(text: str, max_len: int = 60) -> str:
    """Return a truncated single-line preview of *text* for notifications."""
    if not text:
        return ""
    single = text.replace("\n", " ").replace("\t", " ")
    single = " ".join(single.split())   # collapse whitespace
    if len(single) <= max_len:
        return single
    return single[:max_len - 1] + "…"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

class _DefaultDict(dict):
    """dict subclass that returns '' for missing keys in str.format_map()."""

    def __missing__(self, key: str) -> str:
        return ""
