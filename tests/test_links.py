import dataclasses

import pytest

from eca_bot.youtube.links import Collection, OtherUrl, Text, Video, parse

V = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "text,expected",
    [
        (f"https://youtu.be/{V}?si=abc", Video(V)),
        (f"https://www.youtube.com/shorts/{V}", Video(V)),
        (f"https://m.youtube.com/watch?feature=x&v={V}", Video(V)),
        (f"https://music.youtube.com/watch?v={V}&list=RDAMVM{V}", Video(V)),
        ("https://music.youtube.com/playlist?list=PLabc_123", Collection("PLabc_123")),
        ("https://music.youtube.com/browse/MPREb_abc", Collection("MPREb_abc")),
        ("https://soundcloud.com/a/b", OtherUrl("https://soundcloud.com/a/b")),
        ("  eminem lose yourself ", Text("eminem lose yourself")),
        (f"http://youtube.com/watch?v={V}", Video(V)),
        (f"HTTPS://WWW.YouTube.com/watch?v={V}", Video(V)),
        (f"https://youtube.com/live/{V}?si=abc", Video(V)),
        (f"https://www.youtube-nocookie.com/embed/{V}", Video(V)),
        (f"https://youtube-nocookie.com/embed/{V}/", Video(V)),
        (f"youtu.be/{V}", Video(V)),
        (f"www.youtube.com/watch?v={V}", Video(V)),
        (f" <https://youtu.be/{V}> ", Video(V)),
        (f"https://youtu.be/{V}?list=PLabc", Video(V)),
        ("https://www.youtube.com/playlist?list=PLabc", Collection("PLabc")),
        ("https://www.youtube.com/watch?list=PLabc", Collection("PLabc")),
    ],
)
def test_parse(text, expected):
    assert parse(text) == expected


@pytest.mark.parametrize(
    "url",
    [
        f"https://evil-youtube.com/watch?v={V}",
        f"https://youtube.com.evil.test/watch?v={V}",
        f"https://youtube.com@evil.test/watch?v={V}",
        "https://www.youtube.com/",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/watch?v=short&list=RDabc",
        f"https://youtu.be/{V}x",
        "https://youtu.be/",
        "https://www.youtube.com/playlist",
        "https://www.youtube.com/playlist?list=a%20b",
        "https://music.youtube.com/browse/",
        "https://www.youtube.com/@somechannel",
    ],
)
def test_links_without_a_usable_youtube_id(url):
    assert parse(url) == OtherUrl(url)


def test_scheme_is_added_to_a_bare_youtube_link_without_an_id():
    assert parse("youtube.com/@x") == OtherUrl("https://youtube.com/@x")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "ftp://youtu.be/x",
        "file:///etc/passwd",
        f"evil-youtube.com/watch?v={V}",
        "http://[broken",
        "https://",
        "http:// x",
        f"https://youtu.be/{V} great song",
        "<3 song>",
        "AC/DC thunderstruck",
    ],
)
def test_everything_else_is_text(text):
    assert parse(text) == Text(text)


def test_results_are_frozen():
    for result in (Video(V), Collection("PL"), OtherUrl("u"), Text("q")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(result, dataclasses.fields(result)[0].name, "x")
