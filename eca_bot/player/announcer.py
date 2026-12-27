from eca_bot.core.events import EventBus
from eca_bot.core.redact import redact
from eca_bot.model import QueueItem, Requester
from eca_bot.player.audio import DeckError
from eca_bot.player.records import Play
from eca_bot.youtube.errors import TEXTS, YouTubeError

# Discord and the panel both show these texts, so they name no command.
VOICE_LOST = (
    "🔌 Ses bağlantısı koptu, çalma durdu. "
    "Kuyruk duruyor, beni yeniden ses kanalına çağırınca devam ederim."
)
_NO_AUDIO = "🔇 Şarkının sesi alınamadı."
_CUT_OFF = "🔇 Şarkının sesi yarıda kesildi ve devam ettirilemedi."
_UNEXPECTED = "❌ Şarkı beklenmeyen bir hata yüzünden çalınamadı."
_END_TEXTS = {
    "ended": "✅ Şarkı bitti: {}",
    "skipped": "⏭️ Şarkı geçildi: {}",
    "failed": "⚠️ Şarkı çalınamadı: {}",
    "stopped": "⏹️ Şarkı durduruldu: {}",
    "back": "⏮️ Önceki şarkıya dönüldü, bırakılan: {}",
}


class Announcer:
    """Words the events of one player. Every method sends one."""

    def __init__(self, bus: EventBus, guild_id: int) -> None:
        self._bus = bus
        self._guild_id = guild_id

    def _emit(self, kind: str, message: str, *, level: str = "info", **data) -> None:
        self._bus.emit(kind, message, level=level, guild_id=self._guild_id, **data)

    def _emit_for(self, item: QueueItem, kind: str, message: str, **data) -> None:
        self._emit(kind, message, op=item.id, track=item.track, **data)

    def changed(self) -> None:
        self._emit("player_changed", "🔄 Çalar güncellendi.", level="debug")

    # --- Songs ---

    def added(self, items: list[QueueItem]) -> None:
        if len(items) == 1:
            text = f"➕ Kuyruğa eklendi: {items[0].track.title}"
            self._emit_for(items[0], "track_added", text)
        elif items:
            text = f"➕ Kuyruğa {len(items)} şarkı eklendi."
            self._emit("track_added", text, count=len(items))

    def preparing(self, item: QueueItem) -> None:
        self._emit_for(item, "track_preparing", f"⏳ Şarkı hazırlanıyor: {item.track.title}")

    def started(self, item: QueueItem) -> None:
        self._emit_for(item, "track_started", f"🎵 Şimdi çalıyor: {item.track.title}")

    def retry(self, item: QueueItem, error: Exception) -> None:
        text = f"🔁 Şarkı açılamadı, bir kez daha deneniyor: {item.track.title}"
        self._emit_for(item, "track_retry", text, level="warning", error=redact(str(error)))

    def resumed(self, item: QueueItem, position: float) -> None:
        text = f"▶️ Kesilen şarkı devam ediyor: {item.track.title}"
        self._emit_for(item, "track_resumed", text, position=round(position, 2))

    def failed(self, play: Play, error: Exception) -> None:
        if isinstance(error, YouTubeError):
            reason = TEXTS.get(error.kind, TEXTS["other"])
        elif isinstance(error, DeckError):
            reason = _CUT_OFF if play.started else _NO_AUDIO
        else:
            reason = _UNEXPECTED
        details = redact(str(error))
        self._emit_for(play.item, "track_failed", reason, level="warning", error=details)

    def ended(self, play: Play, reason: str, by: Requester | None) -> None:
        item = play.item
        self._emit_for(
            item,
            "play_ended",
            _END_TEXTS[reason].format(item.track.title),
            requester_id=item.requester.id,
            requester_name=item.requester.name,
            autoplay=item.autoplay,
            by_id=by.id if by else None,
            by_name=by.name if by else None,
            listened=round(play.heard, 2),
            reason=reason,
        )

    # --- Playback as a whole ---

    def halted(self, failures: int) -> None:
        text = (
            f"🛑 Arka arkaya {failures} şarkı çalınamadı, çalma durdu. "
            "Kuyruk duruyor, çalmayı devam ettirince tekrar denerim."
        )
        self._emit("playback_halted", text, level="warning")

    def autoplay_failed(self, error: Exception | None) -> None:
        text = "📻 Autoplay için uygun bir şarkı bulunamadı."
        details = redact(str(error)) if error else "no new songs found"
        self._emit("autoplay_failed", text, level="warning", error=details)

    def reconnecting(self) -> None:
        text = "🔌 Ses bağlantısı koptu, yeniden bağlanılıyor."
        self._emit("voice_reconnecting", text, level="warning")

    def voice_lost(self, details: str) -> None:
        self._emit("voice_lost", VOICE_LOST, level="warning", error=redact(details))
