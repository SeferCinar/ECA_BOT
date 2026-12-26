"""Turn yt-dlp error text into a few kinds that can be explained to users."""


class YouTubeError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(kind, message)
        self.kind = kind
        self.message = message  # raw technical text, for logs

    def __str__(self) -> str:
        return self.message


# The kinds that are about our access to YouTube, and not about one video. The first ones tell more
# about the reason.
ACCESS_PROBLEMS = ("cookies", "bot_check", "blocked")

# All but the first two are also used for other sites, and the last two only for local files.
TEXTS = {
    "cookies": "🍪 YouTube çerezleri geçersiz olduğu için YouTube oturumu yenilenmeli.",
    "bot_check": "🤖 YouTube bot doğrulaması istiyor, YouTube oturumu yenilenmeli.",
    "blocked": "🚫 Site istekleri şu an engelliyor, biraz sonra tekrar dene.",
    "unavailable": "🔒 Bu içerik açılamıyor (gizli, silinmiş, kısıtlı veya henüz yayında değil).",
    "network": "🌐 Siteye bağlanılamadı, biraz sonra tekrar dene.",
    "timeout": "⏱️ Site zamanında yanıt vermedi, tekrar dene.",
    "other": "❌ Bilgi alınırken beklenmeyen bir hata oluştu, tekrar dene.",
    "file_missing": "📁 Dosya artık kütüphanede yok.",
    "file_unreadable": "📁 Müzik klasörü şu an okunamıyor, biraz sonra tekrar dene.",
}

# First match wins. A private or age-restricted video also says "sign in ... use --cookies",
# and a rate limit starts with "Video unavailable", so the order matters.
_RULES = (
    ("cookies", ("cookies are no longer valid",)),
    ("bot_check", ("not a bot", "please sign in", "captcha challenge")),
    ("blocked", ("http error 429", "too many requests", "rate-limited", "http error 403",
                 "being blocked")),
    ("unavailable", ("video unavailable", "video is unavailable", "video is not available",
                     "private video", "is private", "confirm your age", "age-restricted",
                     "has been removed", "has been terminated", "in your country",
                     "geo restriction", "members-only", "channel's members",
                     "live event will begin", "premieres in", "premiere will begin",
                     "recording is not available", "music premium", "requires payment",
                     "does not exist", "does the playlist exist",
                     "not a public address")),
    ("timeout", ("timed out",)),
    ("network", ("urlopen error", "name resolution", "getaddrinfo", "failed to resolve '",
                 "connection reset", "connection refused", "network is unreachable")),
)  # fmt: skip


def classify(message: str) -> str:
    text = message.lower().replace("’", "'")
    for kind, needles in _RULES:
        if any(needle in text for needle in needles):
            return kind
    return "other"
