"""Regression tests: the AI must not forget personas after a restart or a long idle.

After a restart (or a quiet spell) the first Mongo read of a guild's settings can
fail on a cold Atlas. These tests pin down what must happen then:

* a failed read is never treated as "this guild has default settings": nothing is
  cached and the next access retries (ai_config / the AI handler);
* a write during a failed read never caches a dict built from the defaults;
* a per-user persona edit never overwrites the other members' personas;
* after a restart the stored personas reach the system prompt again.
"""

import asyncio
import copy
import os
import threading
import unittest
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from pymongo.errors import PyMongoError, ServerSelectionTimeoutError

from support import patch_bot

GUILD = 4242
CHANNEL = 789
BOT_ID = 999


def _get_path(doc: Dict[str, Any], path: str) -> Any:
    node: Any = doc
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


class FakeCollection:
    """The slice of a pymongo Collection the settings manager and AI history use."""

    def __init__(self, docs: Optional[List[Dict[str, Any]]] = None) -> None:
        self.docs: List[Dict[str, Any]] = copy.deepcopy(docs or [])
        self.fail_reads: int = 0
        self.read_threads: List[threading.Thread] = []
        self.name = "fake"

    def _match(self, query: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        for doc in self.docs:
            if all(doc.get(key) == value for key, value in query.items()):
                return doc
        return None

    def find_one(self, query: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        self.read_threads.append(threading.current_thread())
        if self.fail_reads > 0:
            self.fail_reads -= 1
            raise ServerSelectionTimeoutError("cold Atlas")
        doc = self._match(query)
        return copy.deepcopy(doc) if doc is not None else None

    def update_one(self, query: Dict[str, Any], update: Dict[str, Any], upsert: bool = False) -> None:
        doc = self._match(query)
        if doc is None:
            if not upsert:
                return
            doc = dict(query)
            self.docs.append(doc)
        for path, value in (update.get("$set") or {}).items():
            node = doc
            parts = path.split(".")
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = copy.deepcopy(value)
        for path in (update.get("$unset") or {}):
            node = doc
            parts = path.split(".")
            for part in parts[:-1]:
                node = node.get(part)
                if not isinstance(node, dict):
                    break
            else:
                node.pop(parts[-1], None)


def _stored_ai(personas: Dict[str, str], **extra: Any) -> Dict[str, Any]:
    ai = {
        "enabled": True,
        "channels": [str(CHANNEL)],
        "probability": 100.0,
        "cooldown": 0,
        "daily_limit": 0,
        "persona": "You are a pirate.",
        "personas": dict(personas),
        "channel_personas": {str(CHANNEL): "talk about the sea"},
        "provider_order": ["openrouter"],
    }
    ai.update(extra)
    return ai


def make_settings(docs: List[Dict[str, Any]], history_docs: Optional[List[Dict[str, Any]]] = None):
    """A real MultiTenantSettingsManager on fake collections (a fresh process)."""
    from core.settings import MultiTenantSettingsManager

    with patch.dict(os.environ, {"MONGO_URI": "mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=200"}):
        manager = MultiTenantSettingsManager()
    manager._collection = FakeCollection(docs)
    manager.ai_history = FakeCollection(history_docs or [])
    return manager


def make_bot(settings) -> SimpleNamespace:
    """Fresh in-memory AI buffers, as right after a restart."""
    return SimpleNamespace(
        settings=settings,
        user=MagicMock(id=BOT_ID, display_name="BotName"),
        http_session=None,
        ai_history_buffer={},
        ai_pending={},
        ai_history_dirty=set(),
        ai_active_conversations={},
        ai_next_fire={},
        ai_locks={},
        ai_lru={},
        ai_repeat={},
        ai_user_recent={},
        ai_stats={},
        ai_daily={},
        log_error=MagicMock(),
    )


class _Typing:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *exc):
        return False


def make_message(author_id: int, name: str, content: str, message_id: int = 1) -> MagicMock:
    message = MagicMock(spec=discord.Message)
    message.id = message_id
    message.guild = MagicMock(id=GUILD)
    message.guild.get_member.return_value = None
    message.author = MagicMock(bot=False, id=author_id, display_name=name, roles=[])
    message.channel = MagicMock(id=CHANNEL)
    message.channel.typing.return_value = _Typing()
    message.content = content
    message.attachments = []
    message.stickers = []
    message.mention_everyone = False
    message.reference = None
    message.reply = AsyncMock()
    return message


class TestFailedReadIsNotDefaults(unittest.IsolatedAsyncioTestCase):
    """Lead 1: a failed read used to come back as DEFAULT_SETTINGS (no personas)."""

    def setUp(self) -> None:
        self.settings = make_settings(
            [{"guildid": str(GUILD), "ai": _stored_ai({"1": "call them captain"})}]
        )
        self.fake_bot = make_bot(self.settings)

    def test_ai_config_never_returns_empty_personas_after_a_failed_read(self):
        import features.ai as ai

        self.settings._collection.fail_reads = 1
        with patch_bot(self.fake_bot):
            try:
                config = ai.ai_config(GUILD)
            except PyMongoError:
                config = None  # refusing is fine; pretending there are no personas is not
            if config is not None:
                self.assertEqual(config["personas"], {"1": "call them captain"})
            self.assertNotIn(GUILD, self.settings._cache)

            config = ai.ai_config(GUILD)  # Mongo healthy again: retried, not cached defaults
        self.assertEqual(config["personas"], {"1": "call them captain"})
        self.assertEqual(config["persona"], "You are a pirate.")

    async def test_handler_skips_on_failed_read_then_uses_personas(self):
        import features.ai as ai

        prompts: List[str] = []

        async def fake_generate(guild_id, system_prompt, messages, config):
            prompts.append(system_prompt)
            return "arr", "openrouter"

        self.settings._collection.fail_reads = 1
        loop_thread = threading.current_thread()
        self.fake_bot.user.mentioned_in.return_value = True
        with patch_bot(self.fake_bot), \
                patch("features.ai.handler.ai_generate_reply", side_effect=fake_generate), \
                patch("features.ai.handler._reply_target_is_bot", AsyncMock(return_value=(False, None))):
            await ai._handle_ai(make_message(1, "Ann", "hello bot", 1))
            self.assertEqual(prompts, [], "replied with settings that never loaded")
            self.assertNotIn(
                loop_thread,
                self.settings._collection.read_threads,
                "the AI handler read Mongo on the event loop",
            )
            await ai._handle_ai(make_message(1, "Ann", "hello again", 2))

        self.assertEqual(len(prompts), 1)
        self.assertIn("call them captain", prompts[0])
        self.assertIn("You are a pirate.", prompts[0])
        self.assertIn("talk about the sea", prompts[0])


class TestNoCachePoisoning(unittest.TestCase):
    """Lead 2: a write during a failed read cached DEFAULTS + one field forever."""

    def setUp(self) -> None:
        self.settings = make_settings(
            [{"guildid": str(GUILD), "prefix": "?", "ai": _stored_ai({"1": "a", "2": "b"})}]
        )

    def _assert_cache_not_poisoned(self) -> None:
        cached = self.settings._cache.get(GUILD)
        if cached is not None:
            self.assertEqual(cached["ai"]["personas"], {"1": "a", "2": "b"}, "defaults cached")
        self.settings._collection.fail_reads = 0  # Mongo is healthy again
        settings = self.settings.get_settings(GUILD)
        self.assertEqual(settings["ai"]["personas"], {"1": "a", "2": "b"})
        self.assertEqual(settings["prefix"], "?")

    def test_update_fields_during_failed_read(self):
        self.settings._collection.fail_reads = 1
        self.assertTrue(self.settings.update_fields(GUILD, {"counting.channel_id": 5}))
        self._assert_cache_not_poisoned()
        self.assertEqual(self.settings.get_settings(GUILD)["counting"]["channel_id"], 5)

    def test_update_settings_during_failed_read(self):
        self.settings._collection.fail_reads = 1
        self.assertTrue(self.settings.update_settings(GUILD, {"sticky": {}}))
        self._assert_cache_not_poisoned()

    def test_failed_read_is_not_cached(self):
        self.settings._collection.fail_reads = 1
        self.settings.get_settings(GUILD)
        self.assertNotIn(GUILD, self.settings._cache)
        self.assertEqual(self.settings.get_settings(GUILD)["ai"]["personas"], {"1": "a", "2": "b"})

    def test_failed_read_logs_a_warning_with_the_guild(self):
        self.settings._collection.fail_reads = 1
        with self.assertLogs("debt-collector", level="WARNING") as logs:
            self.settings.get_settings(GUILD)
        self.assertTrue(any(str(GUILD) in line for line in logs.output), logs.output)

    def test_write_on_a_cached_guild_still_updates_the_cache(self):
        self.settings.get_settings(GUILD)
        self.settings.update_fields(GUILD, {"ai.personas.3": "c"})
        self.assertEqual(self.settings._cache[GUILD]["ai"]["personas"], {"1": "a", "2": "b", "3": "c"})


class TestPersonaEditsAreTargeted(unittest.IsolatedAsyncioTestCase):
    """Lead 3: /ai user_persona rewrote the whole personas dict from a failed read."""

    def setUp(self) -> None:
        self.settings = make_settings(
            [{"guildid": str(GUILD), "ai": _stored_ai({"1": "one", "2": "two"})}]
        )
        self.fake_bot = make_bot(self.settings)
        self.ctx = MagicMock()
        self.ctx.guild = MagicMock(id=GUILD)
        self.ctx.author = MagicMock(spec=discord.Member)
        self.ctx.send = AsyncMock()

    def _stored_personas(self) -> Dict[str, str]:
        return _get_path(self.settings._collection.docs[0], "ai.personas")

    async def _run(self, command, *args, **kwargs) -> None:
        with patch_bot(self.fake_bot), \
                patch("features.ai_commands.group.member_has_perms", return_value=True):
            try:
                await command.callback(self.ctx, *args, **kwargs)
            except PyMongoError:
                pass  # the global error handler tells the admin to retry

    async def test_user_persona_after_failed_read_keeps_the_others(self):
        import features.ai_commands as ai_commands

        user3 = MagicMock(id=3, mention="<@3>")
        self.settings._collection.fail_reads = 1
        await self._run(ai_commands.ai_user_persona, user3, instruction="three")
        stored = self._stored_personas()
        self.assertEqual(stored.get("1"), "one")
        self.assertEqual(stored.get("2"), "two")

        await self._run(ai_commands.ai_user_persona, user3, instruction="three")
        self.assertEqual(self._stored_personas(), {"1": "one", "2": "two", "3": "three"})

    async def test_user_persona_write_is_a_dotted_path(self):
        import features.ai_commands as ai_commands

        # Even with a stale cache that lacks user 2, the write must not drop user 2.
        self.settings.get_settings(GUILD)
        self.settings._cache[GUILD]["ai"]["personas"].pop("2")
        await self._run(ai_commands.ai_user_persona, MagicMock(id=3, mention="<@3>"), instruction="three")
        self.assertEqual(self._stored_personas(), {"1": "one", "2": "two", "3": "three"})

    async def test_remove_user_persona_only_removes_that_user(self):
        import features.ai_commands as ai_commands

        self.settings.get_settings(GUILD)
        self.settings._cache[GUILD]["ai"]["personas"].pop("2")  # stale cache
        await self._run(ai_commands.ai_remove_user_persona, MagicMock(id=1, mention="<@1>"))
        self.assertEqual(self._stored_personas(), {"2": "two"})
        self.assertEqual(self.settings._cache[GUILD]["ai"]["personas"], {})

    async def test_channel_persona_set_and_clear_are_targeted(self):
        import features.ai_commands as ai_commands

        self.settings.get_settings(GUILD)
        self.settings._cache[GUILD]["ai"]["channel_personas"] = {}  # stale cache
        await self._run(ai_commands.ai_channel_persona, MagicMock(id=55, mention="#x"), instruction="be brief")
        stored = _get_path(self.settings._collection.docs[0], "ai.channel_personas")
        self.assertEqual(stored, {str(CHANNEL): "talk about the sea", "55": "be brief"})
        await self._run(ai_commands.ai_channel_persona, MagicMock(id=55, mention="#x"), instruction=None)
        stored = _get_path(self.settings._collection.docs[0], "ai.channel_personas")
        self.assertEqual(stored, {str(CHANNEL): "talk about the sea"})


class TestPersonasSurviveRestart(unittest.IsolatedAsyncioTestCase):
    """Fresh settings manager + fresh buffers, history reloaded from ai_history."""

    async def test_system_prompt_has_personas_after_restart(self):
        import features.ai as ai

        history_docs = [{
            "channel_id": str(CHANNEL),
            "history": [
                {"role": "user", "author": "Ann", "author_id": 1, "message_id": 10,
                 "content": "earlier message", "timestamp": 1.0},
                {"role": "model", "author": "BotName", "author_id": BOT_ID,
                 "content": "earlier reply", "timestamp": 2.0},
            ],
        }]
        settings = make_settings(
            [{"guildid": str(GUILD), "ai": _stored_ai({"1": "call Ann captain", "2": "rhyme for Bob"})}],
            history_docs,
        )
        fake_bot = make_bot(settings)
        fake_bot.user.mentioned_in.return_value = True
        prompts: List[str] = []

        async def fake_generate(guild_id, system_prompt, messages, config):
            prompts.append(system_prompt)
            return "ok", "openrouter"

        with patch_bot(fake_bot), \
                patch("features.ai.handler.ai_generate_reply", side_effect=fake_generate), \
                patch("features.ai.handler._reply_target_is_bot", AsyncMock(return_value=(False, None))):
            await ai._handle_ai(make_message(2, "Bob", "hi there bot", 11))

        self.assertEqual(len(prompts), 1)
        self.assertIn("rhyme for Bob", prompts[0])  # the speaker's persona
        self.assertIn("call Ann captain", prompts[0])  # author from the reloaded history
        self.assertIn("You are a pirate.", prompts[0])


class TestWarmUp(unittest.IsolatedAsyncioTestCase):
    async def test_warm_all_loads_every_guild_off_loop_and_survives_failures(self):
        settings = make_settings([
            {"guildid": "1", "ai": _stored_ai({"9": "x"})},
            {"guildid": "2", "ai": _stored_ai({})},
        ])
        settings._collection.fail_reads = 1  # guild 1's read fails
        await settings.warm_all([1, 2])
        self.assertNotIn(1, settings._cache)
        self.assertIn(2, settings._cache)
        self.assertNotIn(threading.current_thread(), settings._collection.read_threads)

    async def test_on_ready_starts_the_warm_up_for_every_guild(self):
        import features.pipeline as pipeline

        fake_bot = MagicMock()
        fake_bot.guilds = [MagicMock(id=1), MagicMock(id=2)]
        fake_bot.settings.warm_all = MagicMock(return_value="warm-coro")
        with patch_bot(fake_bot), patch("features.pipeline._uncategorised_roots", return_value=[]):
            await pipeline.on_ready()
        fake_bot.settings.warm_all.assert_called_once_with([1, 2])
        fake_bot.spawn.assert_called_once_with("warm-coro", name="settings-warmup")


if __name__ == "__main__":
    asyncio.run(unittest.main())
