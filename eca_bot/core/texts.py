"""What more than one part of the bot tells its users in the same words."""

import re
import unicodedata

NOTHING_PLAYING = "❌ Şu anda hiçbir şarkı çalmıyor!"
UNEXPECTED = "❌ Beklenmeyen bir hata oluştu, tekrar dene."

# Accents and dots as characters of their own. Marks of other scripts make other letters.
_MARKS = re.compile("[\u0300-\u036f]")


def format_time(seconds: float) -> str:
    """90 -> "1:30", 3723 -> "1:02:03"."""
    hours, rest = divmod(max(0, int(seconds)), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def fold(text: str) -> str:
    """`text` for searching and for comparing names: "ŞARKI", "şarkı" and "sarki" are the same."""
    plain = _MARKS.sub("", unicodedata.normalize("NFKD", text))
    return plain.casefold().replace("ı", "i")
