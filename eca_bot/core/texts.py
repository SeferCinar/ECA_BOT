"""What more than one part of the bot tells its users in the same words."""

import re
import unicodedata

NOTHING_PLAYING = "❌ Şu anda hiçbir şarkı çalmıyor!"
UNEXPECTED = "❌ Beklenmeyen bir hata oluştu, tekrar dene."

# Accents and dots as characters of their own. Marks of other scripts make other letters.
_MARKS = re.compile("[\u0300-\u036f]")

# What shows nothing, besides the format characters: letters and a symbol that are blank...
_BLANK = frozenset("\u115f\u1160\u2800\u3164\uffa0")
# ...and variation selectors, which choose between two looks of the character before them.
_SELECTOR = re.compile("[\u180b-\u180d\u180f\ufe00-\ufe0f\U000e0100-\U000e01ef]")
# Format characters that change how their neighbours look: they join letters or emoji, or, as
# tags, make the flags of England, Scotland and Wales.
_JOINERS = re.compile("[\u200c\u200d\U000e0020-\U000e007f]")


# Not from `locale`: which ones there are depends on the machine.
MONTHS = ("Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık").split()
WEEKDAYS = "Pazartesi Salı Çarşamba Perşembe Cuma Cumartesi Pazar".split()


def hours_and_minutes(seconds: float) -> str:
    """3725 -> "1 sa 2 dk"."""
    hours, minutes = divmod(int(seconds) // 60, 60)
    return f"{hours} sa {minutes} dk" if hours else f"{minutes} dk"


def format_time(seconds: float) -> str:
    """90 -> "1:30", 3723 -> "1:02:03"."""
    hours, rest = divmod(max(0, int(seconds)), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def fold(text: str) -> str:
    """`text` for searching and for comparing names: "ŞARKI", "şarkı" and "sarki" are the same."""
    plain = _MARKS.sub("", unicodedata.normalize("NFKD", text))
    return plain.casefold().replace("ı", "i")


def without_unseen(text: str, *, keep_looks: bool = False) -> str:
    """`text` without characters that show nothing. With `keep_looks`, those that change how
    others look stay, so that emoji are shown as they were typed."""

    def is_kept(char: str) -> bool:
        if _SELECTOR.match(char) or _JOINERS.match(char):
            return keep_looks
        return char not in _BLANK and unicodedata.category(char) != "Cf"

    return "".join(filter(is_kept, text))
