"""/settings: what whoever manages the server decides for all."""

import asyncio
from datetime import datetime
from functools import cache
from typing import Any
from zoneinfo import ZoneInfo, available_timezones

import disnake
from disnake.ext import commands as ext

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.settings import (
    MAX_LEAVE_AFTER,
    MAX_LEAVE_MESSAGE,
    SETTINGS,
    Settings,
    check,
)
from eca_bot.core.texts import fold
from eca_bot.discord_ui.channels import require_writable
from eca_bot.discord_ui.notices import Notices
from eca_bot.discord_ui.pages import settings_embed
from eca_bot.discord_ui.replies import actor_of, answer, report_error
from eca_bot.discord_ui.text import safe

SUGGESTIONS = 25  # Discord takes no more


@cache
def _timezones() -> list[str]:
    return sorted(available_timezones())


class SettingsCog(
    ext.Cog, slash_command_attrs={"contexts": disnake.InteractionContextTypes(guild=True)}
):
    """Every answer is only for the one who asked, and tells what happens from now on."""

    def __init__(self, commands: Commands, settings: Settings, notices: Notices) -> None:
        self._commands = commands
        self._settings = settings
        self._notices = notices

    async def cog_before_slash_command_invoke(
        self, inter: disnake.ApplicationCommandInteraction
    ) -> None:
        self._notices.use(inter.guild_id, inter.channel)

    async def cog_slash_command_error(
        self, inter: disnake.ApplicationCommandInteraction, error: Exception
    ) -> None:
        await report_error(inter, error)

    def _checking(self, inter: disnake.Interaction):
        """Around what can refuse a change, so that the log shows the refused ones too."""
        return self._commands.recorded(
            "set_setting", inter.guild_id, actor_of(inter), only_failure=True
        )

    async def _change(
        self,
        inter: disnake.Interaction,
        values: dict[str, Any],
        channel: disnake.TextChannel | None = None,
        *,
        embeds: bool = False,
    ) -> None:
        """Save `values`, or none of them if one is refused. `channel` is the one among them."""
        with self._checking(inter):
            if channel is not None:
                require_writable(channel, embeds=embeds)
            for key, value in values.items():
                check(key, value)
        for key, value in values.items():
            await self._commands.set_setting(inter.guild_id, key, value, actor_of(inter))

    @ext.slash_command(description="Botun bu sunucudaki ayarları")
    @ext.default_member_permissions(manage_guild=True)
    async def settings(self, inter: disnake.ApplicationCommandInteraction):
        await inter.response.defer(ephemeral=True)  # then the sub command goes on

    @settings.sub_command(description="Bütün ayarları göster")
    async def show(self, inter: disnake.ApplicationCommandInteraction):
        values = {key: self._settings.get(inter.guild_id, key) for key in SETTINGS}
        await answer(inter, embed=settings_embed(values))

    @settings.sub_command(description="Ses eşitleme: bütün şarkılar aynı yükseklikte çalsın")
    async def normalize(
        self,
        inter: disnake.ApplicationCommandInteraction,
        state: str = ext.Param(choices={"aç": "on", "kapat": "off"}, description="Aç ya da kapat"),
    ):
        await self._change(inter, {"normalize": state == "on"})
        if state == "on":
            text = "🎚️ Ses eşitleme açık: sıradaki şarkıdan itibaren hepsi aynı yükseklikte çalar."
        else:
            text = "🎚️ Ses eşitleme kapalı: sıradaki şarkıdan itibaren hepsi kendi sesiyle çalar."
        await answer(inter, text)

    @settings.sub_command(description="Boş ses kanalından ayrılma (vermediğin seçenek değişmez)")
    async def leave(
        self,
        inter: disnake.ApplicationCommandInteraction,
        minutes: int | None = ext.Param(
            default=None,
            ge=0,
            le=MAX_LEAVE_AFTER,
            description="Kanal kaç dakika boş kalınca ayrılayım (0 = hiç ayrılma)",
        ),
        channel: disnake.TextChannel | None = ext.Param(
            default=None, description="Ayrılınca mesaj yazacağım kanal"
        ),
        message: str | None = ext.Param(
            default=None,
            max_length=MAX_LEAVE_MESSAGE,
            description="Mesaj; {channel} yerine kanalın adı, {minutes} yerine dakika yazılır",
        ),
        silent: bool = ext.Param(default=False, description="Ayrılınca mesaj yazma"),
    ):
        given = {
            "leave_after": minutes,
            "leave_channel": None if channel is None else channel.id,
            "leave_message": message,
        }
        values = {key: value for key, value in given.items() if value is not None}
        with self._checking(inter):
            if silent and channel is not None:
                raise UserError("❌ `silent` mesajı kapatır, `channel` açar: birini seç!")
            if silent:
                values["leave_channel"] = None
            if not values:
                raise UserError(
                    "❌ Neyi değiştireyim? `minutes`, `channel`, `message` ya da `silent` seç."
                )
        await self._change(inter, values, channel)
        await answer(inter, self._leave_text(inter.guild_id))

    def _leave_text(self, guild_id: int) -> str:
        minutes = self._settings.get(guild_id, "leave_after")
        channel_id = self._settings.get(guild_id, "leave_channel")
        if not minutes:
            return "👋 Ses kanalı boşalsa da ayrılmam."
        text = f"👋 Ses kanalı {minutes} dakika boş kalınca ayrılırım"
        if channel_id is None:
            return f"{text}, mesaj yazmam. Mesaj için `channel` seç."
        message = safe(self._settings.get(guild_id, "leave_message"), 1000)
        return f"{text} ve <#{channel_id}> kanalına şunu yazarım:\n{message}"

    @settings.sub_command(description="Şimdi çalıyor kartının kanalı")
    async def card(
        self,
        inter: disnake.ApplicationCommandInteraction,
        channel: disnake.TextChannel | None = ext.Param(
            default=None, description="Boş bırakırsan kart son komutun yazıldığı kanalda görünür"
        ),
    ):
        channel_id = None if channel is None else channel.id
        await self._change(inter, {"card_channel": channel_id}, channel, embeds=True)
        where = "son komutun yazıldığı kanalda" if channel is None else f"<#{channel_id}> kanalında"
        await answer(inter, f"🎵 Kart bundan sonra {where} görünecek.")

    @settings.sub_command(description="Sorun olunca kime, nerede haber vereyim")
    async def alerts(
        self,
        inter: disnake.ApplicationCommandInteraction,
        channel: disnake.TextChannel | None = ext.Param(
            default=None, description="Boş bırakırsan uyarı son komutun yazıldığı kanala gider"
        ),
        user: disnake.User | None = ext.Param(
            default=None, description="Etiketlenecek kişi. Boş bırakırsan kimse etiketlenmez"
        ),
    ):
        values = {
            "alert_channel": None if channel is None else channel.id,
            "alert_user": None if user is None else user.id,
        }
        await self._change(inter, values, channel)
        where = "son komutun yazıldığı kanala" if channel is None else f"<#{channel.id}> kanalına"
        who = "kimse etiketlenmeyecek" if user is None else f"<@{user.id}> etiketlenecek"
        await answer(inter, f"🔔 Uyarılar bundan sonra {where} yazılacak, {who}.")

    @settings.sub_command(description="Saat dilimi")
    async def timezone(
        self,
        inter: disnake.ApplicationCommandInteraction,
        name: str = ext.Param(description="Örnek: Europe/Istanbul"),
    ):
        await self._change(inter, {"timezone": name})
        now = datetime.now(ZoneInfo(name))
        await answer(inter, f"🕒 Saat dilimi artık `{name}`, orada saat {now:%H:%M}.")

    @timezone.autocomplete("name")
    async def _suggest_timezones(
        self, inter: disnake.ApplicationCommandInteraction, typed: str
    ) -> list[str]:
        wanted = fold(typed.strip()).replace(" ", "_")
        zones = await asyncio.to_thread(_timezones)  # the first time it reads many files
        return [zone for zone in zones if wanted in fold(zone)][:SUGGESTIONS]
