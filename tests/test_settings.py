import asyncio
import gc
import logging

import pytest
from fakes import MemoryStore, Rig, settle, song

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.events import EventBus
from eca_bot.core.settings import BOT, GUILD_SETTINGS, SETTINGS, Settings
from eca_bot.model import Actor, Requester
from eca_bot.player.audio import DeckError
from eca_bot.storage.db import Database
from eca_bot.storage.settings import SettingsStore

ALI = Actor(Requester(1, "Ali"), "discord")
VELI = Actor(Requester(7, "Veli"), "card")
GUILD = 5

# Values that differ from the defaults, one for each setting.
OTHERS = {
    "volume": 30,
    "crossfade": 0,
    "normalize": False,
    "autoplay": True,
    "loop": "queue",
    "filter": "nightcore",
    "leave_after": 0,
    "leave_channel": 11,
    "leave_message": "Hoşça kal {channel} 👋",
    "card_channel": 12,
    "alert_channel": 13,
    "alert_user": 14,
    "recap_channel": 15,
    "recap_time": "09:05",
    "weekly_recap": False,
    "weekly_day": 0,
    "monthly_recap": False,
    "monthly_day": 28,
    "timezone": "Europe/Berlin",
    "log_days": 90,
}
PLAYBACK = ("volume", "crossfade", "normalize", "autoplay", "loop", "filter")


class Bot(Rig):
    """One run of the bot: Settings and Commands over a store that outlives it."""

    def __init__(self, store):
        super().__init__()
        self.settings = Settings(store, self.bus)
        self.commands = Commands(
            None, self.bus, lambda guild_id: self.player, self.settings, None, None
        )

    async def do(self, action, actor=ALI, **args):
        return await self.commands.do(GUILD, action, actor, **args)

    async def set(self, key, value):
        await self.commands.set_setting(GUILD, key, value, ALI)

    def get(self, key):
        return self.settings.get(GUILD, key)

    @property
    def changes(self):
        return [(e.data["key"], e.data["value"]) for e in self.of_kind("setting_changed")]


@pytest.fixture
def store():
    return MemoryStore()


@pytest.fixture
def bot(store):
    return Bot(store)


@pytest.fixture
async def db(tmp_path):
    database = await Database.open(tmp_path / "eca.db")
    yield database
    await database.close()


def heard_settings(player):
    return {
        "volume": player.volume,
        "crossfade": player.crossfade,
        "normalize": player.normalize,
        "autoplay": player.autoplay,
        "loop": player.queue.loop,
        "filter": player.filter,
    }


async def refused(work):
    with pytest.raises(UserError) as caught:
        await work
    return str(caught.value)


# --- Across a restart ---


async def test_volume_survives_a_restart(tmp_path):
    path = tmp_path / "eca.db"
    database = await Database.open(path)
    await Bot(SettingsStore(database)).do("volume", level=30)
    await database.close()

    database = await Database.open(path)
    bot = Bot(SettingsStore(database))
    await bot.settings.load()
    player = bot.commands.player(GUILD)
    assert player.volume == 30 and player._mixer.volume == 0.3
    await database.close()


async def test_every_setting_survives_a_restart(db):
    assert set(OTHERS) == set(SETTINGS)
    first = Bot(SettingsStore(db))
    for key, value in OTHERS.items():
        await first.set(key, value)
    second = Bot(SettingsStore(db))
    await second.settings.load()
    assert {key: second.get(key) for key in SETTINGS} == OTHERS


async def test_all_playback_settings_reach_a_new_player(store):
    store.saved = {GUILD: dict(OTHERS)}
    bot = Bot(store)
    await bot.settings.load()
    player = bot.commands.player(GUILD)
    assert heard_settings(player) == {key: OTHERS[key] for key in PLAYBACK}
    assert bot.events == []  # nobody changed anything
    await bot.play(song("A"))
    assert (bot.deck.filter, bot.deck.normalize) == ("nightcore", False)
    await player.detach()


def test_defaults_are_those_of_the_player(bot):
    fresh = heard_settings(bot.player)
    assert {key: bot.get(key) for key in PLAYBACK} == fresh


async def test_settings_can_be_emptied_again(bot, store):
    for key in ("filter", "leave_channel", "alert_user"):
        await bot.set(key, OTHERS[key])
        await bot.set(key, None)
        assert bot.get(key) is None and store.saved[GUILD][key] is None


# --- What is saved, and when ---


async def test_playback_actions_are_saved_once(bot, store):
    await bot.do("filter", name="8d")
    await bot.do("filter", name="off")
    await bot.do("volume", level=30)
    await bot.do("loop", mode="song")
    await bot.do("crossfade", seconds=0)
    await bot.do("normalize", on=False)
    assert await bot.do("autoplay", VELI) is True  # the button of the card switches over
    assert await bot.do("autoplay", VELI) is False
    await bot.do("clear")
    expected = [
        ("filter", "8d"),
        ("filter", None),
        ("volume", 30),
        ("loop", "song"),
        ("crossfade", 0),
        ("normalize", False),
        ("autoplay", True),
        ("autoplay", False),
    ]
    assert bot.changes == expected
    assert store.writes == [(GUILD, *change) for change in expected]
    assert [e.data["action"] for e in bot.of_kind("command")] == [
        *(key for key, _ in expected),
        "clear",
    ]


async def test_change_is_told_with_the_person(bot):
    await bot.do("volume", VELI, level=30)
    (event,) = bot.of_kind("setting_changed")
    assert (event.guild_id, event.level) == (GUILD, "debug")  # /logs shows the command only
    assert event.data == {
        "key": "volume",
        "value": 30,
        "via": "card",
        "user_id": 7,
        "user_name": "Veli",
    }


async def test_command_tells_what_was_set(bot, store, caplog):
    await bot.do("volume", level=30)
    await bot.do("autoplay", VELI)
    await bot.set("filter", "off")
    await bot.set("leave_after", 0)
    await bot.set("card_channel", 80)
    store.error = OSError("disk full")
    await refused(bot.do("loop", mode="song"))
    texts = [event.message for event in bot.of_kind("command")]
    assert texts[:5] == [
        "🎮 Komut: Ses seviyesi = 30 (Ali)",
        "🎮 Komut: Autoplay = açık (Veli)",
        "🎮 Komut: Filtre = boş (Ali)",
        "🎮 Komut: Boş kanaldan ayrılma = 0 (Ali)",
        "🎮 Komut: Kartın kanalı = 80 (Ali)",
    ]
    assert texts[5].startswith("🎮 Komut: Döngü = song (Ali): ⚠️ Şimdi geçerli ama")
    actions = [event.data["action"] for event in bot.of_kind("command")]
    assert actions[2:5] == ["filter", "set_setting", "set_setting"]


async def test_same_value_is_not_saved(bot, store):
    await bot.do("volume", level=50)
    await bot.set("leave_after", 5)
    assert store.writes == [] and bot.changes == []
    assert len(bot.of_kind("command")) == 2


async def test_failed_filter_is_not_saved(bot):
    await bot.play(song("A"))
    bot.outcomes = [DeckError("no")]
    assert "Filtre uygulanamadı" in await refused(bot.do("filter", name="8d"))
    assert bot.get("filter") is None and bot.changes == []
    await bot.player.detach()


async def test_filter_that_was_replaced_while_loading_is_not_saved(bot, store):
    await bot.play(song("A"))
    # The second time, the last one is what is heard already, so it is done first.
    for _ in range(2):
        bot.outcomes = [asyncio.get_running_loop().create_future()]
        first = asyncio.create_task(bot.do("filter", name="8d"))
        await settle()
        assert not first.done()
        await bot.do("filter", name="slowed")
        await first
        assert bot.get("filter") == bot.player.filter == "slowed"
        assert store.writes == [(GUILD, "filter", "slowed")]
    await bot.player.detach()


async def test_quick_changes_end_with_the_last_one(bot, store):
    first = store.hold = asyncio.get_running_loop().create_future()
    works = [asyncio.create_task(bot.do("volume", level=30))]
    await settle()
    store.hold = None  # the second write would overtake the first
    # The last one is the value that is still in memory, while the first is on its way.
    works += [asyncio.create_task(bot.do("volume", level=level)) for level in (40, 50)]
    await settle()
    first.set_result(None)
    await asyncio.gather(*works)
    assert store.saved[GUILD]["volume"] == bot.get("volume") == bot.player.volume == 50


async def test_cancelled_change_is_still_carried_out(bot, store):
    held = store.hold = asyncio.get_running_loop().create_future()
    work = asyncio.create_task(bot.do("volume", level=30))
    await settle()
    work.cancel()
    await settle()
    held.set_result(None)
    await settle()
    assert store.saved[GUILD]["volume"] == bot.get("volume") == 30


async def test_cancelled_filter_is_still_saved(bot, store):
    await bot.play(song("A"))
    held = asyncio.get_running_loop().create_future()
    bot.outcomes = [held]
    work = asyncio.create_task(bot.do("filter", name="8d"))
    await settle()
    work.cancel()
    with pytest.raises(asyncio.CancelledError):
        await work
    held.set_result(None)
    await settle()
    assert bot.player.filter == bot.get("filter") == store.saved[GUILD]["filter"] == "8d"
    (event,) = bot.of_kind("command")  # it was carried out, so the log does not say otherwise
    assert "error" not in event.data and "Filtre = 8d" in event.message
    await bot.player.detach()


async def test_cancelled_filter_that_fails_is_told_by_its_event(bot, caplog):
    await bot.play(song("A"))
    held = asyncio.get_running_loop().create_future()
    bot.outcomes = [held]
    work = asyncio.create_task(bot.do("filter", name="8d"))
    await settle()
    work.cancel()
    held.set_exception(DeckError("no"))
    await settle()
    del work
    gc.collect()  # asyncio complains about lost errors when the task goes away
    (event,) = bot.of_kind("command")
    assert "Filtre uygulanamadı" in event.data["error"]
    assert bot.get("filter") is None
    assert "asyncio" not in [record.name for record in caplog.records]
    await bot.player.detach()


async def test_filter_can_be_set_to_off(bot, store):
    await bot.set("filter", "8d")
    await bot.set("filter", "off")
    assert bot.player.filter is None and bot.get("filter") is None
    assert store.saved[GUILD]["filter"] is None


async def test_guilds_have_their_own_settings(store):
    bus = EventBus()
    players = {5: Rig().player, 6: Rig().player}
    settings = Settings(store, bus)
    commands = Commands(None, bus, players.get, settings, None, None)
    await commands.do(5, "volume", ALI, level=30)
    await commands.set_setting(5, "leave_after", 9, ALI)
    assert (settings.get(5, "volume"), settings.get(5, "leave_after")) == (30, 9)
    assert (settings.get(6, "volume"), settings.get(6, "leave_after")) == (50, 5)
    assert commands.player(6).volume == 50
    assert set(store.saved) == {5}


async def test_setting_of_the_bot_is_the_same_for_all_guilds(bot, store):
    assert set(SETTINGS) - set(GUILD_SETTINGS) == {"log_days"}
    assert bot.get("log_days") == 14
    await bot.commands.set_settings(GUILD, {"leave_after": 9, "log_days": 3}, ALI)
    assert store.saved == {GUILD: {"leave_after": 9}, BOT: {"log_days": 3}}
    assert [bot.settings.get(guild_id, "log_days") for guild_id in (BOT, GUILD, 6)] == [3] * 3
    told = [(event.guild_id, event.data["key"]) for event in bot.of_kind("setting_changed")]
    assert told == [(GUILD, "leave_after"), (BOT, "log_days")]


# --- What is refused ---


@pytest.mark.parametrize(
    "key,value",
    [
        ("volume", 101),
        ("volume", -1),
        ("volume", 30.5),
        ("volume", "30"),
        ("volume", True),
        ("crossfade", 13),
        ("normalize", 1),
        ("autoplay", None),  # as an argument of the action it would switch over
        ("loop", "x"),
        ("loop", None),
        ("filter", "x"),
        ("filter", ["8d"]),
        ("leave_after", -1),
        ("leave_after", 121),
        ("leave_channel", 0),
        ("card_channel", "genel"),
        ("alert_user", False),
        ("leave_message", "x" * 501),
        ("leave_message", " "),
        ("leave_message", None),
        ("timezone", "Mars/Base"),
        ("timezone", "Europe"),
        ("timezone", "../secret"),
        ("timezone", ""),
        ("timezone", None),
        ("alert_user", 2**63),  # Discord would refuse the message that should ping it
        ("log_days", 0),
        ("log_days", 91),
        ("log_days", None),
        ("speed", 2),
    ],
)
async def test_invalid_values_are_refused(bot, store, key, value):
    before = heard_settings(bot.player)
    text = await refused(bot.set(key, value))
    assert text.startswith("❌")
    assert store.writes == [] and bot.changes == []
    assert heard_settings(bot.player) == before
    (event,) = bot.of_kind("command")
    assert event.data["error"] == text and event.level == "info"

    assert await refused(bot.settings.set(GUILD, key, value)) == text
    assert store.writes == []


async def test_settings_are_refused_while_stopping(bot, store):
    bot.commands.stop()
    for key in ("volume", "leave_after"):
        assert "yeniden başlatılıyor" in await refused(bot.set(key, 9))
    assert store.writes == []


def test_unknown_setting_is_a_mistake_in_the_program(bot):
    with pytest.raises(KeyError):
        bot.get("speed")


# --- When the database fails ---


async def test_unreadable_stored_value_becomes_the_default(db, caplog):
    rows = [
        (GUILD, "loop", "{broken"),
        (GUILD, "volume", "900"),
        (GUILD, "filter", '["8d"]'),
        (GUILD, "speed", "2"),
        (GUILD, "crossfade", "3"),
    ]
    insert = "INSERT INTO settings (guild_id, key, value) VALUES (?, ?, ?)"
    await db.run(lambda con: con.executemany(insert, rows))
    bot = Bot(SettingsStore(db))
    await bot.settings.load()
    assert [bot.get(key) for key in ("loop", "volume", "filter")] == ["off", 50, None]
    assert bot.get("crossfade") == 3
    assert [record.levelno for record in caplog.records] == [logging.WARNING] * 4
    for key in ("loop", "volume", "filter", "speed"):
        assert key in caplog.text


async def test_failed_write_is_told(bot, store, caplog):
    store.error = OSError("disk full")
    text = await refused(bot.set("leave_after", 9))
    assert "kaydedilemedi" in text and "disk full" not in text
    assert bot.get("leave_after") == 5 and bot.changes == []
    (record,) = caplog.records
    assert record.levelno == logging.ERROR and "disk full" in caplog.text

    store.error = None
    await bot.set("leave_after", 9)
    assert bot.get("leave_after") == 9


async def test_settings_of_one_command_are_saved_together(db):
    """The database refuses the second of them."""
    trigger = """CREATE TRIGGER full BEFORE INSERT ON settings WHEN NEW.key = 'alert_user'
                 BEGIN SELECT RAISE(ABORT, 'disk full'); END"""
    await db.run(lambda con: con.execute(trigger))
    bot, values = Bot(SettingsStore(db)), {"alert_channel": 80, "alert_user": 7}
    text = await refused(bot.commands.set_settings(GUILD, values, ALI))
    assert "eskisi geçerli" in text and bot.changes == []
    assert bot.get("alert_channel") is None and bot.get("alert_user") is None
    assert await SettingsStore(db).load() == {}

    await db.run(lambda con: con.execute("DROP TRIGGER full"))
    await bot.commands.set_settings(GUILD, values, ALI)
    assert bot.changes == list(values.items())
    assert await SettingsStore(db).load() == {GUILD: values}
    texts = [event.message for event in bot.of_kind("command")]
    assert len(texts) == 2 and "Uyarı kanalı = 80, Uyarıda etiketlenen = 7 (Ali)" in texts[1]


async def test_only_changed_settings_of_a_command_are_told(bot, store):
    values = {"leave_after": 5, "leave_channel": 80}  # the first is the default
    await bot.commands.set_settings(GUILD, values, ALI)
    assert bot.changes == [("leave_channel", 80)] and store.writes == [(GUILD, "leave_channel", 80)]


async def test_one_invalid_setting_refuses_all(bot, store):
    values = {"leave_channel": 80, "leave_after": 121}
    await refused(bot.commands.set_settings(GUILD, values, ALI))
    assert store.writes == [] and bot.changes == [] and bot.get("leave_channel") is None


async def test_player_keeps_a_value_that_could_not_be_saved(bot, store, caplog):
    store.error = OSError("disk full")
    text = await refused(bot.do("volume", level=30))
    assert "Şimdi geçerli" in text and "yeniden başlayınca" in text
    assert bot.player.volume == 30 and bot.get("volume") == 50 and bot.changes == []
    assert [record.levelno for record in caplog.records] == [logging.ERROR]
    (event,) = bot.of_kind("command")
    assert event.data["error"] == text

    store.error = None
    await bot.do("volume", level=30)  # once more is enough
    assert store.saved[GUILD]["volume"] == bot.get("volume") == 30


async def test_log_days_are_unknown_until_they_can_be_read(store, caplog):
    store.saved = {BOT: {"log_days": 90}, GUILD: {"volume": 30}}
    store.error = OSError("disk")
    bot = Bot(store)
    await bot.settings.load()
    assert await bot.settings.log_days() is None
    store.error = None
    assert await bot.settings.log_days() == bot.get("log_days") == 90
    store.error = OSError("disk")
    assert await bot.settings.log_days() == 90  # known from now on

    store.error, store.saved = None, {}
    assert await Bot(store).settings.log_days() == 14


async def test_log_days_that_were_set_are_known(store):
    store.error = OSError("disk")
    bot = Bot(store)
    await bot.settings.load()
    store.error = None
    await bot.set("log_days", 3)
    store.error = OSError("disk")
    assert await bot.settings.log_days() == 3


async def test_unreadable_table_means_defaults(store, caplog):
    store.saved = {GUILD: {"volume": 30}}
    store.error = OSError("disk")
    bot = Bot(store)
    await bot.settings.load()
    assert bot.commands.player(GUILD).volume == 50
    assert [record.levelno for record in caplog.records] == [logging.ERROR]
    # The stored value is unknown, so also the default has to be written.
    store.error = None
    await bot.do("volume", level=50)
    assert store.saved[GUILD]["volume"] == 50


def test_recap_settings():
    defaults = {key: SETTINGS[key].default for key in SETTINGS if "recap" in key or "_day" in key}
    assert defaults == {
        "recap_channel": None,
        "recap_time": "21:00",
        "weekly_recap": True,
        "weekly_day": 6,
        "monthly_recap": True,
        "monthly_day": 1,
        "log_days": 14,
    }
    for key, good, bad in (
        (
            "recap_time",
            ("00:00", "23:59"),
            ("24:00", "9:5", "09:60", "9:05", "09:05\n", "٠٩:٠٥", 9),
        ),
        ("weekly_day", (0, 6), (-1, 7, True, "1", None)),
        ("monthly_day", (1, 28), (0, 29, True)),
        ("weekly_recap", (True, False), (1, None)),
        ("monthly_recap", (True, False), (0, "on")),
    ):
        assert all(SETTINGS[key].fits(value) for value in good), key
        assert not any(SETTINGS[key].fits(value) for value in bad), key
