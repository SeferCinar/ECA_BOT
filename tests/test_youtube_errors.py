import pytest

from eca_bot.youtube.errors import TEXTS, YouTubeError, classify

KINDS = {"cookies", "bot_check", "blocked", "unavailable", "network", "timeout", "other"} | {
    "file_missing",  # not from yt-dlp, like the next
    "file_unreadable",
}
# yt-dlp appends this to every "sign in" reason, so "cookies" alone must not decide the kind.
HINT = "Use --cookies-from-browser or --cookies for the authentication"


@pytest.mark.parametrize(
    "msg,kind",
    [
        ("Sign in to confirm you're not a bot", "bot_check"),
        ("Sign in to confirm you’re not a bot", "bot_check"),
        (f"SIGN IN TO CONFIRM YOU’RE NOT A BOT. {HINT}", "bot_check"),
        (f"Please sign in. {HINT}", "bot_check"),
        ("YouTube is requiring a captcha challenge before playback", "bot_check"),
        ("The provided YouTube account cookies are no longer valid", "cookies"),
        ("HTTP Error 429: Too Many Requests", "blocked"),
        ("HTTP Error 403: Forbidden", "blocked"),
        (
            "Video unavailable. This content isn't available, try again later. The current "
            "session has been rate-limited by YouTube for up to an hour.",
            "blocked",
        ),
        ("All player responses are invalid. Your IP is likely being blocked by Youtube", "blocked"),
        ("Video unavailable. This video is private", "unavailable"),
        (f"Private video. Sign in if you've been granted access. {HINT}", "unavailable"),
        (f"Sign in to confirm your age. {HINT}", "unavailable"),
        ("Video unavailable. This video has been removed by the uploader", "unavailable"),
        ("The uploader has not made this video available in your country", "unavailable"),
        ("This video is not available from your location due to geo restriction", "unavailable"),
        ("Join this channel to get access to members-only content like this video", "unavailable"),
        ("This video is available to this channel’s members on level: X", "unavailable"),
        ("This live event will begin in a few moments.", "unavailable"),
        ("Premieres in 5 hours", "unavailable"),
        ("Premiere will begin shortly", "unavailable"),
        ("This video is only available to Music Premium members", "unavailable"),
        ("This video requires payment to watch.", "unavailable"),
        ("This live stream recording is not available.", "unavailable"),
        ("YouTube said: The playlist does not exist.", "unavailable"),
        ("Failed to resolve url (does the playlist exist?)", "unavailable"),
        ("this is not a public address", "unavailable"),
        ("<urlopen error [Errno -3] Temporary failure in name resolution>", "network"),
        ("Failed to resolve 'www.youtube.com' ([Errno 11001] getaddrinfo failed)", "network"),
        ("[Errno 104] Connection reset by peer", "network"),
        ("<urlopen error timed out>", "timeout"),
        ("HTTPSConnectionPool(host='www.youtube.com', port=443): Read timed out.", "timeout"),
        ("Requested format is not available", "other"),
        ("something new", "other"),
        ("", "other"),
    ],
)
def test_classify(msg, kind):
    assert classify(msg) == kind


def test_every_kind_has_a_turkish_text():
    assert set(TEXTS) == KINDS
    for text in TEXTS.values():
        assert not text[0].isalnum() and text.endswith(".")


@pytest.mark.parametrize("kind", ["network", "timeout", "blocked", "unavailable", "other"])
def test_texts_for_other_sites_do_not_blame_youtube(kind):
    assert "YouTube" not in TEXTS[kind]


def test_error_keeps_kind_and_raw_message():
    error = YouTubeError("blocked", "HTTP Error 429")
    assert (error.kind, error.message, str(error)) == (
        "blocked",
        "HTTP Error 429",
        "HTTP Error 429",
    )
