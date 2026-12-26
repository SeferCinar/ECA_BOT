"""What more than one part of the bot tells its users in the same words."""

NOTHING_PLAYING = "❌ Şu anda hiçbir şarkı çalmıyor!"
UNEXPECTED = "❌ Beklenmeyen bir hata oluştu, tekrar dene."


def format_time(seconds: float) -> str:
    """90 -> "1:30", 3723 -> "1:02:03"."""
    hours, rest = divmod(max(0, int(seconds)), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"
