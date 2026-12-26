"""The slash commands. What they do is in Commands; here is only what Discord needs."""

import asyncio

import disnake
from disnake.ext import commands as ext

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.settings import Settings
from eca_bot.core.texts import NOTHING_PLAYING, format_time
from eca_bot.discord_ui.card import CardView, build_embed, next_loop_mode
from eca_bot.discord_ui.card_manager import CardManager
from eca_bot.discord_ui.channels import (
    bot_channel,
    channel_name,
    ensure_voice,
    leave_voice,
    require_same_channel,
    tell_leave_wanted,
)
from eca_bot.discord_ui.notices import Notices
from eca_bot.discord_ui.pages import (
    added_text,
    help_embed,
    logs_embed,
    page_count,
    queue_embed,
    search_embed,
)
from eca_bot.discord_ui.pickers import QueueView, SearchView, remove_buttons
from eca_bot.discord_ui.replies import (
    NO_MENTIONS,
    actor_of,
    answer,
    report_error,
)
from eca_bot.discord_ui.text import title_of
from eca_bot.model import Track
from eca_bot.player.audio import FILTERS
from eca_bot.player.interfaces import State
from eca_bot.player.player import MAX_CROSSFADE, MAX_VOLUME
from eca_bot.storage.recorder import Recorder

SEARCH_SECONDS = 60.0
LOG_LINES = 15

# What is left to manage while the bot is in no channel. None of these starts playback.
_WITHOUT_BOT = frozenset("stop filter volume loop crossfade autoplay shuffle remove clear".split())
_LOOP_REPLIES = {
    "off": "➡️ Döngü kapalı.",
    "song": "🔂 Döngü: çalan şarkı tekrar edecek.",
    "queue": "🔁 Döngü: kuyruk bitince baştan başlayacak.",
}


class MusicCog(
    ext.Cog, slash_command_attrs={"contexts": disnake.InteractionContextTypes(guild=True)}
):
    def __init__(
        self,
        bot: ext.InteractionBot,
        commands: Commands,
        settings: Settings,
        recorder: Recorder,
    ) -> None:
        self._bot = bot
        self._commands = commands
        self._recorder = recorder
        self.cards = CardManager(bot, commands, settings)
        self._card_view: CardView | None = None
        self.notices = Notices(bot, commands, settings)
        self._closing: asyncio.Task | None = None

    async def cog_load(self) -> None:
        self._card_view = CardView(self._commands)
        self._bot.add_view(self._card_view)
        self.cards.start()
        self.notices.start()

    async def close(self) -> None:
        """Finish the cards. To be awaited before the bot closes; disnake only unloads cogs."""
        self.notices.stop()
        await self.cards.stop()

    def cog_unload(self) -> None:
        self._closing = asyncio.create_task(self.close())  # nothing is left if it was awaited
        if self._card_view is not None:
            self._card_view.stop()

    async def cog_before_slash_command_invoke(
        self, inter: disnake.ApplicationCommandInteraction
    ) -> None:
        self.notices.use(inter.guild_id, inter.channel)

    async def cog_after_slash_command_invoke(
        self, inter: disnake.ApplicationCommandInteraction
    ) -> None:
        self.cards.offer(inter.guild_id, inter.channel)

    async def cog_slash_command_error(
        self, inter: disnake.ApplicationCommandInteraction, error: Exception
    ) -> None:
        await report_error(inter, error)

    # --- Shared steps ---

    async def _ensure_voice(self, inter: disnake.Interaction) -> None:
        await ensure_voice(inter, self._commands)
        self.cards.use(inter.guild_id, inter.channel)

    def _checking(self, inter: disnake.Interaction, action: str):
        """Around the checks before a command, so that the log shows the refused ones too."""
        return self._commands.recorded(action, inter.guild_id, actor_of(inter), only_failure=True)

    async def _do(self, inter: disnake.Interaction, action: str, **args):
        with self._checking(inter, action):
            require_same_channel(inter, also_without_bot=action in _WITHOUT_BOT)
        return await self._commands.do(inter.guild_id, action, actor_of(inter), **args)

    # --- Voice channel ---

    @ext.slash_command(description="Botu ses kanalına çağır")
    async def join(self, inter: disnake.ApplicationCommandInteraction):
        await inter.response.defer()
        with self._commands.recorded("join", inter.guild_id, actor_of(inter)):
            before = bot_channel(inter.guild)
            await self._ensure_voice(inter)
            here = bot_channel(inter.guild)
            if here is None:
                raise UserError("🔌 Ses kanalından hemen çıkarıldım, tekrar dene.")
            player = self._commands.player(inter.guild_id)
            if player.state is State.IDLE and player.queue.items:
                player.resume()
        name = channel_name(here)
        if before is None:
            await answer(inter, f"✅ **{name}** kanalına katıldım!")
        elif before != here:
            await answer(inter, f"✅ **{name}** kanalına taşındım!")
        else:
            await answer(inter, f"✅ **{name}** kanalındayım!")

    @ext.slash_command(description="Botu ses kanalından çıkar (kuyruk korunur)")
    async def leave(self, inter: disnake.ApplicationCommandInteraction):
        await inter.response.defer()
        with self._commands.recorded("leave", inter.guild_id, actor_of(inter)):
            require_same_channel(inter, also_without_bot=True)
            # Now, as what follows can fail or take long: the bot must not come back by itself.
            tell_leave_wanted(inter.guild_id, self._commands)
            if bot_channel(inter.guild) is None:
                raise UserError("❌ Zaten hiçbir ses kanalında değilim!")
            await leave_voice(inter, self._commands)
        await answer(inter, "👋 Ses kanalından ayrıldım!")

    # --- Adding songs ---

    @ext.slash_command(description="Müzik çal: şarkı adı veya link")
    async def play(
        self,
        inter: disnake.ApplicationCommandInteraction,
        query: str = ext.Param(description="Şarkı adı veya YouTube linki"),
        download: str = ext.Param(
            default="off",
            choices={"aç": "on", "kapat": "off"},
            description="Açarsan şarkı MP3 olarak müzik klasörüne de kaydedilir (listeler hariç)",
        ),
    ):
        await inter.response.defer()
        with self._checking(inter, "play"):
            await self._ensure_voice(inter)
        added = await self._commands.play(
            inter.guild_id, query, actor_of(inter), download=download == "on"
        )
        await answer(inter, added_text(added))

    @ext.slash_command(description="YouTube'da şarkı ara ve seç")
    async def search(
        self,
        inter: disnake.ApplicationCommandInteraction,
        query: str = ext.Param(description="Arama terimi"),
    ):
        await inter.response.defer()
        tracks = await self._commands.search(query, actor_of(inter), inter.guild_id)
        view = SearchView(inter.author.id, tracks, self._choose, self._checking)
        await answer(inter, embed=search_embed(tracks), view=view)
        try:
            async with asyncio.timeout(SEARCH_SECONDS):
                await view.wait()
        except TimeoutError:
            view.stop()
            await remove_buttons(inter)

    async def _choose(self, inter: disnake.MessageInteraction, track: Track) -> None:
        with self._checking(inter, "add_track"):
            await self._ensure_voice(inter)
        added = await self._commands.add_track(inter.guild_id, track, actor_of(inter))
        await inter.edit_original_response(
            added_text(added), embed=None, allowed_mentions=NO_MENTIONS
        )

    # --- Playback ---

    @ext.slash_command(description="Şarkıyı geç")
    async def skip(self, inter: disnake.ApplicationCommandInteraction):
        skipped = await self._do(inter, "skip")
        await answer(inter, f"⏭️ Şarkı geçildi: **{title_of(skipped.track)}**")

    @ext.slash_command(description="Önceki şarkıya dön (5 sn'den fazla çaldıysa başa sarar)")
    async def previous(self, inter: disnake.ApplicationCommandInteraction):
        before = self._commands.player(inter.guild_id).current
        item = await self._do(inter, "previous")
        self.cards.use(inter.guild_id, inter.channel)
        if item is before:
            await answer(inter, "⏮️ Şarkı başa sarıldı!")
        else:
            await answer(inter, f"⏮️ Önceki şarkı: **{title_of(item.track)}**")

    @ext.slash_command(description="Müziği durdur ve kuyruğu temizle")
    async def stop(self, inter: disnake.ApplicationCommandInteraction):
        await self._do(inter, "stop")
        await answer(inter, "⏹️ Müzik durduruldu ve kuyruk temizlendi!")

    @ext.slash_command(description="Müziği duraklat")
    async def pause(self, inter: disnake.ApplicationCommandInteraction):
        await self._do(inter, "pause")
        await answer(inter, "⏸️ Müzik duraklatıldı!")

    @ext.slash_command(description="Müziği devam ettir")
    async def resume(self, inter: disnake.ApplicationCommandInteraction):
        await self._do(inter, "resume")
        self.cards.use(inter.guild_id, inter.channel)  # it may have started the queue
        await answer(inter, "▶️ Müzik devam ediyor!")

    @ext.slash_command(description="Şarkıda belirli bir yere atla")
    async def seek(
        self,
        inter: disnake.ApplicationCommandInteraction,
        position: str = ext.Param(description="Konum: 1:30, 90 (saniye), +15 (ileri), -10 (geri)"),
    ):
        await inter.response.defer()
        reached = await self._do(inter, "seek", to=position)
        await answer(inter, f"⏩ **{format_time(reached)}** konumuna atlandı!")

    # --- Queue ---

    @ext.slash_command(description="Kuyruğu göster")
    async def queue(self, inter: disnake.ApplicationCommandInteraction):
        player = self._commands.player(inter.guild_id)
        if player.current is None and not player.queue.items:
            raise UserError("📭 Kuyruk boş!")
        view = QueueView(player, inter) if page_count(player) > 1 else None
        await answer(inter, embed=queue_embed(player), view=view)

    @ext.slash_command(description="Kuyruktan şarkı kaldır")
    async def remove(
        self,
        inter: disnake.ApplicationCommandInteraction,
        position: int = ext.Param(
            ge=1, description="Kaldırılacak şarkının sırası (/queue listesindeki numara)"
        ),
    ):
        item = await self._do(inter, "remove", position=position)
        await answer(inter, f"🗑️ **{title_of(item.track)}** kuyruktan kaldırıldı!")

    @ext.slash_command(description="Kuyruğu temizle")
    async def clear(self, inter: disnake.ApplicationCommandInteraction):
        count = await self._do(inter, "clear")
        await answer(inter, f"🗑️ Kuyruktan {count} şarkı silindi!" if count else "📭 Kuyruk boş!")

    @ext.slash_command(description="Kuyruğu karıştır")
    async def shuffle(self, inter: disnake.ApplicationCommandInteraction):
        await self._do(inter, "shuffle")
        await answer(inter, "🔀 Kuyruk karıştırıldı!")

    # --- Settings ---
    # They are answered after they were saved, which can take longer than Discord waits.

    @ext.slash_command(description="Döngü modu: şarkıyı ya da kuyruğu tekrarla")
    async def loop(
        self,
        inter: disnake.ApplicationCommandInteraction,
        mode: str | None = ext.Param(
            default=None,
            choices={"kapalı": "off", "şarkı": "song", "kuyruk": "queue"},
            description="Boş bırakırsan kapalı → şarkı → kuyruk arasında geçer",
        ),
    ):
        await inter.response.defer()
        if mode is None:
            mode = next_loop_mode(self._commands.player(inter.guild_id).queue.loop)
        await self._do(inter, "loop", mode=mode)
        await answer(inter, _LOOP_REPLIES[mode])

    @ext.slash_command(description="Ses filtresi: bassboost, nightcore, slowed + reverb, 8D")
    async def filter(
        self,
        inter: disnake.ApplicationCommandInteraction,
        effect: str = ext.Param(
            choices={"kapalı": "off"} | {label: name for name, (label, *_) in FILTERS.items()},
            description="Uygulanacak filtre (çalan şarkıya kaldığı yerden uygulanır)",
        ),
    ):
        await inter.response.defer()
        await self._do(inter, "filter", name=effect)
        label = FILTERS[effect][0] if effect in FILTERS else "kapalı"
        await answer(inter, f"🎛️ Filtre: **{label}**")

    @ext.slash_command(description="Şarkılar arası geçiş: biten şarkı kısılırken sıradaki yükselir")
    async def crossfade(
        self,
        inter: disnake.ApplicationCommandInteraction,
        seconds: int | None = ext.Param(
            default=None,
            ge=0,
            le=MAX_CROSSFADE,
            description="Geçiş süresi, saniye (0 = kapalı). Boş bırakırsan mevcut değeri gösterir",
        ),
    ):
        await inter.response.defer()
        if seconds is not None:
            await self._do(inter, "crossfade", seconds=seconds)
        else:
            seconds = self._commands.player(inter.guild_id).crossfade
        if seconds:
            await answer(inter, f"🌊 Şarkı geçişi: **{seconds} sn**")
        else:
            await answer(inter, "➡️ Şarkı geçişi kapalı, şarkılar arka arkaya çalar.")

    @ext.slash_command(description="Ses seviyesini ayarla")
    async def volume(
        self,
        inter: disnake.ApplicationCommandInteraction,
        vol: int | None = ext.Param(
            default=None,
            ge=0,
            le=MAX_VOLUME,
            description=f"Ses seviyesi (0-{MAX_VOLUME}). Boş bırakırsan mevcut değeri gösterir",
        ),
    ):
        await inter.response.defer()
        if vol is None:
            current = self._commands.player(inter.guild_id).volume
            await answer(inter, f"🔊 Mevcut ses seviyesi: %{current}")
            return
        await self._do(inter, "volume", level=vol)
        await answer(inter, f"🔊 Ses seviyesi %{vol} olarak ayarlandı!")

    @ext.slash_command(description="Kuyruk bitince benzer şarkılarla devam et (aç/kapat)")
    async def autoplay(
        self,
        inter: disnake.ApplicationCommandInteraction,
        state: str | None = ext.Param(
            default=None,
            choices={"aç": "on", "kapat": "off"},
            description="Aç ya da kapat (boş bırakırsan mevcut durumu tersine çevirir)",
        ),
    ):
        await inter.response.defer()
        if await self._do(inter, "autoplay", on=None if state is None else state == "on"):
            text = "📻 Autoplay açık! Kuyruk bitince benzer şarkılarla devam edeceğim."
        else:
            text = "📻 Autoplay kapalı."
        await answer(inter, text)

    # --- Information ---

    @ext.slash_command(description="Şu an çalan şarkıyı göster")
    async def nowplaying(self, inter: disnake.ApplicationCommandInteraction):
        player = self._commands.player(inter.guild_id)
        if player.current is None:
            raise UserError(NOTHING_PLAYING)
        await answer(inter, embed=build_embed(player))

    @ext.slash_command(description="Botun son yaptıklarını göster (yalnızca sana)")
    async def logs(self, inter: disnake.ApplicationCommandInteraction):
        await inter.response.defer(ephemeral=True)
        events = await self._recorder.recent_events(inter.guild_id, LOG_LINES)
        await answer(inter, embed=logs_embed(events))

    @ext.slash_command(description="Tüm komutlar hakkında bilgi göster")
    async def help(self, inter: disnake.ApplicationCommandInteraction):
        await answer(inter, embed=help_embed(self._bot.all_slash_commands.values()))
