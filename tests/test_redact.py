import pytest

from eca_bot.core.redact import redact


@pytest.mark.parametrize(
    "text",
    [
        "https://a/v?n=1&sig=SECRET&x=2 failed",
        "opening videoplayback?expire=1&sig=SECRET",
        "sig=SECRET",
        "LSIG=SECRET&x=1",
        "{'signature': 1} signature='SECRET'",
        'pot="SECRET"',
        "next=https%3A%2F%2Fa%2Fv%3Fexpire%3D1%26sig%3DSECRET%253D%26lsig%3DSECRET",
        "url=https%253A%252F%252Fa%253Fpot%253DSECRET",
        "/hls/sig/SECRET/lsig/SECRET/pot/SECRET/index.m3u8",
        "/HLS/SIG/SECRET/index.m3u8",
        "next=https%3A%2F%2Fa%2Fsig%2FSECRET%2Fx",
        "next=https%253a%252f%252fa%252fLSig%252fSECRET%252fx",
        "/sig/A%2FSECRET/index.m3u8",
        "proxy http://user:SECRET@proxy:8080 failed",
        "proxy http://user:a@SECRET@proxy:8080 failed",
        "Cookie: SID=SECRET; HSID=SECRET",
        "first\nauthorization: Bearer SECRET\nlast",
    ],
)
def test_secrets_are_hidden(text):
    assert "SECRET" not in redact(text)


def test_the_rest_stays_readable():
    assert (
        redact("a?expire=1&sig=SECRET&itag=251 HTTP 403") == "a?expire=1&sig=...&itag=251 HTTP 403"
    )
    assert redact("https://a/v?sig=SECRET: 403 Forbidden") == "https://a/v 403 Forbidden"
    assert redact("Cookie: SECRET\nlast") == "Cookie: ...\nlast"
    encoded = "https%3A%2F%2Fa%2Fsig%2FSECRET%2Findex.m3u8 failed"
    assert redact(encoded) == "https%3A%2F%2Fa%2Fsig%2F...%2Findex.m3u8 failed"
    plain = "The provided YouTube account cookies are no longer valid. Use --cookies"
    assert redact(plain) == plain
