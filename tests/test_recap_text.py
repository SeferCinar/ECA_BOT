"""What a recap says. Everything is plain text: who shows it escapes it."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from eca_bot.core.recap_text import recap_view
from eca_bot.model import Track
from eca_bot.storage.stats import Person, Report, Summary, Titles

TZ = "Europe/Istanbul"
NONE = Titles(None, None, None, None, None, None)
SONG = Track("yt:a", "Şarkı", "Sanatçı", 200)


def moment(text, tz=TZ):
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(tz)).timestamp()


WEEK = moment("2026-12-20T21:00"), moment("2026-12-27T21:00")
MONTH = moment("2026-12-01"), moment("2027-01-01")


def summary(plays=142, **changes):
    values = {
        "plays": plays,
        "listened": 9 * 3600 + 40 * 60 + 59,
        "autoplay": 0,
        "busiest_hour": None,
        "songs": [],
        "artists": [],
        "requesters": [],
        "skipped": [],
    }
    return Summary(**values | changes)


def report(titles=NONE, **changes):
    return Report(summary(**changes), [[0] * 24] * 7, [], "day", titles)


def view(kind="weekly", titles=NONE, before=0, period=None, tz=TZ, **changes):
    since, until = period or (WEEK if kind == "weekly" else MONTH)
    return recap_view(kind, report(titles, **changes), summary(before), since, until, tz)


def test_weekly_and_monthly_titles():
    assert view().title == "📅 Haftanın özeti (20–27 Aralık)"
    assert view("monthly").title == "🗓️ Aralık ayının özeti"
    period = moment("2026-12-27T21:00"), moment("2027-01-03T21:00")
    assert view(period=period).title == "📅 Haftanın özeti (27 Aralık – 3 Ocak)"
    # 00:30 there is still the day before in UTC.
    period = moment("2026-12-21T00:30"), moment("2026-12-28T00:30")
    assert view(period=period).title == "📅 Haftanın özeti (21–28 Aralık)"
    assert view(period=period, tz="UTC").title == "📅 Haftanın özeti (20–27 Aralık)"


def test_everything_there_is():
    titles = Titles(
        dj=Person(1, "Emre", 42),
        night_owl=Person(2, "Ada", 12),
        skipped=(SONG, 6),
        impatient=Person(3, "Can", 15),
        explorer=Person(1, "Emre", 31),
        obsession=(Person(2, "Ada", 9), SONG),
    )
    found = view(
        titles=titles,
        songs=[(Track(f"yt:{n}", f"Ş{n}", "S" if n else ""), 9 - n) for n in range(8)],
        artists=[(f"S{n}", 9 - n) for n in range(8)],
        busiest_hour=9,
        autoplay=71,
    )
    assert found.intro == "142 şarkı, 9 sa 40 dk müzik."
    sections = dict(found.sections)
    assert list(sections) == [
        "🔥 En çok çalınanlar",
        "🎤 En çok çalınan sanatçılar",
        "🏆 Unvanlar",
        "✨ Ayrıca",
    ]
    songs, artists, honours, more = sections.values()
    assert songs[:2] == ("1. Ş0, 9 kez", "2. Ş1 · S, 8 kez") and len(songs) == 5
    assert artists == ("1. S0, 9 şarkı", "2. S1, 8 şarkı", "3. S2, 7 şarkı")
    assert honours == (
        "🎧 Haftanın DJ'i: Emre, 42 şarkı açtı",
        "🦉 Gece Kuşu: Ada, gece yarısından sonra 12 şarkı",
        "⏭️ En Çok Geçilen Şarkı: Şarkı, 6 kez",
        "😤 Sabırsız: Can, 15 şarkıyı geçti",
        "🧭 Kaşif: Emre, 31 farklı şarkı",
        '🔁 Takıntı: Ada, "Şarkı" şarkısını 9 kez açtı',
    )
    assert more == ("⏰ En yoğun saat: 09:00", "📻 Autoplay'in payı: %50")
    assert "Ayın DJ'i" in dict(view("monthly", titles).sections)["🏆 Unvanlar"][0]


def test_missing_titles_have_no_line():
    assert view().sections == ()
    found = view(titles=Titles(None, None, None, None, Person(1, "Emre", 5), None))
    assert found.sections == (("🏆 Unvanlar", ("🧭 Kaşif: Emre, 5 farklı şarkı",)),)


@pytest.mark.parametrize(
    "kind, before, now, sentence",
    [
        ("weekly", 100, 120, " Geçen haftadan %20 fazla."),
        ("monthly", 100, 65, " Geçen aydan %35 az."),
        ("weekly", 100, 110, " Geçen haftadan %10 fazla."),
        ("weekly", 100, 105, ""),
        ("weekly", 1000, 1099, ""),
        ("weekly", 9, 90, ""),
        ("weekly", 0, 90, ""),
    ],
)
def test_comparison_only_if_it_says_something(kind, before, now, sentence):
    assert view(kind, before=before, plays=now).intro == f"{now} şarkı, 9 sa 40 dk müzik.{sentence}"


def test_nothing_played_gives_none():
    assert view(plays=0) is None


def test_names_stay_as_they_are():
    nasty = "*_[x](y)"
    song = Track("yt:a", nasty, nasty)
    found = view(
        titles=Titles(Person(1, nasty, 5), None, None, None, None, None), songs=[(song, 1)]
    )
    songs, honours = (lines for _, lines in found.sections)
    assert songs == (f"1. {nasty} · {nasty}, 1 kez",) and nasty in honours[0]


def test_address_as_a_title_hides_its_secrets():
    link = "https://example.com/a.mp3?token=geheim"
    song = Track(f"url:{link}", link, url=link)
    titles = Titles(None, None, (song, 2), None, None, (Person(1, "Ada", 3), song))
    text = str(view(titles=titles, songs=[(song, 3)]))
    assert "example.com/a.mp3" in text and "geheim" not in text
