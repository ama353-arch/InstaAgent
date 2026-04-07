"""
Categorizer — DEPRECATED as of v0.2.

All content routing is now handled by AgentFactory (instaagent/agent_factory.py),
which replaced the static keyword+hint approach with a fully dynamic Claude-powered
system.  This module is kept as a reference and for any code that still imports
it directly, but it is no longer called from the main pipeline.
"""

from typing import Tuple

FOLDER_KEYWORDS: dict[str, list[str]] = {
    'ai_tools': [
        'claude', 'chatgpt', 'openai', 'anthropic', 'llm', 'gpt', 'gemini',
        'mcp', 'model context protocol', 'prompt', 'github', 'repo', 'repository',
        'api', 'tool', 'plugin', 'extension', 'cursor', 'copilot', 'ai agent',
        'machine learning', 'neural', 'transformer', 'hugging face', 'langchain',
        'rag', 'fine-tuning', 'inference', 'token', 'embedding', 'vector',
        'whisper', 'dall-e', 'stable diffusion', 'midjourney', 'automation',
        'n8n', 'make.com', 'zapier', 'claude code', 'vscode', 'cursor ide',
        'ai coding', 'code assistant', 'copilot', 'devin', 'software agent'
    ],
    'wishlist': [
        'buy', 'purchase', 'price', '$', 'usd', 'eur', 'gbp', 'shop', 'order',
        'amazon', 'link in bio', 'sale', 'discount', 'review', 'unboxing',
        'product', 'brand', 'collab', 'sponsored', 'ad', 'gifted', 'affiliate',
        'checkout', 'cart', 'shipping', 'available now', 'drops', 'limited edition',
        'must have', 'obsessed', 'game changer', 'worth it'
    ],
    'quotes': [
        '"', '\u201c', '\u201d', 'quote', 'said', 'wisdom', 'inspiration', 'motivat',
        'mindset', 'philosophy', 'lesson', 'advice', 'reminder', 'mantra',
        'affirmation', 'perspective', 'truth', 'life lesson', 'words of wisdom',
        'deep', 'profound', 'think about', 'reflect', 'grow', 'mindfulness'
    ],
    'food': [
        'recipe', 'restaurant', 'food', 'eat', 'cook', 'chef', 'dish', 'meal',
        'cuisine', 'delicious', 'yummy', 'tasty', 'dinner', 'lunch', 'breakfast',
        'brunch', 'cafe', 'bar', 'menu', 'ingredient', 'flavor', 'taste',
        'michelin', 'foodie', 'gastronomy', 'pastry', 'bake', 'grill', 'sauté',
        'street food', 'fine dining', 'homemade', 'kitchen', 'plate', 'portion'
    ],
    'travel': [
        'travel', 'destination', 'hotel', 'flight', 'trip', 'vacation', 'holiday',
        'explore', 'adventure', 'city', 'country', 'beach', 'mountain', 'island',
        'visit', 'tour', 'itinerary', 'passport', 'visa', 'backpack', 'hostel',
        'airbnb', 'tourist', 'local', 'hidden gem', 'bucket list', 'wanderlust',
        'jet lag', 'layover', 'airport', 'landmark', 'museum', 'culture', 'views'
    ],
}

FOLDER_DISPLAY_NAMES: dict[str, str] = {
    'ai_tools': 'AI Tools',
    'wishlist': 'Wishlist',
    'quotes': 'Quotes',
    'food': 'Food & Restaurants',
    'travel': 'Travel',
    'custom': 'Custom',
}

# Weight constants — must sum to 1.0
_AI_WEIGHT: float = 0.6
_KW_WEIGHT: float = 0.4

# Minimum combined confidence to accept a named folder; below this → 'custom'
_MIN_CONFIDENCE: float = 0.35

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def categorize(processed_data: dict, content_data: dict) -> tuple[str, float]:
    """Determine the best smart folder for the content.

    Algorithm:
    1. Convert AI's category_hint + category_confidence into per-folder scores.
    2. Run keyword matching on all available text.
    3. Combine scores: AI * 0.6 + keyword * 0.4.
    4. Pick the folder with the highest combined score.
    5. If that score is below _MIN_CONFIDENCE (0.35), return ('custom', score).

    Returns:
        (folder_name, confidence) where folder_name is a key in
        FOLDER_DISPLAY_NAMES.
    """
    # Step 1: AI-based per-folder scores
    ai_scores = _ai_folder_scores(processed_data)

    # Step 2: Keyword-based per-folder scores
    combined_text = _combine_text(content_data, processed_data)
    kw_scores = _keyword_scores(combined_text)

    # Step 3: Weighted combination
    all_folders = list(FOLDER_KEYWORDS.keys())
    blended: dict[str, float] = {}
    for folder in all_folders:
        blended[folder] = (
            _AI_WEIGHT * ai_scores.get(folder, 0.0)
            + _KW_WEIGHT * kw_scores.get(folder, 0.0)
        )

    # Step 4: Pick best
    best_folder = max(blended, key=lambda f: blended[f])
    best_score = blended[best_folder]

    # Step 5: Threshold check
    if best_score < _MIN_CONFIDENCE:
        return ("custom", round(best_score, 4))

    return (best_folder, round(best_score, 4))


# ---------------------------------------------------------------------------
# Scoring helpers
# ---------------------------------------------------------------------------

def _keyword_score(text: str, keywords: list[str]) -> float:
    """Score *text* against *keywords*.

    Uses case-insensitive substring matching so that partial-keyword entries
    like 'motivat' match both 'motivation' and 'motivating'.

    Score = (number of unique keyword hits) / (total keywords), capped at 1.0.
    A hit is counted only once per keyword regardless of how many times it
    appears in the text.
    """
    if not text or not keywords:
        return 0.0

    lower_text = text.lower()
    hits = 0
    # Deduplicate keywords for a fair score denominator
    unique_keywords = list(dict.fromkeys(kw.lower() for kw in keywords))
    for kw in unique_keywords:
        if kw in lower_text:
            hits += 1

    # Normalise: divide by total unique keywords, then scale so even a few
    # hits give a meaningful score.  We use a soft cap so 5+ hits saturate.
    raw_ratio = hits / len(unique_keywords)
    # Scale: 5 hits at a typical keyword list size of ~30 gives ~0.17 raw ratio.
    # We multiply by 3 and clamp at 1.0 to make a few strong hits count.
    return min(1.0, raw_ratio * 3.0)


def _combine_text(content_data: dict, processed_data: dict) -> str:
    """Merge all available text fields into one lowercase string for keyword analysis.

    Sources:
    - content_data: caption, hashtags
    - processed_data: title, description, topics, key_points
    """
    parts: list[str] = []

    # From content_data
    caption = content_data.get("caption") or ""
    if caption:
        parts.append(caption)

    hashtags = content_data.get("hashtags") or []
    if hashtags:
        parts.append(" ".join(str(h) for h in hashtags))

    # From processed_data
    for field in ("title", "description", "summary", "extracted_text"):
        value = processed_data.get(field) or ""
        if value:
            parts.append(str(value))

    topics = processed_data.get("topics") or []
    if topics:
        parts.append(" ".join(str(t) for t in topics))

    key_points = processed_data.get("key_points") or []
    if key_points:
        parts.append(" ".join(str(p) for p in key_points))

    return " ".join(parts).lower()


def _ai_folder_scores(processed_data: dict) -> dict[str, float]:
    """Convert the AI's category_hint + category_confidence into per-folder scores.

    If category_hint is a known folder, that folder gets the full confidence;
    all others get 0.0.

    If category_hint is unknown or missing, spread a small equal score across
    all folders to indicate uncertainty.
    """
    hint: str = str(processed_data.get("category_hint") or "custom").lower().strip()
    try:
        confidence: float = max(
            0.0, min(1.0, float(processed_data.get("category_confidence", 0.0)))
        )
    except (TypeError, ValueError):
        confidence = 0.0

    all_folders = list(FOLDER_KEYWORDS.keys())
    scores: dict[str, float] = {folder: 0.0 for folder in all_folders}

    if hint in scores:
        scores[hint] = confidence
    else:
        # Unknown hint — spread a minimal score so keyword matching can dominate
        spread = confidence / len(all_folders) if confidence > 0 else 0.0
        for folder in all_folders:
            scores[folder] = spread

    return scores


def _keyword_scores(text: str) -> dict[str, float]:
    """Run _keyword_score for every folder and return {folder: score}."""
    return {
        folder: _keyword_score(text, keywords)
        for folder, keywords in FOLDER_KEYWORDS.items()
    }


# ---------------------------------------------------------------------------
# Display name helper
# ---------------------------------------------------------------------------

def get_folder_display_name(folder: str) -> str:
    """Return the human-readable display name for *folder*.

    Falls back to capitalising the folder key if it is not in the lookup table.
    """
    return FOLDER_DISPLAY_NAMES.get(folder, folder.replace("_", " ").title())
