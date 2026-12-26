# ECA-BOT v2 Aşama 0 ve 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ağ ve ses risklerini cevaplamak, sonra Discord'dan komutla güvenilir müzik çalan, ne yaptığını loglayan v2 çekirdeğini Coolify'a kurulabilir hale getirmek.

**Architecture:** Tek asyncio süreci. `Player` Discord'u tanımaz; `Output` arayüzünden sesi, `Resolver` arayüzünden YouTube'u kullanır. Ses bağlantısı başına tek bir `Mixer` sürekli çalar, şarkılar onun içinde değişir; böylece şarkı geçişleri Discord'un "bitti" bildirimine bağlı kalmaz. yt-dlp ayrı süreçte, satır başına bir JSON ile konuşur.

**Tech Stack:** Python 3.14, disnake 2.12 + dave.py, yt-dlp + yt-dlp-ejs, Deno, FFmpeg, ytmusicapi, aiohttp, SQLite, uv, pytest, Docker, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-26-eca-bot-v2-design.md`

## Global Constraints

- `requires-python = ">=3.14"`. Çalışma zamanı bağımlılıkları yalnızca: `disnake[voice]>=2.12.2`, `yt-dlp[default]`, `ytmusicapi`, `bgutil-ytdlp-pot-provider`. aiohttp ve audioop-lts disnake ile gelir. Geliştirme: `pytest`, `pytest-asyncio`, `ruff`.
- Sürümler `uv.lock` ile sabitlenir.
- `eca_bot/player/` ve `eca_bot/core/` altında `import disnake` yasak (Görev 3'teki test bunu denetler).
- Kullanıcıya görünen metinler Türkçe ve v1 tonunda (emoji ile başlar). Kod ve olay adları İngilizce.
- Token, cookie ve imzalı ses adresleri loga yazılmaz.
- Zorunlu ortam değişkeni yalnızca `DISCORD_TOKEN`. Varsayılanlar: `DATA_DIR=data`, `POT_PROVIDER_BASE_URL` boş (boşsa PO token servisi kullanılmaz).
- Hiçbir port dışarı açılmaz; süreç 8080'i dinler.
- Süreler: ilk ses 15 sn, işçi yanıtı 45 sn, işçi boşta 600 sn, ses yeniden bağlanma 60 sn, erken bitiş eşiği 10 sn, art arda hata sınırı 3, takılı ses 15 sn.
- Kaynak hedefleri: boşta 120 MB altı, çalarken bir çekirdeğin %10'undan az, imaj 500 MB altı.
- Aşama 1 varsayılanları: ses %50, crossfade 6 sn, ses eşitleme açık. Kalıcı ayarlar Aşama 2'dedir.
- Commit mesajları oturumdaki attribution satırıyla biter. Push yalnızca kullanıcı onayıyla.

## Review Focus

1. Bot boştayken iki kişi aynı anda `/play` yazar → bir şarkı başlar, diğeri kuyruğa girer; hiçbiri kaybolmaz. (Görev 8)
2. Şarkı hazırlanırken `/skip` gelir → geç kalan hazırlık eski şarkıyı başlatmaz. (Görev 8)
3. Kullanıcı `youtu.be/...?si=`, `shorts/`, `music.youtube.com/watch?v=..&list=RD..` yapıştırır → tek şarkı olarak tanınır, yüzlerce şarkılık radyo kuyruğa dolmaz. (Görev 4)
4. Süresi bilinmeyen canlı yayın çalınır → crossfade ve "erken bitti" mantığı devreye girmez. (Görev 9)
5. Başlıkta markdown işaretleri veya 256'dan uzun metin var → kart hata vermeden, biçimi bozulmadan görünür. (Görev 12)

## Dosya yapısı

| Dosya | Sorumluluk |
|---|---|
| `tools/netcheck.py` | Sunucuda ağ denemesi (Aşama 0) |
| `tools/voicecheck.py` | disnake ile ses denemesi (Aşama 0) |
| `eca_bot/model.py` | `Track`, `Requester`, `QueueItem`, `Stream`, `Actor`, `Priority`, `Job` |
| `eca_bot/config.py` | Ortam değişkenleri |
| `eca_bot/core/events.py` | `EventBus` |
| `eca_bot/core/errors.py` | `UserError` |
| `eca_bot/core/commands.py` | Komut katmanı |
| `eca_bot/player/queue.py` | Kuyruk, döngü, geçmiş |
| `eca_bot/player/audio.py` | `Deck`: bir FFmpeg süreci |
| `eca_bot/player/mixer.py` | `Mixer`: geçiş, ses seviyesi |
| `eca_bot/player/player.py` | Durum makinesi |
| `eca_bot/youtube/links.py` | Link tanıma |
| `eca_bot/youtube/errors.py` | Hata sınıflandırma |
| `eca_bot/youtube/worker.py` | yt-dlp / ytmusicapi süreci |
| `eca_bot/youtube/client.py` | İşçi yönetimi, öncelik, zaman aşımı |
| `eca_bot/storage/db.py` | Bağlantı ve şema geçişleri |
| `eca_bot/storage/recorder.py` | Olay ve çalma kayıtları, temizlik |
| `eca_bot/discord_ui/voice.py` | `Output`'un disnake karşılığı |
| `eca_bot/discord_ui/card.py` | "Şimdi çalıyor" kartı |
| `eca_bot/discord_ui/cog.py` | Slash komutları |
| `eca_bot/web/health.py` | `/health` |
| `eca_bot/main.py` | Açılış, kapanış |
| `eca_bot/selfcheck.py` | İmajın içinde ikili dosya denetimi |

---

## Aşama 0: Doğrulama

### Task 1: Repo ve sunucu ağ denemesi

**Files:** Create: `tools/netcheck.py`, `pyproject.toml`, `uv.lock`, `.gitignore`, `docs/asama-0-sonuclari.md`

**Interfaces:** Produces: `docs/asama-0-sonuclari.md` içinde "Discord WARP'sız", "YouTube cookie'siz/cookie'li/PO token'lı" ve "v1 ölçümü" satırları. Görev 13 bunlara göre `pot-provider`'ı tutar veya çıkarır.

- [ ] **Step 1: Repoyu bağla.** `C:\Tools\ECA-Bot` içinde: `git init`, `git remote add origin https://github.com/SeferCinar/ECA_BOT.git`, `git fetch origin`, `git switch -c v2 --no-track origin/master`. Sonra v1 dosyalarını dalda `git rm` ile kaldır; `docs/` kalır. v1 kaynağına `git show origin/master:<dosya>` ile bakılır. `ONBOARDING.md` kullanıcının dosyasıdır, commit'e eklenmez.

- [ ] **Step 2: Proje iskeleti.** `pyproject.toml` (paket `eca_bot`, Global Constraints'teki bağımlılıklar, `asyncio_mode = "auto"`), `uv lock`. `.gitignore`: `.env`, `data/`, `cookies/`, `.venv/`, `panel/node_modules/`.
  Run: `uv sync && uv run python -c "import disnake, dave, yt_dlp, ytmusicapi, audioop"` → çıktı yok, kod 0.

- [ ] **Step 3: `tools/netcheck.py`'yi yaz.** Yalnızca standart kütüphane + yt-dlp. Her satır `OK|FAIL <ad> <süre> <ayrıntı>` basar, bir hata diğerlerini durdurmaz:
  - `dns`: `discord.com`, `gateway.discord.gg`, `www.youtube.com` → IP listesi
  - `tls`: aynı adreslere 443'ten sertifika doğrulamalı bağlantı
  - `discord-api`: `GET https://discord.com/api/v10/gateway` → 200
  - `yt-extract`: bilinen bir videonun adresini alma (varsa `--cookies PATH`, `--pot URL`)
  - `yt-audio`: alınan adresten ilk 256 KB → HTTP 206
  - `yt-extract` ve `yt-audio` hem varsayılan istemciyle hem `visionos` ile, iki ayrı videoda denenir

- [ ] **Step 4: Bu bilgisayarda çalıştır.** Run: `uv run python tools/netcheck.py`. Ağ engelliyse `FAIL` satırı görünür ama betik sonuna kadar gider.

- [ ] **Step 5: Commit.** `git commit -m "chore: start v2 with network check"`

- [ ] **Step 6 (kullanıcıyla): Coolify'da oku.** Kullanıcı tarayıcı panelinde giriş yapar. Yalnızca okunur: v1 bot logları (takılma anları, `ERROR`, `403`, `Sign in`), `docker stats --no-stream` çıktısı, son deploy süresi, kurulu `yt-dlp`, `yt-dlp-ejs` ve Node sürümleri. Hiçbir ayar değiştirilmez.

- [ ] **Step 7 (kullanıcı onayıyla): Sunucuda dene.** v1'e dokunmayan geçici bir kapsayıcıda, WARP'sız: `docker run --rm --dns 1.1.1.1 ...` ile `netcheck.py`. Önce cookie'siz, sonra cookie ile, sonra `--pot` ile. Komut çalıştırılmadan önce kullanıcıya gösterilir.

- [ ] **Step 8: Sonuçları `docs/asama-0-sonuclari.md`'ye yaz ve commit'le.**
  **Durma noktası:** `discord-api` veya Discord `tls` başarısızsa DNS yetmiyor demektir; plan burada durur, seçenekler kullanıcıya sunulur. `yt-audio` hiçbir biçimde geçmiyorsa da durulur.

### Task 2: disnake ile ses denemesi

**Files:** Create: `tools/voicecheck.py`, `tools/voicecheck.Dockerfile`

**Interfaces:** Produces: disnake veya discord.py kararı.

- [ ] **Step 1 (kullanıcı): Test botu.** Kullanıcı Discord Developer Portal'da ayrı bir test botu açar, token'ı kendisi `.env` içine `DISCORD_TOKEN=` olarak yazar.

- [ ] **Step 2: `tools/voicecheck.py`.** `VOICE_CHANNEL_ID` ortam değişkenindeki kanala girer, FFmpeg `sine` kaynağından 60 sn ses çalar, 20. saniyede kaynağı değiştirir, `voice_client.is_connected()` değerini ve sürümleri 5 saniyede bir basar, çıkar.

- [ ] **Step 3: Yerelde Docker ile çalıştır.** Bu bilgisayarda FFmpeg yok; imaj `python:3.14-slim` + `ffmpeg` + `libopus0`. Expected: kullanıcı 60 sn boyunca kesintisiz ses duyar, ton 20. saniyede değişir.

- [ ] **Step 4: Kopma denemesi.** Çalarken kullanıcı botu kanaldan atar. `is_connected()` ve `guild.voice_client` değerlerinin zamanla değişimini sonuç dosyasına yaz. disnake bu durumda `after` bildirimini vermeyebilir; Görev 9 ve 12 bu yüzden ona güvenmez.

- [ ] **Step 5: Sonucu yaz, commit'le.** Ses yoksa yedek discord.py + davey 0.1.7'dir; fark yalnızca `eca_bot/discord_ui/` içinde kalır.

---

## Aşama 1: Çekirdek

### Task 3: Model, olaylar, yapılandırma

**Files:** Create: `eca_bot/model.py`, `eca_bot/config.py`, `eca_bot/core/events.py`, `eca_bot/core/errors.py`; Test: `tests/test_core_basics.py`

**Interfaces — Produces:**

```python
# model.py (hepsi dataclass(frozen=True, slots=True), QueueItem hariç)
Track(key: str, title: str, artist: str = "", duration: int | None = None,
      url: str = "", thumbnail: str = "", source: str = "youtube")   # key: "yt:<id>" ya da "url:<adres>"
Requester(id: int, name: str)                      # autoplay: Requester(0, "Autoplay")
Actor(requester: Requester, via: str)              # "discord" | "card" | "web" | "system"
Stream(url: str, headers: dict[str, str], track: Track, expires_at: float | None)
QueueItem(track: Track, requester: Requester, autoplay: bool = False, id: str = <uuid4 hex>)  # track değiştirilebilir
Priority(IntEnum): NOW = 0; USER = 1; PREFETCH = 2; BACKGROUND = 3   # YouTube işlerinin önceliği
Job(name: str, started: float, op: str | None)     # süren YouTube işi

# core/events.py
Event(ts: float, level: str, kind: str, message: str, guild_id: int | None, op: str | None, data: dict)
EventBus.subscribe(callback: Callable[[Event], None]) -> None
EventBus.emit(kind: str, message: str, *, level="info", guild_id=None, op=None, **data) -> Event

# core/errors.py
class UserError(Exception): ...     # metni doğrudan kullanıcıya gösterilir

# config.py
Config.from_env(env: Mapping[str, str]) -> Config   # .token .data_dir .pot_url .port
```

`op`, bir şarkının bütün olaylarını bağlayan `QueueItem.id`'dir.

- [ ] **Step 1: Testleri yaz**

```python
def test_emit_reaches_all_subscribers_even_if_one_fails():
    bus, seen = EventBus(), []
    bus.subscribe(lambda e: 1 / 0)
    bus.subscribe(seen.append)
    bus.emit("track_added", "eklendi", guild_id=1, op="abc", title="X")
    assert (seen[0].kind, seen[0].op, seen[0].data) == ("track_added", "abc", {"title": "X"})

def test_config_requires_only_token():
    c = Config.from_env({"DISCORD_TOKEN": "t"})
    assert (str(c.data_dir), c.pot_url, c.port) == ("data", None, 8080)
    with pytest.raises(SystemExit):
        Config.from_env({})

def test_player_and_core_do_not_import_disnake():
    files = [*Path("eca_bot/player").rglob("*.py"), *Path("eca_bot/core").rglob("*.py")]
    assert files and not [f for f in files if "disnake" in f.read_text("utf-8")]
```

- [ ] **Step 2: Run** `uv run pytest tests/test_core_basics.py -q` → FAIL (modül yok).
- [ ] **Step 3: Uygula.** Hata veren abone standart `logging` ile kaydedilir. `eca_bot/player/__init__.py` bu görevde oluşur.
- [ ] **Step 4: Run** aynı komut → PASS. **Step 5: Commit** `feat: add core model, events and config`.

### Task 4: Link tanıma ve hata sınıflandırma

**Files:** Create: `eca_bot/youtube/links.py`, `eca_bot/youtube/errors.py`; Test: `tests/test_links.py`, `tests/test_youtube_errors.py`

**Interfaces — Produces:**

```python
Video(id: str); Collection(id: str); OtherUrl(url: str); Text(query: str)
parse(text: str) -> Video | Collection | OtherUrl | Text
class YouTubeError(Exception): kind: str; message: str
classify(message: str) -> str   # cookies | bot_check | blocked | unavailable | network | timeout | other
TEXTS: dict[str, str]           # kind -> Türkçe açıklama
```

- [ ] **Step 1: Testleri yaz**

```python
V = "dQw4w9WgXcQ"
@pytest.mark.parametrize("text,expected", [
    (f"https://youtu.be/{V}?si=abc", Video(V)),
    (f"https://www.youtube.com/shorts/{V}", Video(V)),
    (f"https://m.youtube.com/watch?feature=x&v={V}", Video(V)),
    (f"https://music.youtube.com/watch?v={V}&list=RDAMVM{V}", Video(V)),
    ("https://music.youtube.com/playlist?list=PLabc_123", Collection("PLabc_123")),
    ("https://music.youtube.com/browse/MPREb_abc", Collection("MPREb_abc")),
    ("https://soundcloud.com/a/b", OtherUrl("https://soundcloud.com/a/b")),
    ("  eminem lose yourself ", Text("eminem lose yourself")),
])
def test_parse(text, expected): assert parse(text) == expected

@pytest.mark.parametrize("msg,kind", [
    ("Sign in to confirm you're not a bot", "bot_check"),
    ("Sign in to confirm you’re not a bot", "bot_check"),
    ("The provided YouTube account cookies are no longer valid", "cookies"),
    ("HTTP Error 429: Too Many Requests", "blocked"),
    ("HTTP Error 403: Forbidden", "blocked"),
    ("Video unavailable. This video is private", "unavailable"),
    ("<urlopen error [Errno -3] Temporary failure in name resolution>", "network"),
    ("something new", "other"),
])
def test_classify(msg, kind): assert classify(msg) == kind
```

- [ ] **Step 2: Run** `uv run pytest tests/test_links.py tests/test_youtube_errors.py -q` → FAIL.
- [ ] **Step 3: Uygula.** `urllib.parse` kullan; video kimliği 11 karakterlik `[A-Za-z0-9_-]`.
- [ ] **Step 4: Run** → PASS. **Step 5: Commit** `feat: parse links and classify youtube errors`.

### Task 5: Kuyruk

**Files:** Create: `eca_bot/player/queue.py`; Test: `tests/test_queue.py`

**Interfaces — Produces:**

```python
class Queue:
    items: list[QueueItem]; loop: str           # "off" | "song" | "queue"
    history: deque[QueueItem]                   # maxlen=50
    add(items: Iterable[QueueItem]) -> None
    add_front(item: QueueItem) -> None
    remove(item_id: str) -> QueueItem | None
    reorder(ids: list[str]) -> None             # küme eşleşmezse ValueError
    clear() -> int
    shuffle() -> None
    upcoming(current: QueueItem | None) -> QueueItem | None    # değiştirmez
    advance(current: QueueItem | None, reason: str) -> QueueItem | None
    back(current: QueueItem | None) -> QueueItem | None
```

`reason`: `ended | skipped | failed | stopped | back`.

- [ ] **Step 1: Testleri yaz** (`A`, `B`, `C` birer `QueueItem`)

| Test | Beklenen |
|---|---|
| `test_song_loop_repeats_only_when_ended` | loop=song: `advance(A,"ended") is A`; `advance(A,"skipped") is B` |
| `test_queue_loop_moves_finished_to_end` | loop=queue, kuyruk [B]: `advance(A,"skipped") is B`, `items == [A]` |
| `test_failed_item_is_never_looped` | iki döngü modunda da `advance(A,"failed")` sonrası A kuyrukta yok |
| `test_upcoming_matches_advance` | üç mod için `upcoming(A) is advance(A,"ended")` ve `upcoming` listeyi değiştirmez |
| `test_back_returns_previous_and_keeps_current` | A bitti, B çalıyor: `back(B) is A`, `items[0] is B` |
| `test_back_does_not_duplicate_in_queue_loop` | loop=queue'da `back` sonrası A listede bir kez bile yok |
| `test_reorder_rejects_wrong_ids` | eksik veya yabancı kimlikte `ValueError`, liste aynı |

- [ ] **Step 2: Run** `uv run pytest tests/test_queue.py -q` → FAIL.
- [ ] **Step 3: Uygula.** `failed` geçmişe yazılmaz; diğer nedenler yazılır (`back` hariç).
- [ ] **Step 4: Run** → PASS. **Step 5: Commit** `feat: add queue with loop and history`.

### Task 6: Ses: Deck ve Mixer

**Files:** Create: `eca_bot/player/audio.py`, `eca_bot/player/mixer.py`; Test: `tests/test_audio.py`, `tests/test_mixer.py`

**Interfaces — Produces:**

```python
# audio.py
FRAME = 3840                                  # 20 ms, 48 kHz stereo s16le
FILTERS: dict[str, tuple[str, str, float]]    # v1 music.py AUDIO_FILTERS ile aynı
NORMALIZE: str                                # v1 NORMALIZE_FILTER ile aynı
ffmpeg_args(input: str, *, headers: dict, start: float, filter: str | None,
            normalize: bool, proxy: str | None) -> list[str]
class DeckError(Exception): ...               # metni FFmpeg'in son satırları
class Deck:
    def __init__(self, args: list[str], *, start: float = 0.0, speed: float = 1.0)
    async def prime(self, timeout: float = 15.0) -> None    # ilk kareyi alır ya da DeckError
    def read(self) -> bytes                   # b"" = bitti
    position: float                           # start + okunan kare * 0.02 * speed
    error_tail: str
    def close(self) -> None                   # tekrar çağrılabilir
open_deck(stream: Stream, *, start: float = 0.0, filter: str | None = None,
          normalize: bool = True, proxy: str | None = None) -> Deck   # ffmpeg_args + Deck, prime etmez

# mixer.py
class Mixer:
    volume: float
    current: Deck | None
    def __init__(self, on_end: Callable[[Deck], None])      # ses iş parçacığından çağrılır
    def load(self, deck: Deck, fade: float = 0.0) -> None
    def clear(self) -> None
    def read(self) -> bytes                   # deck yoksa sessizlik döner, asla b"" değil
```

- [ ] **Step 1: Testleri yaz.** Deck testleri gerçek FFmpeg istemez: `args` yerine `[sys.executable, "-c", ...]` ile sahte süreç açılır.

| Test | Beklenen |
|---|---|
| `test_prime_returns_first_frame_and_counts_position` | 100 kare basan süreç: `prime` sonrası `position == 0`; 50 `read` sonrası `speed=1.25`, `start=10` ile `11.25` |
| `test_prime_reports_ffmpeg_error` | stderr'e `HTTP error 403 Forbidden` yazıp çıkan süreç: `DeckError`, metinde `403` |
| `test_prime_times_out_and_kills_process` | hiç yazmayan süreç, `timeout=0.3`: `DeckError`, süreç kapanmış |
| `test_error_tail_hides_url_query` | stderr'deki `https://x.googlevideo.com/v?sig=SECRET` → `SECRET` görünmez |
| `test_args_for_stream` | `-reconnect 1`, `-reconnect_delay_max 5`, `-user_agent`, `-ss 12.00` hepsi `-i`'den önce; `-nostdin` var |
| `test_args_for_local_file` | `-reconnect` yok |
| `test_mixer_silence_without_deck` | `read() == bytes(FRAME)` |
| `test_mixer_reports_end_once` | biten deck için `on_end` tek kez; sonra sessizlik |
| `test_mixer_fade_out_deck_end_is_not_reported` | `load(yeni, fade=1)` sonrası eski deck biterse `on_end` çağrılmaz |

  v1 `tests/test_mixer.py`'deki ses seviyesi, geçiş eğrisi ve temizlik testleri yeni arayüze uyarlanıp eklenir.

- [ ] **Step 2: Run** `uv run pytest tests/test_audio.py tests/test_mixer.py -q` → FAIL.
- [ ] **Step 3: Uygula.** `prime` ilk kareyi `asyncio.to_thread` ile okur; zaman aşımında süreci öldürür, okuma böylece döner. stderr'i ayrı bir daemon iş parçacığı `deque(maxlen=20)` içine okur. Geçiş eğrisi v1 `mixer.py`'deki `_smoothstep`. `on_end` kilit bırakıldıktan sonra çağrılır.
- [ ] **Step 4: Run** → PASS. **Step 5: Commit** `feat: add ffmpeg deck and crossfade mixer`.

### Task 7: YouTube işçisi

**Files:** Create: `eca_bot/youtube/worker.py`, `eca_bot/youtube/client.py`; Test: `tests/test_youtube_client.py`, `tests/test_worker_mapping.py`, `tests/fake_worker.py`

**Interfaces:**
- Consumes: `Track`, `Stream`, `Priority`, `Job`, `YouTubeError`, `classify`, `EventBus`
- Produces:

```python
class YouTube:
    def __init__(self, bus: EventBus, *, cookies: Path | None = None, pot_url: str | None = None,
                 proxy: str | None = None, command: list[str] | None = None,
                 timeout: float = 45.0, idle: float = 600.0, slots: int = 2)
    async def resolve(self, track: Track, priority: Priority = Priority.NOW, op: str | None = None) -> Stream
    async def search(self, query: str, limit: int = 5) -> list[Track]
    async def collection(self, ref: str, limit: int = 500) -> tuple[str, list[Track]]   # (başlık, şarkılar)
    async def related(self, video_id: str, limit: int = 25) -> list[Track]
    jobs: list[Job]                 # süren işler
    async def close(self) -> None
```

Protokol: istek `{"id":1,"op":"resolve","args":{...}}`, yanıt `{"id":1,"ok":{...}}` veya `{"id":1,"error":"..."}`; ikisinde de `"warnings":["..."]` bulunabilir. İşçinin stdout'u yalnızca protokoldür; yt-dlp çıktısı stderr'e gider.

- [ ] **Step 1: Testleri yaz.** `tests/fake_worker.py` aynı protokolü konuşur; sorgu metnine göre bekler, çöker, hata verir ya da bozuk satır basar.

| Test | Beklenen |
|---|---|
| `test_starts_lazily_and_stops_when_idle` | oluşturunca süreç yok; `idle=0.2` ile işten sonra süreç kapanır, sonraki istek yenisini açar |
| `test_timeout_kills_worker_and_next_call_works` | `timeout=0.3`: `YouTubeError.kind == "timeout"`, sonraki istek başarılı, `worker_restarted` olayı var |
| `test_other_job_survives_restart` | aynı anda takılan ve normal iki iş: normal olan yeni işçide bir kez tekrarlanır ve sonuç alır |
| `test_crash_is_reported_not_hung` | işçi çıkarsa `YouTubeError` 1 sn içinde |
| `test_now_runs_before_queued_prefetch` | `slots=1`, bekleyen PREFETCH ve NOW: önce NOW |
| `test_garbage_line_is_ignored` | JSON olmayan satır sonraki yanıtı bozmaz |
| `test_error_is_classified` | `Sign in to confirm...` → `kind == "bot_check"` |
| `test_cookie_warning_is_reported` | yanıt başarılı ama `warnings` içinde "cookies are no longer valid" var → sonuç döner, `youtube_auth_problem` olayı (`level="warning"`, `reason="cookies"`) yazılır |
| `test_bot_check_with_cookie_warning_is_cookies` | hata `bot_check` ve aynı uyarı → `YouTubeError.kind == "cookies"` |
| `test_artist_sources` (mapping) | sırayla: `artists` listesi → `"A, B"`; yoksa `artist`; yoksa kanal, `"Rick Astley - Topic"` → `"Rick Astley"` |
| `test_rejected_address_falls_through` (mapping) | sınama işlevi ilk biçime 403, ikinciye 206 verir → ikinci seçilir; hepsi 403 → ikinci denemeye geçilir; o da 403 → hata metninde `403` |
| `test_first_attempt_success_skips_second` (mapping) | `visionos` çalışınca varsayılan istemciler hiç denenmez |
| `test_unavailable_on_first_attempt_tries_second` (mapping) | ilk deneme "Sign in to confirm your age" → ikinci deneme yapılır, onun hatası veya sonucu döner |
| `test_expiry_from_url` (mapping) | `...?expire=1800000000` → `expires_at == 1800000000.0`; yoksa `None` |

- [ ] **Step 2: Run** `uv run pytest tests/test_youtube_client.py tests/test_worker_mapping.py -q` → FAIL.
- [ ] **Step 3: Uygula.**
  - `resolve`: `YoutubeDL` ile `noplaylist=True`, `socket_timeout=15`, `js_runtimes={"deno": {}}`. YouTube için sırayla iki deneme: (1) `player_client=["visionos"]`, cookie'siz; (2) yt-dlp'nin varsayılan istemcileri, varsa cookie ve PO token ile. Her denemede yalnızca ses içeren biçimler kaliteye göre sıralanır (yoksa sesli video), her adres 2 baytlık `Range` isteğiyle sınanır ve ilk kabul edilen döner. Hiçbiri kabul edilmezse hata `HTTP Error 403: Forbidden` olur. Neden: 2026-12-26 denemesinde varsayılan istemcinin (`TVHTML5`) adresleri üç şarkıda çoğunlukla 403, arada 206 verdi; `VISIONOS` 15 adresin 15'inde 206 verdi. YouTube dışı adresler sınanmaz. Yanıtta `url`, `http_headers`, başlık, sanatçı, süre, kapak. Track'te sanatçı zaten varsa (YT Music'ten) korunur.
  - `search`: ytmusicapi `songs`; boşsa yt-dlp `ytsearch`. `related`: `get_watch_playlist(radio=True)`; boşsa yt-dlp `RD<id>` listesi. `collection`: ytmusicapi (`MPRE` albüm); hata verirse cookie'li yt-dlp düz liste.
  - Cookie dosyası işçi açılırken geçici bir kopyaya alınır; yt-dlp asıl dosyayı değiştiremez.
  - yt-dlp geçersiz cookie'yi hata olarak değil yalnızca uyarı olarak bildirir. İşçi, yt-dlp uyarılarını kendi `logger`'ı ile toplar ve yanıta ekler; uyarı metni hata metniyle birleştirilmez. İstemci her uyarıyı `classify` ile türüne ayırır; Aşama 2'deki cookie uyarısı `youtube_auth_problem` olayını dinler.
  - Her iş için `youtube_job_started/finished/failed` olayı: `op`, süre, hata türü.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Gerçek YouTube ile dene** (CI'da çalışmaz, `-m live`): `uv run pytest -m live -q`; bir arama, bir `resolve`, bir `related`. Yerelde Deno yoksa Görev 13'teki imajda çalıştırılır.
- [ ] **Step 6: Commit** `feat: run yt-dlp in a supervised worker process`.

### Task 8: Çalar: durum makinesi

**Files:** Create: `eca_bot/player/player.py`; Test: `tests/test_player.py`, `tests/fakes.py`

**Interfaces:**
- Consumes: `Queue`, `Mixer`, `Deck`, `open_deck`, `Priority`, `EventBus`, `YouTube.resolve/related` (aşağıdaki `Resolver` olarak)
- Produces:

```python
class State(StrEnum): IDLE; PREPARING; PLAYING; PAUSED; RECONNECTING
class Output(Protocol):
    connected: bool        # ses şu an akabiliyor
    alive: bool            # False: bot kanaldan çıkarıldı
    def start(self, mixer: Mixer) -> None
    def stop(self) -> None
    def pause(self) -> None
    def resume(self) -> None
    async def close(self) -> None
class Resolver(Protocol):  # YouTube sınıfı bunu karşılar
    async def resolve(self, track, priority, op) -> Stream
    async def related(self, video_id, limit) -> list[Track]
class Player:
    def __init__(self, guild_id: int, resolver: Resolver, bus: EventBus, *,
                 make_deck: Callable[..., Deck] = open_deck, clock: Callable[[], float] = time.monotonic)
    state; current: QueueItem | None; position: float; queue: Queue
    volume: int; crossfade: int; filter: str | None; normalize: bool; autoplay: bool
    async def attach(self, output: Output) -> None      # kullanıcının eklediği şarkı bekliyorsa başlatır
    async def detach(self) -> None                      # çalan şarkı kuyruğun başına döner
    def add(self, items: list[QueueItem]) -> None
    def skip(self, by: Requester) -> QueueItem; def previous(self) -> QueueItem; def stop(self) -> None
    def pause(self) -> None; def resume(self) -> None
    async def seek(self, seconds: float) -> None; async def set_filter(self, name: str | None) -> None
    def set_volume(self, v: int) -> None; def set_loop(self, m: str) -> None
    def set_crossfade(self, s: int) -> None; def set_autoplay(self, on: bool) -> None
    def tick(self) -> None                              # 0,5 sn'de bir çağrılır
```

**Eşzamanlılık kuralı:** Durum yalnızca event loop üzerinde, senkron metotlarda değişir. Uzun işler (adres alma, `prime`) tek bir `_load` görevinde yapılır; şarkı değişince iptal edilir ve sonuç uygulanmadan önce hâlâ geçerli olduğu denetlenir. `Mixer.on_end`, `loop.call_soon_threadsafe` ile gelir ve `deck is mixer.current` değilse yok sayılır.

Kurallar: `skip`, `pause`, `seek` çalan şarkı yoksa; `pause` ve `seek` ayrıca `PREPARING` iken `UserError` verir. `previous` 5 sn'den fazla çalındıysa başa sarar. `resume`, `IDLE` ve kuyruk doluyken çalmayı başlatır. `stop` kuyruğu da temizler (v1 davranışı).

- [ ] **Step 1: `tests/fakes.py`.** `FakeOutput`, `FakeDeck` (süre ve hata senaryolu, `finish()` ile biter), `FakeResolver` (her şarkı için sonuç, hata veya bekleyen `Future`), `settle()` (event loop'u boşaltır).

- [ ] **Step 2: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_playing_only_after_first_audio` | `prime` bekletilirken `PREPARING`, sonra `PLAYING` |
| `test_two_adds_while_idle_start_one` | aynı anda iki `add`: biri `current`, diğeri kuyrukta, tek deck açıldı |
| `test_skip_while_preparing_ignores_late_result` | A çözülürken `skip`, sonra A'nın sonucu gelir: B çalar, A hiç yüklenmez |
| `test_ended_song_starts_next` | `finish()` → B `PLAYING`; `play_ended` olayında `reason="ended"`, `listened`, `requester` |
| `test_skip_records_who_skipped` | `play_ended.data["by_id"] == 7` |
| `test_add_while_paused_only_queues` | durum `PAUSED` kalır |
| `test_stop_during_preparing` | geç gelen sonuç çalmayı başlatmaz, `IDLE` |
| `test_seek_keeps_playing_until_ready` | yeni deck hazır olana dek eskisi çalar; sonra `position` yeni değer |
| `test_filter_keeps_position` | 60. saniyede nightcore: yeni deck `start≈60`, `speed=1.25` |
| `test_old_deck_end_is_ignored_after_seek` | eski deck'in geç bitiş bildirimi şarkıyı geçmez |
| `test_detach_returns_current_to_front` | `queue.items[0] is A`, `IDLE`; yeniden `attach` A'yı başlatır |
| `test_resume_from_idle_with_queue` | `resume()` çalmayı başlatır |

- [ ] **Step 3: Run** `uv run pytest tests/test_player.py -q` → FAIL.
- [ ] **Step 4: Uygula.** Kaynak temizliği: iptal edilen, değiştirilen ve biten her deck `close()` edilir; bir test yardımcı işlevi her test sonunda açık `FakeDeck` kalmadığını doğrular. Bot `IDLE` iken `output.stop()` çağrılır, sessizlik gönderilmez.
- [ ] **Step 5: Run** → PASS. **Step 6: Commit** `feat: add player state machine`.

### Task 9: Çalar: hata kurtarma, geçiş, autoplay

**Files:** Modify: `eca_bot/player/player.py`; Test: `tests/test_player_recovery.py`, `tests/test_player_transitions.py`

**Interfaces — Produces** (olay türleri, sonraki görevler bunları dinler): `track_added`, `track_preparing`, `track_started`, `track_retry`, `track_failed`, `track_resumed`, `play_ended`, `playback_halted`, `voice_reconnecting`, `voice_lost`, `player_changed`. `track_failed.message` kullanıcıya gösterilecek Türkçe nedeni taşır.

- [ ] **Step 1: Kurtarma testlerini yaz** (spec Bölüm 5 hata tablosu, satır satır)

| Test | Beklenen |
|---|---|
| `test_resolve_failure_retries_once_with_fresh_url` | 1. deneme hata, 2. başarılı: çalar, `resolve` 2 kez, bir `track_retry` |
| `test_prime_403_fetches_new_url` | `DeckError("403")` sonrası yeniden `resolve` çağrılır |
| `test_second_failure_skips_with_reason` | `track_failed` nedeni dolu, B çalar |
| `test_unavailable_video_is_not_retried` | `kind="unavailable"`: `resolve` 1 kez |
| `test_early_end_resumes_from_position` | 200 sn'lik şarkı 90'da biter: yeni deck `start≈90`, `track_resumed`; ikinci kopuşta `track_failed` |
| `test_end_within_10s_is_normal` | 200 sn'lik şarkı 192'de biter: `reason="ended"` |
| `test_unknown_duration_end_is_normal` | `duration=None`: bitince `ended`, crossfade hazırlığı yok |
| `test_three_failures_halt_and_keep_queue` | 5 şarkı, hepsi hatalı: 3 `track_failed`, `playback_halted`, `IDLE`, 5 şarkı da kuyrukta (kaldırılmış veya gizli olanlar geri konmaz) |
| `test_success_resets_failure_count` | hata, hata, 30 sn çalan şarkı, hata: durmaz |
| `test_stalled_audio_is_treated_as_drop` | `PLAYING`, bağlı, konum 15 sn ilerlemedi: erken bitiş gibi işlenir |
| `test_reconnect_within_60s_continues` | `connected=False` → `RECONNECTING`; `True` → `PLAYING` |
| `test_reconnect_timeout_detaches` | 60 sn sonra `IDLE`, `voice_lost`, şarkı kuyruğun başında |
| `test_kick_detaches_immediately` | `alive=False`: sonraki `tick`te `IDLE`, kuyruk dolu |

- [ ] **Step 2: Geçiş ve autoplay testlerini yaz**

| Test | Beklenen |
|---|---|
| `test_next_url_prefetched_45s_before` | kalan süre `crossfade + 45`: B `PREFETCH` önceliğiyle çözülür |
| `test_crossfade_starts_at_remaining` | kalan 6 sn: `mixer.load(B, fade≈6)`, `play_ended` A için `ended` |
| `test_no_crossfade_under_30s_songs` | 25 sn'lik şarkı normal biter |
| `test_filter_speed_counts_in_remaining` | nightcore'da kalan süre 1.25'e bölünür |
| `test_queue_change_discards_prepared_next` | B hazırken başa C gelir: C çalar, B'nin deck'i kapanır |
| `test_expired_url_is_refetched` | `expires_at` 10 dk'dan yakın: yeniden `resolve` |
| `test_autoplay_picks_unplayed_related` | son 100 şarkıda olan atlanır; `requester == Requester(0, "Autoplay")` |
| `test_user_song_beats_pending_autoplay` | arama sürerken `add`: kullanıcının şarkısı çalar |
| `test_user_song_removes_waiting_autoplay` | sırada autoplay şarkısı varken `add`: autoplay şarkısı kuyruktan kalkar, eski öneriler atılır; sonraki arama kullanıcının son şarkısından yapılır (kullanıcı kararı, 2026-12-26) |

- [ ] **Step 3: Run** `uv run pytest tests/test_player_recovery.py tests/test_player_transitions.py -q` → FAIL.
- [ ] **Step 4: Uygula.** Zamanla ilgili her şey `tick()` içinde; ayrı bekleyen görev açılmaz. Sıradaki şarkının deck'i kalan süre `crossfade + 10` iken hazırlanır; crossfade 0 ise A bitince beklemeden yüklenir.
- [ ] **Step 5: Run** `uv run pytest -q` → hepsi PASS. **Step 6: Commit** `feat: recover from stream failures and crossfade`.

### Task 10: Veritabanı ve kayıt

**Files:** Create: `eca_bot/storage/db.py`, `eca_bot/storage/recorder.py`; Test: `tests/test_storage.py`

**Interfaces — Produces:**

```python
class Database:
    @classmethod
    async def open(cls, path: Path) -> Database        # WAL, foreign_keys, geçişler (PRAGMA user_version)
    async def run(self, fn: Callable[[sqlite3.Connection], T]) -> T   # tek iş parçacığı, tek transaction
    async def close(self) -> None
class Recorder:
    def __init__(self, db: Database, bus: EventBus, *, keep_days: int = 14, keep_rows: int = 50_000)
    async def flush(self) -> None; async def prune(self) -> None
    async def recent_events(self, guild_id: int, limit: int = 15, min_level: str = "info") -> list[Event]
```

Şema 1: `tracks(key PK, title, artist, duration, url, thumbnail, source)`, `plays(id, guild_id, track_key, requester_id, requester_name, autoplay, skipped_by_id, skipped_by_name, listened, reason, ended_at)` + `(guild_id, ended_at)` indeksi, `events(id, ts, level, kind, guild_id, op, message, data)` + `ts` ve `op` indeksleri.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_migration_is_repeatable` | iki kez açılınca hata yok, `user_version == 1` |
| `test_play_ended_writes_track_and_play` | bir olaydan `tracks` 1, `plays` 1 satır; geçen kişi yazılı |
| `test_metadata_update_keeps_known_artist` | sonradan boş sanatçı gelirse eski korunur |
| `test_events_are_batched` | 100 olay, tek `flush` → tek transaction |
| `test_prune_by_age_and_count` | 15 günlük satır silinir; `keep_rows=10` ile 10 satır kalır |
| `test_close_flushes` | kapatınca bekleyen olaylar diskte |

- [ ] **Step 2: Run** `uv run pytest tests/test_storage.py -q` → FAIL.
- [ ] **Step 3: Uygula.** `ThreadPoolExecutor(max_workers=1)`. Olaylar 2 sn'de bir toplu yazılır; `play_ended` hemen. Temizlik açılışta ve 6 saatte bir. `player_changed` diske yazılmaz.
- [ ] **Step 4: Run** → PASS. **Step 5: Commit** `feat: store plays and events in sqlite`.

### Task 11: Komut katmanı

**Files:** Create: `eca_bot/core/commands.py`; Test: `tests/test_commands.py`

**Interfaces — Produces:**

```python
@dataclass
class Added: items: list[QueueItem]; paused: bool; position: int; title: str | None   # title: liste adı
class Commands:
    def __init__(self, youtube, bus: EventBus, make_player: Callable[[int], Player])
    def player(self, guild_id: int) -> Player
    async def play(self, guild_id: int, text: str, actor: Actor) -> Added
    async def add_track(self, guild_id: int, track: Track, actor: Actor) -> Added   # arama sonucu seçimi
    async def search(self, text: str) -> list[Track]
    async def do(self, guild_id: int, action: str, actor: Actor, **args) -> Any
def parse_seek(text: str, current: float) -> float    # v1 kuralları: 1:30, 90, +15, -10
```

`do` eylemleri: `skip previous pause resume stop seek filter volume loop crossfade autoplay shuffle remove clear`. Her çağrı `command` olayı yazar (`action`, `via`, kişi) ve hata olursa `UserError` metnini de kaydeder.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_link_is_queued_without_waiting` | `resolve` bekletilirken `play(link)` hemen döner, şarkı kuyrukta |
| `test_text_plays_first_result` | arama sonucu 1. şarkı eklenir, sanatçısı dolu |
| `test_no_results` | `UserError("🔍 Sonuç bulunamadı: …")` |
| `test_collection_adds_all_in_order` | 3 şarkılık liste: 3 öğe, `title` dolu |
| `test_paused_flag` | duraklatılmışken `Added.paused is True` |
| `test_youtube_error_becomes_user_error` | `bot_check` → `TEXTS["bot_check"]` metni |
| `test_limits` | ses 101, crossfade 13, `remove` 0 → `UserError`; hiçbir şey değişmez |
| `test_parse_seek` | `"1:30"→90`, `"+15"` (60'ta) `→75`, `"-90"` (60'ta) `→0`, `"abc"→UserError` |
| `test_every_action_is_logged_with_actor` | olayda `via="card"`, kişi adı |

- [ ] **Step 2: Run** `uv run pytest tests/test_commands.py -q` → FAIL.
- [ ] **Step 3: Uygula.** Başlığı bilinmeyen link öğesinin `title`'ı önce linkin kendisidir; `BACKGROUND` öncelikli bir `resolve` ile tamamlanır ve adresi de saklanır. Şarkı bu sırada çalmaya başlarsa ikinci istek yapılmaz.
- [ ] **Step 4: Run** → PASS. **Step 5: Commit** `feat: add shared command layer`.

### Task 12: Discord arayüzü

**Files:** Create: `eca_bot/discord_ui/voice.py`, `eca_bot/discord_ui/card.py`, `eca_bot/discord_ui/cog.py`; Test: `tests/test_card.py`, `tests/test_voice_output.py`, `tests/test_cog.py`

**Interfaces:**
- Consumes: `Commands`, `Output`, `Recorder.recent_events`
- Produces: `VoiceOutput(vc, me_in_voice: Callable[[], bool], clock)`; `build_embed(player) -> disnake.Embed`; `CardView(commands)`; `MusicCog(bot, commands, recorder)`; `async ensure_voice(inter, commands) -> None`

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_artist_has_own_field` | "Sanatçı" alanı var; sanatçı boşsa alan yok |
| `test_long_and_markdown_titles` | 300 karakter → 256; "Sıradaki" alanında `*_~` kaçırılmış |
| `test_failed_reason_on_card` | son `track_failed` nedeni kartta, sonraki şarkı bitince kalkar |
| `test_buttons_have_stable_ids` | `np:previous np:pause np:skip np:shuffle np:loop np:autoplay`, `timeout is None` |
| `test_edits_are_coalesced` | 1 sn içinde 10 değişiklik → en fazla 2 düzenleme |
| `test_kick_detected_after_5s` | `me_in_voice` 5 sn boyunca `False` → `alive is False`; 2 sn sonra düzelirse `True` kalır |
| `test_unregistered_client_is_dead` | `guild.voice_client` başka/`None` → `alive is False` |
| `test_user_error_is_ephemeral` | `UserError` metni yalnızca yazana görünür |
| `test_play_defers_first` | `play` işleyicisi, `Commands.play`'den önce `defer` çağırır |

- [ ] **Step 2: Run** `uv run pytest tests/test_card.py tests/test_voice_output.py tests/test_cog.py -q` → FAIL.
- [ ] **Step 3: `voice.py`.** `Mixer`'ı saran `disnake.AudioSource`. `after` bildirimi yalnızca loglanır, akış için kullanılmaz. 5 saniyelik bekleme gereklidir: disnake yeniden bağlanırken botu bir an kanaldan çıkmış gösterir. `close()` → `vc.disconnect(force=True)`.
- [ ] **Step 4: `card.py`.** v1 `now_playing.py` görünümü + sanatçı ve hata satırı. Sunucuda tek kart; çalarken 15 sn'de bir güncellenir.
- [ ] **Step 5: `cog.py`.** Komutlar: `join leave play search skip previous stop pause resume queue nowplaying seek loop filter crossfade volume remove clear shuffle autoplay logs help`. Parametre adları v1 ile aynı. `leave` kuyruğu korur (v1 siliyordu; spec Bölüm 5'teki "kuyruk korunur" ilkesiyle aynı). `search` 5 düğme, 60 sn. `logs` son 15 olayı yalnızca yazana gösterir. `help`, komut listesinden üretilir. `playback_halted`, `voice_lost` ve `autoplay_failed` son komutun yazıldığı kanala mesaj atar.
- [ ] **Step 6: Run** → PASS. **Step 7: Commit** `feat: add discord commands and now playing card`.

### Task 13: Açılış, imaj, dağıtım

**Files:** Create: `eca_bot/main.py`, `eca_bot/__main__.py`, `eca_bot/selfcheck.py`, `eca_bot/web/health.py`, `Dockerfile`, `.dockerignore`, `docker-compose.yaml`, `.env.example`, `.github/workflows/build.yml`, `README.md`; Test: `tests/test_health.py`

**Interfaces — Produces:** `GET /health` → bot hazırsa 200 `ok`, değilse 503 `starting`; `python -m eca_bot.selfcheck` → her bileşen için bir satır, eksik varsa kod 1.

- [ ] **Step 1: `/health` için iki durumu deneyen testi yaz, FAIL gör, uygula, PASS gör.**
- [ ] **Step 2: `main.py`.** Sıra: yapılandırma → veritabanı → olaylar → YouTube → komutlar → bot. `InteractionBot`, intents yalnızca `guilds` ve `voice_states`. Oynatıcı başına 0,5 sn'lik `tick` döngüsü yalnızca `IDLE` değilken çalışır. SIGTERM'de: çalma durur, ses kapanır, kayıtlar yazılır, 8 sn içinde çıkar. stdout'a tek satırlık loglar.
- [ ] **Step 3: `Dockerfile`.** Çok aşamalı: `uv sync --frozen --no-dev`; son aşama `python:3.14-slim` + `libopus0` + `ffmpeg` (`mwader/static-ffmpeg`'ten yalnızca `ffmpeg`) + `deno` (`denoland/deno:bin`). Root olmayan kullanıcı; `/app/data` volume. `HEALTHCHECK` 60 sn aralıklı.
- [ ] **Step 4: `docker-compose.yaml`.** `image: ghcr.io/sefercinar/eca_bot:v2`; `dns: [1.1.1.1, 1.0.0.1]`; `expose: ["8080"]`, `ports` yok; `eca-data:/app/data` (adlandırılmış volume; bot root olmadan çalışır, Coolify'ın açtığı klasör root'a ait olurdu), `./cookies:/app/cookies:ro`; `stop_grace_period: 15s`. `pot-provider` yalnızca Görev 1 gerekli gösterdiyse.
- [ ] **Step 5: İmajı dene.**
  Run: `docker build -t eca-bot:v2 . && docker run --rm eca-bot:v2 python -m eca_bot.selfcheck && docker image inspect eca-bot:v2 --format '{{.Size}}'`
  Expected: `ffmpeg deno opus dave yt-dlp-ejs` satırları OK, boyut 500000000'dan küçük. Büyükse nedeni sonuç dosyasına yazılır.
- [ ] **Step 6: `build.yml`.** `v2` dalına push'ta: ruff ve testler, sonra imaj, `selfcheck`, GHCR'a gönderme (`v2` ve commit etiketi), katman önbelleği açık. Haftalık yt-dlp güncellemesi Aşama 3'teki geçişte eklenir; GitHub zamanlanmış işleri yalnızca varsayılan dalda çalıştırır.
- [ ] **Step 7: Run** `uv run ruff check . && uv run pytest -q` → temiz. **Commit** `feat: package v2 for coolify`.

### Task 14: Gerçek ortamda kabul

**Files:** Modify: `docs/asama-0-sonuclari.md` (ölçümler)

- [ ] **Step 1: Yerelde, test botuyla.** `docker compose up`. Kullanıcı ses kanalındayken: link, metin, playlist linki, skip, seek, filtre, crossfade, autoplay, duraklat/devam, botu kanaldan atma. Her adımda `/logs` beklenen olayları gösterir.
- [ ] **Step 2: Hata denemesi.** Çalarken FFmpeg sürecini öldür → şarkı kaldığı yerden sürer. İşçiyi öldür → sıradaki istek çalışır. İki iyi şarkının arasına gizli bir video ekle → nedeni kartta yazar, sıradaki çalar. Arama sürerken `/leave` yaz → yanıt botun kanalda olmadığını söyler. Bilgisayarın ağını 30 sn kes → müzik kendiliğinden sürer ya da Discord yeni oturum açtıysa bot kanala haber verir, kuyruk durur, `/join` ile devam eder (kendiliğinden dönme Aşama 2'de).
- [ ] **Step 3: Ölç.** `docker stats`: boşta 10 dk sonra ve çalarken 10 dk ortalama. Hedefle ve v1 ile karşılaştırıp yaz.
- [ ] **Step 4 (kullanıcı onayıyla): Push ve Coolify.** `v2` dalı gönderilir, Coolify'da **ayrı** bir uygulama olarak test botuyla kurulur. v1'e dokunulmaz. Redeploy süresi ölçülür.
- [ ] **Step 5: Bir akşam kullanım.** Bitti ölçütü: sebepsiz atlanan veya kuyruğa girmeyen şarkı yok; her `track_failed` olayının nedeni dolu. Sonuç yazılır, commit'lenir.

---

## Aşama 1'de olmayanlar

Kalıcı ayarlar, yeniden başlatmada devam, kayıtlı ve bağlı playlist'ler, geçmiş, istatistik komutu, yerel kütüphane ve MP3 indirme, bot durumu, boş kanaldan ayrılma, cookie uyarısı, v1 verisi: Aşama 2. Panel: Aşama 3. Özetler, favoriler, sözler, `/play` önerileri: Aşama 4.
