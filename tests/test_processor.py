"""Tests for InstaAgent – config, database, URL validation, and utilities."""

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# ---------------------------------------------------------------------------
# Make sure the package is importable when running from the repo root
# ---------------------------------------------------------------------------
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from instaagent.config import Config, load_config, save_config, get_env_config
from instaagent.database import Database


# ---------------------------------------------------------------------------
# Utilities used by multiple test cases (no external calls)
# ---------------------------------------------------------------------------

INSTAGRAM_URL_RE = re.compile(
    r"https?://(?:www\.)?instagram\.com/"
    r"(?:p|reel|tv|stories)/[\w-]+"
)


def is_valid_instagram_url(url: str) -> bool:
    """Return True if *url* looks like an Instagram post / reel / story URL."""
    return bool(INSTAGRAM_URL_RE.match(url.strip()))


def extract_hashtags(text: str) -> list:
    """Return a sorted, deduplicated list of hashtags found in *text*."""
    raw = re.findall(r"#(\w+)", text)
    return sorted(set(tag.lower() for tag in raw))


# ---------------------------------------------------------------------------
# Config tests
# ---------------------------------------------------------------------------

class TestConfigDefaults(unittest.TestCase):
    """Config dataclass default values."""

    def test_default_ai_provider(self):
        cfg = Config()
        self.assertEqual(cfg.ai_provider, "anthropic")

    def test_default_model(self):
        cfg = Config()
        self.assertEqual(cfg.model, "claude-opus-4-6")

    def test_default_web_port(self):
        cfg = Config()
        self.assertEqual(cfg.web_port, 5757)

    def test_default_web_host(self):
        cfg = Config()
        self.assertEqual(cfg.web_host, "127.0.0.1")

    def test_default_max_retries(self):
        cfg = Config()
        self.assertEqual(cfg.max_retries, 3)

    def test_default_download_timeout(self):
        cfg = Config()
        self.assertEqual(cfg.download_timeout, 60)

    def test_default_confidence_threshold(self):
        cfg = Config()
        self.assertAlmostEqual(cfg.category_confidence_threshold, 0.5)

    def test_api_keys_empty_by_default(self):
        cfg = Config()
        self.assertEqual(cfg.anthropic_api_key, "")
        self.assertEqual(cfg.openai_api_key, "")

    def test_notifications_enabled_by_default(self):
        cfg = Config()
        self.assertTrue(cfg.notifications_enabled)

    def test_ai_tools_auto_install_false_by_default(self):
        cfg = Config()
        self.assertFalse(cfg.ai_tools_auto_install)


class TestConfigLoadSave(unittest.TestCase):
    """Round-trip: save a config and reload it."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._cfg_file = os.path.join(self._tmpdir.name, "config.yaml")

    def tearDown(self):
        self._tmpdir.cleanup()

    def _patch_paths(self):
        """Patch CONFIG_DIR and CONFIG_FILE to point at a temp directory."""
        import instaagent.config as cfg_module
        return (
            patch.object(cfg_module, "CONFIG_DIR", self._tmpdir.name),
            patch.object(cfg_module, "CONFIG_FILE", self._cfg_file),
        )

    def test_save_and_reload(self):
        import instaagent.config as cfg_module

        original = Config(
            ai_provider="openai",
            anthropic_api_key="ant-key-123",
            openai_api_key="sk-openai-456",
            model="gpt-4o",
            web_port=9999,
            max_retries=5,
            category_confidence_threshold=0.75,
            downloads_path=self._tmpdir.name,
            db_path=os.path.join(self._tmpdir.name, "test.db"),
        )

        p1, p2 = self._patch_paths()
        with p1, p2:
            save_config(original)
            loaded = load_config()

        self.assertEqual(loaded.ai_provider, "openai")
        self.assertEqual(loaded.anthropic_api_key, "ant-key-123")
        self.assertEqual(loaded.openai_api_key, "sk-openai-456")
        self.assertEqual(loaded.model, "gpt-4o")
        self.assertEqual(loaded.web_port, 9999)
        self.assertEqual(loaded.max_retries, 5)
        self.assertAlmostEqual(loaded.category_confidence_threshold, 0.75)

    def test_load_creates_default_file_when_missing(self):
        self.assertFalse(os.path.exists(self._cfg_file))

        import instaagent.config as cfg_module
        p1, p2 = self._patch_paths()
        with p1, p2:
            cfg = load_config()

        self.assertTrue(os.path.exists(self._cfg_file))
        self.assertEqual(cfg.ai_provider, "anthropic")


class TestGetEnvConfig(unittest.TestCase):
    """Environment variable overrides for API keys."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._cfg_file = os.path.join(self._tmpdir.name, "config.yaml")

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_env_overrides_anthropic_key(self):
        import instaagent.config as cfg_module

        p1, p2 = (
            patch.object(cfg_module, "CONFIG_DIR", self._tmpdir.name),
            patch.object(cfg_module, "CONFIG_FILE", self._cfg_file),
        )
        with p1, p2, patch.dict(os.environ, {"ANTHROPIC_API_KEY": "env-key-abc"}):
            cfg = get_env_config()

        self.assertEqual(cfg.anthropic_api_key, "env-key-abc")

    def test_env_overrides_openai_key(self):
        import instaagent.config as cfg_module

        p1, p2 = (
            patch.object(cfg_module, "CONFIG_DIR", self._tmpdir.name),
            patch.object(cfg_module, "CONFIG_FILE", self._cfg_file),
        )
        with p1, p2, patch.dict(os.environ, {"OPENAI_API_KEY": "sk-env-xyz"}):
            cfg = get_env_config()

        self.assertEqual(cfg.openai_api_key, "sk-env-xyz")


# ---------------------------------------------------------------------------
# Database CRUD tests (use in-memory SQLite)
# ---------------------------------------------------------------------------

class TestDatabaseInit(unittest.TestCase):
    """Database initialization and folder seeding."""

    def setUp(self):
        self.db = Database(":memory:")

    def test_default_folders_seeded(self):
        folders = {f["name"] for f in self.db.get_folders()}
        expected = {"ai_tools", "wishlist", "quotes", "food", "travel", "custom"}
        self.assertEqual(folders, expected)

    def test_default_folder_icons(self):
        icon_map = {f["name"]: f["icon"] for f in self.db.get_folders()}
        self.assertEqual(icon_map["ai_tools"], "🤖")
        self.assertEqual(icon_map["wishlist"], "🛒")
        self.assertEqual(icon_map["quotes"], "💬")
        self.assertEqual(icon_map["food"], "🍽️")
        self.assertEqual(icon_map["travel"], "✈️")
        self.assertEqual(icon_map["custom"], "📦")


class TestAddAndGetItem(unittest.TestCase):
    """add_item and get_item."""

    def setUp(self):
        self.db = Database(":memory:")

    def test_add_item_returns_id(self):
        item_id = self.db.add_item(
            title="Test Post",
            description="A test post",
            source_url="https://www.instagram.com/p/abc123/",
            folder="quotes",
        )
        self.assertIsInstance(item_id, int)
        self.assertGreater(item_id, 0)

    def test_get_item_returns_dict(self):
        item_id = self.db.add_item(
            title="Hello",
            description="World",
            source_url="https://www.instagram.com/p/hello1/",
            folder="food",
            username="chef_user",
            media_type="image",
            tags=["pasta", "italian"],
        )
        item = self.db.get_item(item_id)
        self.assertIsNotNone(item)
        self.assertEqual(item["title"], "Hello")
        self.assertEqual(item["folder"], "food")
        self.assertEqual(item["username"], "chef_user")
        self.assertIsInstance(item["tags"], list)
        self.assertIn("pasta", item["tags"])

    def test_get_item_returns_none_for_missing(self):
        result = self.db.get_item(999999)
        self.assertIsNone(result)

    def test_duplicate_url_raises(self):
        url = "https://www.instagram.com/p/dup1/"
        self.db.add_item("First", "desc", url, "custom")
        with self.assertRaises(ValueError):
            self.db.add_item("Second", "desc", url, "custom")

    def test_extracted_data_stored_and_parsed(self):
        data = {"price": 29.99, "currency": "USD", "link": "https://shop.example.com"}
        item_id = self.db.add_item(
            title="Gadget",
            description="Cool gadget",
            source_url="https://www.instagram.com/p/gadget1/",
            folder="wishlist",
            extracted_data=data,
        )
        item = self.db.get_item(item_id)
        self.assertIsInstance(item["extracted_data"], dict)
        self.assertAlmostEqual(item["extracted_data"]["price"], 29.99)
        self.assertEqual(item["extracted_data"]["currency"], "USD")


class TestItemExists(unittest.TestCase):
    """item_exists checks."""

    def setUp(self):
        self.db = Database(":memory:")

    def test_returns_false_before_insert(self):
        self.assertFalse(
            self.db.item_exists("https://www.instagram.com/p/nothere/")
        )

    def test_returns_true_after_insert(self):
        url = "https://www.instagram.com/p/exists123/"
        self.db.add_item("Exists", "", url, "custom")
        self.assertTrue(self.db.item_exists(url))

    def test_still_true_after_soft_delete(self):
        url = "https://www.instagram.com/p/softdel/"
        item_id = self.db.add_item("Del", "", url, "custom")
        self.db.delete_item(item_id)
        self.assertTrue(self.db.item_exists(url))


class TestGetItems(unittest.TestCase):
    """get_items filtering."""

    def setUp(self):
        self.db = Database(":memory:")
        self.db.add_item("Rome Trip", "Visit the Colosseum", "https://www.instagram.com/p/rome1/", "travel", tags=["italy", "history"])
        self.db.add_item("Paris Night", "Eiffel Tower at night", "https://www.instagram.com/p/paris1/", "travel", tags=["france"])
        self.db.add_item("Pasta Recipe", "Classic carbonara", "https://www.instagram.com/p/pasta1/", "food", tags=["pasta"])
        self.db.add_item("Budget Tool", "AI budgeting", "https://www.instagram.com/p/aitool1/", "ai_tools")

    def test_filter_by_folder(self):
        items = self.db.get_items(folder="travel")
        self.assertEqual(len(items), 2)
        for item in items:
            self.assertEqual(item["folder"], "travel")

    def test_no_folder_returns_all_active(self):
        items = self.db.get_items()
        self.assertEqual(len(items), 4)

    def test_search_by_title(self):
        items = self.db.get_items(search="Rome")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Rome Trip")

    def test_search_by_description(self):
        items = self.db.get_items(search="carbonara")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["folder"], "food")

    def test_search_by_tag(self):
        items = self.db.get_items(search="france")
        self.assertEqual(len(items), 1)
        self.assertIn("france", items[0]["tags"])

    def test_limit_and_offset(self):
        all_items = self.db.get_items(limit=100)
        page1 = self.db.get_items(limit=2, offset=0)
        page2 = self.db.get_items(limit=2, offset=2)
        self.assertEqual(len(page1), 2)
        self.assertEqual(len(page2), 2)
        ids_p1 = {i["id"] for i in page1}
        ids_p2 = {i["id"] for i in page2}
        self.assertTrue(ids_p1.isdisjoint(ids_p2))

    def test_deleted_items_excluded_from_active(self):
        items = self.db.get_items(folder="travel")
        item_id = items[0]["id"]
        self.db.delete_item(item_id)
        active = self.db.get_items(folder="travel")
        self.assertEqual(len(active), 1)


class TestUpdateItem(unittest.TestCase):
    """update_item."""

    def setUp(self):
        self.db = Database(":memory:")
        self.item_id = self.db.add_item(
            "Original Title", "Original desc",
            "https://www.instagram.com/p/upd1/", "custom"
        )

    def test_update_title(self):
        result = self.db.update_item(self.item_id, title="New Title")
        self.assertTrue(result)
        item = self.db.get_item(self.item_id)
        self.assertEqual(item["title"], "New Title")

    def test_update_extracted_data(self):
        new_data = {"note": "important", "score": 9}
        self.db.update_item(self.item_id, extracted_data=new_data)
        item = self.db.get_item(self.item_id)
        self.assertIsInstance(item["extracted_data"], dict)
        self.assertEqual(item["extracted_data"]["note"], "important")

    def test_update_nonexistent_returns_false(self):
        result = self.db.update_item(999999, title="Ghost")
        self.assertFalse(result)

    def test_updated_at_changes(self):
        item_before = self.db.get_item(self.item_id)
        self.db.update_item(self.item_id, title="Changed")
        item_after = self.db.get_item(self.item_id)
        # updated_at should be >= created_at after an update
        self.assertGreaterEqual(item_after["updated_at"], item_before["updated_at"])


class TestDeleteItem(unittest.TestCase):
    """delete_item (soft delete)."""

    def setUp(self):
        self.db = Database(":memory:")
        self.item_id = self.db.add_item(
            "To Delete", "", "https://www.instagram.com/p/del1/", "custom"
        )

    def test_soft_delete_sets_status(self):
        self.db.delete_item(self.item_id)
        # Fetch including deleted
        conn = self.db._get_conn()
        row = conn.execute(
            "SELECT status FROM items WHERE id = ?", (self.item_id,)
        ).fetchone()
        self.assertEqual(row["status"], "deleted")

    def test_soft_deleted_not_in_active_query(self):
        self.db.delete_item(self.item_id)
        items = self.db.get_items(status="active")
        ids = [i["id"] for i in items]
        self.assertNotIn(self.item_id, ids)

    def test_delete_returns_true_on_success(self):
        result = self.db.delete_item(self.item_id)
        self.assertTrue(result)

    def test_delete_returns_false_for_missing(self):
        result = self.db.delete_item(999999)
        self.assertFalse(result)


class TestTagOperations(unittest.TestCase):
    """add_tags and get_all_tags."""

    def setUp(self):
        self.db = Database(":memory:")
        self.id1 = self.db.add_item("A", "", "https://www.instagram.com/p/tag1/", "quotes", tags=["wisdom"])
        self.id2 = self.db.add_item("B", "", "https://www.instagram.com/p/tag2/", "quotes", tags=["wisdom", "life"])
        self.id3 = self.db.add_item("C", "", "https://www.instagram.com/p/tag3/", "food",   tags=["recipe"])

    def test_add_tags_merges(self):
        self.db.add_tags(self.id1, ["inspiration", "morning"])
        item = self.db.get_item(self.id1)
        self.assertIn("wisdom", item["tags"])
        self.assertIn("inspiration", item["tags"])
        self.assertIn("morning", item["tags"])

    def test_add_tags_deduplicates(self):
        self.db.add_tags(self.id1, ["wisdom", "new"])
        item = self.db.get_item(self.id1)
        self.assertEqual(item["tags"].count("wisdom"), 1)

    def test_get_all_tags_counts(self):
        tags = self.db.get_all_tags()
        tag_map = {t["tag"]: t["count"] for t in tags}
        self.assertEqual(tag_map.get("wisdom"), 2)
        self.assertEqual(tag_map.get("life"), 1)
        self.assertEqual(tag_map.get("recipe"), 1)

    def test_get_all_tags_sorted_by_count_desc(self):
        tags = self.db.get_all_tags()
        counts = [t["count"] for t in tags]
        self.assertEqual(counts, sorted(counts, reverse=True))


class TestProcessingLog(unittest.TestCase):
    """Processing log writes and reads."""

    def setUp(self):
        self.db = Database(":memory:")
        self.item_id = self.db.add_item(
            "Logged Item", "", "https://www.instagram.com/p/log1/", "custom"
        )

    def test_log_and_retrieve(self):
        self.db.log_processing(self.item_id, "fetch", "started", "Downloading…", 0)
        self.db.log_processing(self.item_id, "fetch", "completed", "Done", 1200)
        self.db.log_processing(self.item_id, "categorize", "completed", "Folder: custom", 300)

        log = self.db.get_processing_log(self.item_id)
        self.assertEqual(len(log), 3)
        self.assertEqual(log[0]["stage"], "fetch")
        self.assertEqual(log[0]["status"], "started")
        self.assertEqual(log[1]["duration_ms"], 1200)
        self.assertEqual(log[2]["stage"], "categorize")

    def test_empty_log_for_new_item(self):
        item_id = self.db.add_item(
            "No Log", "", "https://www.instagram.com/p/nolog1/", "custom"
        )
        log = self.db.get_processing_log(item_id)
        self.assertEqual(log, [])


class TestFolderOperations(unittest.TestCase):
    """ensure_folder and get_folders."""

    def setUp(self):
        self.db = Database(":memory:")

    def test_ensure_folder_creates_new(self):
        self.db.ensure_folder("recipes", "My Recipes", "Saved recipes", "🍲")
        names = {f["name"] for f in self.db.get_folders()}
        self.assertIn("recipes", names)

    def test_ensure_folder_idempotent(self):
        self.db.ensure_folder("recipes", "My Recipes", "desc", "🍲")
        self.db.ensure_folder("recipes", "My Recipes Updated", "new desc", "🥘")
        folders = [f for f in self.db.get_folders() if f["name"] == "recipes"]
        self.assertEqual(len(folders), 1)
        self.assertEqual(folders[0]["display_name"], "My Recipes Updated")

    def test_get_folders_includes_item_counts(self):
        self.db.add_item("T1", "", "https://www.instagram.com/p/fc1/", "quotes")
        self.db.add_item("T2", "", "https://www.instagram.com/p/fc2/", "quotes")
        folders = {f["name"]: f for f in self.db.get_folders()}
        self.assertEqual(folders["quotes"]["item_count"], 2)
        self.assertEqual(folders["food"]["item_count"], 0)


class TestPatterns(unittest.TestCase):
    """save_pattern and get_patterns."""

    def setUp(self):
        self.db = Database(":memory:")

    def test_save_and_retrieve_pattern(self):
        self.db.save_pattern("ai_tools", ["github", "repo", "mcp"], 0.9)
        self.db.save_pattern("food", ["recipe", "cook", "eat"], 0.7)
        patterns = self.db.get_patterns()
        self.assertEqual(len(patterns), 2)
        # Sorted by confidence desc
        self.assertEqual(patterns[0]["folder"], "ai_tools")
        self.assertAlmostEqual(patterns[0]["confidence"], 0.9)
        self.assertIsInstance(patterns[0]["keywords"], list)
        self.assertIn("github", patterns[0]["keywords"])

    def test_patterns_keywords_parsed_as_list(self):
        self.db.save_pattern("travel", ["flight", "hotel"], 0.8)
        patterns = self.db.get_patterns()
        for p in patterns:
            self.assertIsInstance(p["keywords"], list)


class TestGetStats(unittest.TestCase):
    """get_stats returns correct aggregate data."""

    def setUp(self):
        self.db = Database(":memory:")
        self.db.add_item("Q1", "", "https://www.instagram.com/p/s1/", "quotes", tags=["wisdom", "life"])
        self.db.add_item("Q2", "", "https://www.instagram.com/p/s2/", "quotes", tags=["wisdom"])
        self.db.add_item("F1", "", "https://www.instagram.com/p/s3/", "food",   tags=["recipe"])
        self.db.add_item("T1", "", "https://www.instagram.com/p/s4/", "travel")

    def test_total_count(self):
        stats = self.db.get_stats()
        self.assertEqual(stats["total"], 4)

    def test_by_folder_counts(self):
        stats = self.db.get_stats()
        self.assertEqual(stats["by_folder"]["quotes"], 2)
        self.assertEqual(stats["by_folder"]["food"], 1)
        self.assertEqual(stats["by_folder"]["travel"], 1)

    def test_recent_items(self):
        stats = self.db.get_stats()
        self.assertIsInstance(stats["recent"], list)
        self.assertLessEqual(len(stats["recent"]), 5)

    def test_total_tags_count(self):
        stats = self.db.get_stats()
        # unique tags: wisdom, life, recipe = 3
        self.assertEqual(stats["total_tags"], 3)

    def test_deleted_items_not_counted(self):
        items = self.db.get_items(folder="quotes")
        self.db.delete_item(items[0]["id"])
        stats = self.db.get_stats()
        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["by_folder"]["quotes"], 1)


# ---------------------------------------------------------------------------
# URL validation tests
# ---------------------------------------------------------------------------

class TestInstagramURLValidation(unittest.TestCase):
    """is_valid_instagram_url detects real and fake URLs."""

    def test_valid_post_url(self):
        self.assertTrue(is_valid_instagram_url("https://www.instagram.com/p/CxaBcDefGh/"))

    def test_valid_reel_url(self):
        self.assertTrue(is_valid_instagram_url("https://www.instagram.com/reel/ABC123xyz/"))

    def test_valid_tv_url(self):
        self.assertTrue(is_valid_instagram_url("https://www.instagram.com/tv/ABC123/"))

    def test_valid_stories_url(self):
        self.assertTrue(is_valid_instagram_url("https://www.instagram.com/stories/username/"))

    def test_without_www(self):
        self.assertTrue(is_valid_instagram_url("https://instagram.com/p/NoWww123/"))

    def test_http_scheme(self):
        self.assertTrue(is_valid_instagram_url("http://www.instagram.com/p/Http123/"))

    def test_invalid_random_url(self):
        self.assertFalse(is_valid_instagram_url("https://www.google.com/"))

    def test_invalid_instagram_profile_url(self):
        # Profile URLs are not directly downloadable posts
        self.assertFalse(is_valid_instagram_url("https://www.instagram.com/someuser/"))

    def test_empty_string(self):
        self.assertFalse(is_valid_instagram_url(""))

    def test_not_a_url(self):
        self.assertFalse(is_valid_instagram_url("just some text"))


# ---------------------------------------------------------------------------
# Hashtag extraction tests
# ---------------------------------------------------------------------------

class TestHashtagExtraction(unittest.TestCase):
    """extract_hashtags pulls correct tags from text."""

    def test_basic_extraction(self):
        text = "Great day! #sunshine #morning #coffee"
        tags = extract_hashtags(text)
        self.assertEqual(tags, ["coffee", "morning", "sunshine"])

    def test_deduplication(self):
        text = "#travel #TRAVEL #Travel going on an adventure"
        tags = extract_hashtags(text)
        self.assertEqual(tags, ["travel"])

    def test_lowercase_normalization(self):
        text = "#FoodPhotography is the best"
        tags = extract_hashtags(text)
        self.assertEqual(tags, ["foodphotography"])

    def test_no_tags_returns_empty(self):
        tags = extract_hashtags("Nothing special here.")
        self.assertEqual(tags, [])

    def test_mixed_content(self):
        text = "Check this out! https://example.com #aitools #mcp Some caption #aitools"
        tags = extract_hashtags(text)
        self.assertIn("aitools", tags)
        self.assertIn("mcp", tags)
        self.assertEqual(tags.count("aitools"), 1)

    def test_numeric_hashtags(self):
        text = "#top10 best moments #2024recap"
        tags = extract_hashtags(text)
        self.assertIn("top10", tags)
        self.assertIn("2024recap", tags)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    unittest.main(verbosity=2)
