# ECA-BOT v2 Aşama 4 (Eğlence) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tasarımın kalan kısmı bitsin: haftalık ve aylık özetler, unvanlar, istatistik sayfası, favoriler, autoplay engeli, şarkı sözleri ve `/play` önerileri.

**Architecture:** Yeni süreç, servis ya da bağımlılık yoktur. Veri mevcut `plays` tablosundan sayılır; favoriler ve engeller iki yeni tabloda durur. Kurallar ve metinler `core/`'dadır; özet, Discord'un ve panelin aynı içeriği gösterdiği nötr bir yapıdır. Özet zamanlayıcısı bir sonraki saate kadar uyur, yoklama yapmaz.

**Tech Stack:** Python 3.14, disnake 2.12, aiohttp 3.14, SQLite, ytmusicapi 1.12 (hepsi zaten var); Svelte 5, Vite 8, TypeScript, Vitest. Grafik kütüphanesi eklenmez: satır içi SVG ve CSS.

**Spec:** `docs/superpowers/specs/2026-12-26-eca-bot-v2-design.md` (Bölüm 6, 8, 9, 10, 11), görünüm `docs/superpowers/specs/2026-12-27-panel-gorsel.md`. Önceki kararlar: `docs/superpowers/plans/2026-12-27-eca-bot-v2-asama-3.md`.

## Global Constraints

- `requires-python = ">=3.14"`. Yeni çalışma zamanı bağımlılığı (Python ya da npm) ve yeni ortam değişkeni eklenmez.
- `import disnake` `player/`, `core/`, `storage/`, `web/` altında yasak.
- Token, çerez içeriği ve imzalı ses adresleri hiçbir yanıtta, logda ve veritabanında yer almaz. Panele giden şarkı anahtarı `public_key(track.key)`'dir.
- Discord kimlikleri JSON'da metindir. Panelde `{@html}` kullanılmaz. Panel, kapak resimleri dışında dışarıdan dosya yüklemez.
- LRCLIB'e yalnızca şarkı ve sanatçı adı gider; istekte kullanıcı, sunucu ya da proje adı bulunmaz (`User-Agent: discord-music-bot`).
- Kullanıcıya görünen metinler Türkçe ve v1 tonunda. Kod, olay ve API adları İngilizce.
- Açık panel yokken panel iş yapmaz. Özet zamanlayıcısı ve yeni olay dinleyicileri boşta iş yapmaz.
- YouTube'a istek azdır. Testler gerçek YouTube'a ve gerçek LRCLIB'e çıkmaz. Testlerde ve demoda gerçek şarkı sözü kullanılmaz, uydurma satırlar yazılır.
- Kaynak hedefleri: boşta 120 MB altı; imaj 500 MB altı; panelin JS'i gzip ile 100 KB altı (şu an 66,8).
- Görünüm "Kapak ışığı"dır: grafikler tek renklidir (`--ink` ve saydamlığı), kutu, çerçeve ve gölge yoktur, hiçbir etiket büyük harfle yazılmaz.
- Yerelde yalnızca etkilenen test dosyaları çalıştırılır; tamamını CI çalıştırır.
- Commit mesajları oturumdaki attribution satırıyla biter. Push ve dağıtım yalnızca kullanıcı onayıyla. `ONBOARDING.md` commit'e girmez.

## Review Focus

1. Bot pazar 21:00'de kapalıydı, yeniden dağıtılıyordu ya da Discord'a ulaşamıyordu → özet, dönünce **bir kez** gider; ne kaybolur ne iki kez yazılır. (Görev 7)
2. Özet günü, bu haftaki saati geçmiş bir güne çevrildi ya da özet kapalıyken açıldı → hemen özet atılmaz, sıradaki beklenir. (Görev 7)
3. LRCLIB aynı adlı başka bir şarkıyı veriyor → yanlış söz gösterilmez, "bulunamadı" denir. (Görev 4)
4. Autoplay'in bulduklarının hepsi engelli ya da sırada bekleyen autoplay şarkısı engellendi → başka şarkı aranır; müzik sebepsiz susmaz. (Görev 1)
5. Önerilen liste bu arada silindi, dosya kalktı ya da veritabanı yavaş → `/play` anlaşılır bir hata verir; öneri gelmese de düz metin çalışır. (Görev 3)

## Bu planda verilen kararlar

Tasarımda açık kalanlar. Kullanıcı planı okurken değiştirebilir.

| Karar | Neden |
|---|---|
| Özetler açık gelir, ama **kanal seçilene kadar hiçbir yere yazılmaz**; panel ve log bunu söyler | Yanlış kanala yazmaktansa beklemek doğru; v1 sessizce vazgeçiyordu |
| İki özetin tek kanalı ve tek saati vardır; günleri ayrıdır (ayın günü 1–28) | Tasarım tek "kanal, gün, saat" sayıyor; 29–31 her ayda yok |
| Haftalık özet gönderim anından önceki 7 günü, aylık özet biten takvim ayını anlatır | "Aralık özeti" ayın 1'inde yayımlanınca anlamlı |
| Kaçan özet geri dönünce gönderilir: haftalık 2, aylık 5 gün içinde. Daha geç kalırsa atlanır ve loga yazılır | Eski özet kimseye bir şey anlatmaz |
| Hiç şarkı çalınmadıysa özet yazılmaz | Boş mesaj gürültü olur |
| Özetler kimseyi etiketlemez, adlar düz metindir | Her hafta bildirim rahatsız eder |
| Gönderildikten hemen sonra, kaydedilmeden bot kapanırsa özet iki kez gidebilir | Tersi seçilse özet kaybolabilirdi; v1'deki asıl dert buydu |
| Yeniden başlatmada bölünen şarkı, tam o sırada özet çıkarsa iki özette de sayılabilir | Haftada en çok bir şarkı; düzeltmesi buna değmez |
| ❤️ kişisel listeyi değiştirir ve yalnızca basana yanıt verir. Kişisel favoriler `/favorites` ile görülür ve çalınır; panelde ve logda **görünmez** | Tasarım: "kişiye özeldir" |
| Ortak favoriler panelde "Listeler" altındadır, Discord'da `/favorites` ile de çalınır | Ayrı menü eklenmez |
| Bir kişinin ve ortak listenin sınırı 500 şarkıdır | Çalma listeleriyle aynı |
| 🚫 çalan şarkıyı kesmez; kesmek için yanında ⏭️ var. Yalnızca o kaydı engeller, aynı şarkının başka yüklemesi gelebilir | Şarkı değil kayıt tanınıyor |
| Sözler düz metindir, şarkıyla kaymaz; veritabanına yazılmaz, bir süre bellekte kalır | Tasarımda yok; telifli metin saklanmaz |
| İstatistik dönemleri: 7 gün, 30 gün, 1 yıl, tüm zamanlar | v1'den gelen veriyle birlikte yeterli |
| Haftalık yt-dlp derlemesi yeni imajı hazırlar, botu **kendisi yeniden başlatmaz** | Müzik ortada kesilmesin; Coolify'da "Redeploy" yeter |

**Geri dönüş:** Bu sürüm veritabanını 3. sürüme yükseltir ve önce `eca.db.before-3` kopyasını alır. Eski imaja dönmek için bot durdurulup bu kopya `eca.db` yerine taşınır; arada çalınanlar kaybolur.

**Bu planı bekletmeyen açık işler:** Aşama 2 ve 3'ün Discord denemeleri ve bellek ölçümü. Kullanıcı bunları geliştirmenin sonuna bıraktı (Görev 15).

## Dosya yapısı

| Dosya | Sorumluluk |
|---|---|
| `eca_bot/storage/marks.py` (yeni) | `favorites` ve `autoplay_blocks` sorguları |
| `eca_bot/core/blocks.py` (yeni) | Engeller, çalar sorabilsin diye bellekte |
| `eca_bot/core/favorites.py` (yeni) | Kişisel ve ortak favoriler: ekle, çıkar, çal |
| `eca_bot/core/suggestions.py` (yeni) | `/play` önerileri ve seçilen önerinin çözülmesi |
| `eca_bot/core/lyrics.py`, `eca_bot/core/lrclib.py` (yeni) | Söz bulma, bellek / LRCLIB isteği ve eşleştirme |
| `eca_bot/storage/stats.py` | `Summary` + `Report` (ısı haritası, zaman çizgisi) + `Titles` |
| `eca_bot/core/recap_text.py` (yeni) | Özetin nötr içeriği (`RecapView`) |
| `eca_bot/core/recaps.py` (yeni) | Ne zaman, hangi dönem, gönderme ve tekrar deneme |
| `eca_bot/discord_ui/recap_post.py` (yeni) | `RecapView` → embed, kanala yazma |
| `eca_bot/discord_ui/fun_cog.py` (yeni) | `/favorites`, `/lyrics` |
| `eca_bot/web/api_fun.py` (yeni) | Aşağıdaki uçlar |
| `panel/src/pages/Stats.svelte`, `Favorites.svelte`, `Blocks.svelte` (yeni) | Sayfalar |
| `panel/src/parts/Heatmap.svelte`, `Timeline.svelte`, `Ranking.svelte`, `Lyrics.svelte`, `Recaps.svelte` (yeni) | Parçalar |
| `panel/src/lib/marks.svelte.ts` (yeni) | Hangi şarkı favori, hangisi engelli |
| `.github/workflows/refresh.yml` (yeni) | Haftalık yt-dlp güncellemesi |

## API

Hepsi `/api/guilds/{guild_id}` altındadır. Hata biçimi, koruma ve gövde kuralları Aşama 3'teki gibidir.

| Uç | Ne yapar |
|---|---|
| `GET /marks` | `{"favorites": [key], "blocks": [key]}`: ortak favoriler ve engeller, yalnızca anahtarlar |
| `GET /favorites` · `POST /favorites/add` `{key}` · `/remove` `{key}` · `/play` `{}` | Ortak favoriler; `songs: [track_view]` |
| `GET /blocks` · `POST /blocks/add` `{key}` · `/remove` `{key}` | Autoplay'in çalmayacakları |
| `GET /stats?period=week\|month\|year\|all` | İstatistik sayfası |
| `GET /recaps?kind=weekly\|monthly` | Önizleme: `{"recap": RecapView \| null}` |
| `POST /recaps/send` `{kind}` | Şimdi gönder |
| `GET /lyrics?key=` | `{"text", "source"}`; yoksa 400 ve Türkçe neden |

Canlı bağlantıdaki `changed` iletisine `favorites` ve `blocks` eklenir.

---

## Bölüm A: Sunucu tarafı

### Task 1: Veritabanı sürüm 3 ve autoplay engeli

**Files:** Create: `storage/marks.py`, `core/blocks.py`, `tests/test_marks.py`; Modify: `storage/schema.py`, `player/player.py`, `player/autoplay.py`, `core/commands.py`, `main.py`; Test: `tests/test_storage.py`, `tests/test_player_transitions.py`, `tests/test_commands.py`

**Interfaces — Produces:**

```python
# storage/marks.py
SHARED = 0                                          # sahibi olmayan, ortak favoriler
class MarkStore:                                    # Database ile kurulur
    async def favorites(self, guild_id: int, owner_id: int) -> list[Track]      # en yeni önce
    async def add_favorite(self, guild_id: int, owner_id: int, track: Track, limit: int) -> bool | None
    # True: eklendi, False: zaten vardı, None: liste dolu
    async def remove_favorite(self, guild_id: int, owner_id: int, key: str) -> Track | None
    async def blocks(self, guild_id: int) -> list[Track]                        # en yeni önce
    async def all_blocks(self) -> dict[int, set[str]]
    async def set_block(self, guild_id: int, track: Track, on: bool) -> bool    # bir şey değişti mi
# core/blocks.py
class Blocks:                                       # MarkStore ile kurulur
    async def load(self) -> None                    # hata: loga yazar, boş başlar
    def has(self, guild_id: int, key: str) -> bool  # yalnızca bellek
    async def tracks(self, guild_id: int) -> list[Track]
    async def set(self, guild_id: int, track: Track, on: bool) -> bool
# player/player.py: Player(..., is_blocked: Callable[[str], bool] = lambda key: False)
Player.is_blocked(key: str) -> bool
Player.drop_blocked() -> None                       # sıradaki engelli autoplay şarkılarını kaldırır
# core/commands.py: Commands(..., blocks: Blocks)
async def set_blocked(self, guild_id: int, track: Track, on: bool, actor: Actor) -> bool
```

Tablolar (`MIGRATIONS`'ın üçüncü girdisi):

```sql
CREATE TABLE favorites (
    guild_id INTEGER NOT NULL, owner_id INTEGER NOT NULL,
    track_key TEXT NOT NULL REFERENCES tracks (key), added_at REAL NOT NULL,
    PRIMARY KEY (guild_id, owner_id, track_key))
CREATE TABLE autoplay_blocks (
    guild_id INTEGER NOT NULL, track_key TEXT NOT NULL REFERENCES tracks (key),
    added_at REAL NOT NULL, PRIMARY KEY (guild_id, track_key))
```

Kurallar:

- Şarkı `upsert_track` ile saklanır. `key` parametreleri ham anahtardır; panelin açık anahtarını (`url#…`) karşılaştırma `public_key` ile yapılır, `PlaylistStore.remove_key`'deki gibi.
- `Autoplay.take` engelli anahtarı atlar. Havuz engeller yüzünden biterse bugünkü "uygun şarkı yok" yolu çalışır.
- `set_blocked` değişiklikte `blocks_changed` olayını gönderir (`"🚫 Autoplay'den çıkarıldı: {ad} ({kim})"` / `"📻 Autoplay'e geri alındı: …"`), sonra `player.drop_blocked()` çağırır. `drop_blocked` bir şey kaldırdıysa `player_changed` gönderir; yenisini sonraki `_prepare_transition` seçer.
- Engel yalnızca autoplay içindir: elle eklenen, listeden gelen ve döngüyle tekrarlanan şarkıya dokunmaz.

- [ ] **Step 1: Testleri yaz**

| Test | Doğrular |
|---|---|
| `test_marks.py::test_upgrade_from_version_2_keeps_everything` | v2 dosyası açılır, `eca.db.before-3` oluşur, eski satırlar durur |
| `::test_favorites_are_newest_first_and_apart_by_owner` | iki kişi ve `SHARED` birbirini görmez |
| `::test_favorite_twice_and_over_the_limit` | `False`, sonra `None`; satır sayısı değişmez |
| `::test_blocks_come_back_after_a_restart` | yeni `Blocks.load()` sonrası `has()` doğru |
| `::test_unreadable_blocks_do_not_stop_the_bot` | `load()` hata vermez, `has()` `False` |
| `test_player_transitions.py::test_autoplay_skips_blocked_songs` | havuz `[engelli, serbest]` → sıraya `serbest` girer |
| `::test_only_blocked_songs_found_is_told_once_music_stops` | hepsi engelli → `autoplay_failed` bir kez |
| `::test_blocking_the_waiting_song_brings_another` | bekleyen autoplay şarkısı kalkar, geçişten önce başkası gelir |
| `::test_blocked_song_of_a_user_plays` | elle eklenen engelli şarkı çalar |
| `test_commands.py::test_set_blocked_sends_one_event_only_if_something_changed` | ikinci çağrı `False`, olay yok |

- [ ] **Step 2:** `python -m uv run pytest tests/test_marks.py -q` → FAIL (modül yok)
- [ ] **Step 3:** Yukarıdaki arayüzleri uygula; `main.py`'de `Blocks` `Commands`'tan önce kurulup yüklenir.
- [ ] **Step 4:** `python -m uv run pytest tests/test_marks.py tests/test_storage.py tests/test_player_transitions.py tests/test_commands.py tests/test_startup.py -q` → PASS; `ruff check`, `ruff format --check` temiz
- [ ] **Step 5:** Commit `feat: songs that autoplay leaves out`

### Task 2: Favoriler ve kartın yeni düğmeleri

**Files:** Create: `core/favorites.py`, `discord_ui/fun_cog.py`, `tests/test_favorites.py`, `tests/test_fun_cog.py`; Modify: `discord_ui/card.py`, `core/playlists.py`, `core/commands.py` (`ACTION_NAMES`), `discord_ui/cog.py`, `discord_ui/pages.py`, `main.py`; Test: `tests/test_card.py`

**Interfaces — Produces:**

```python
# core/favorites.py
class Favorites:                                    # Commands, MarkStore, Library ile kurulur
    async def tracks(self, guild_id: int, owner_id: int) -> list[Track]
    async def add(self, guild_id: int, owner_id: int, track: Track, actor: Actor) -> bool
    async def remove(self, guild_id: int, owner_id: int, key: str, actor: Actor) -> Track
    async def toggle(self, guild_id: int, owner_id: int, track: Track, actor: Actor) -> bool  # artık favori mi
    async def play(self, guild_id: int, owner_id: int, actor: Actor) -> Played
# core/playlists.py: _without_missing_files modül işlevi olur, ikisi de kullanır
def without_missing_files(library: Library, tracks: list[Track]) -> list[Track]
```

Kart: üçüncü satır `np:favorite` (❤️) ve `np:block` (🚫, engelliyse kırmızı `danger`). Eski kartların düğmeleri çalışmaya devam eder.

Komutlar (`fun_cog.py`, `LibraryCog` gibi kart ve bildirim kanalını izler):

- `/favorites show [whose: benim|ortak]`, `/favorites play [whose]`, `/favorites remove song` (yalnızca kendi favorileri, otomatik tamamlama). `whose` varsayılanı `benim`. `show` ve `remove` yalnızca sorana görünür; `show` mevcut `TracksView`'ı kullanır.

Kurallar:

- ❤️ ses kanalında olmayı gerektirmez; 🚫 diğer düğmeler gibi aynı kanalı ister. İkisi de yalnızca basana yanıt verir: `❤️ **X** favorilerine eklendi.` / `💔 **X** favorilerinden çıkarıldı.` / `🚫 **X** autoplay'de artık çalmayacak. Geri almak için bir daha bas.` / `📻 **X** autoplay'e geri alındı.`
- Yanıttaki şarkı, basıldığı anda çalandır.
- Kişisel favori değişikliği olay göndermez, yalnızca reddedilirse `command` olayı olur. Ortak favorideki değişiklik `favorites_changed` gönderir.
- Dolu liste: `❌ Favoriler dolu, en fazla 500 şarkı olabilir!`. Boş liste: `📭 Henüz favorin yok! Kartta ❤️ düğmesine bas.` (ortak için: `📭 Ortak favorilerde şarkı yok! Panelden eklenir.`)

- [ ] **Step 1: Testleri yaz**

| Test | Doğrular |
|---|---|
| `test_favorites.py::test_personal_favorites_are_not_in_the_log` | `toggle` sonrası olay yok |
| `::test_shared_favorites_send_one_event` | `favorites_changed`, şarkı ve ad ile |
| `::test_playing_favorites_leaves_missing_files_out` | `Played.missing == 1`, sıra korunur |
| `::test_full_list_is_refused` | 501. şarkı `UserError` |
| `test_card.py::test_heart_needs_no_voice_channel` | kanalda olmayan kişi ekleyebilir |
| `::test_block_needs_the_same_channel` | başka kanaldaki reddedilir |
| `::test_block_button_is_red_for_a_blocked_song` | `style is danger` |
| `::test_two_people_have_their_own_hearts` | biri çıkarınca diğerininki kalır |
| `::test_buttons_when_the_song_ended_meanwhile` | `NOTHING_PLAYING`, hata yok |
| `test_fun_cog.py::test_show_is_only_for_the_one_who_asked` | `ephemeral`, sayfalama çalışır |
| `::test_remove_suggests_only_own_songs` | ortak ve başkasının şarkısı önerilmez |

- [ ] **Step 2:** `python -m uv run pytest tests/test_favorites.py tests/test_fun_cog.py -q` → FAIL
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** `python -m uv run pytest tests/test_favorites.py tests/test_fun_cog.py tests/test_card.py tests/test_cog.py tests/test_playlists.py tests/test_startup.py -q` → PASS; ruff temiz
- [ ] **Step 5:** Commit `feat: favourites, and buttons for them on the card`

### Task 3: `/play` önerileri

**Files:** Create: `core/suggestions.py`, `tests/test_suggestions.py`; Modify: `discord_ui/cog.py`, `core/commands.py`, `main.py`; Test: `tests/test_cog.py`

**Interfaces — Produces:**

```python
# core/suggestions.py
MOST = 25                                           # Discord fazlasını almaz
@dataclass(frozen=True, slots=True)
class Suggestion:
    label: str      # en fazla 100 karakter
    value: str      # en fazla 100 karakter, /play'e böyle döner
class Suggestions:                                  # Favorites, History, Playlists ile kurulur
    async def find(self, guild_id: int, user_id: int, typed: str) -> list[Suggestion]
    async def chosen(self, text: str) -> Track | str | None   # şarkı, liste adı ya da "öneri değil"
```

Kurallar:

- Sıra: kendi favorileri, ortak favoriler, geçmiş, çalma listeleri. Aynı şarkı bir kez görünür. Listelere en fazla 5 yer ayrılır ve onlar için hep yer kalır. Boş kutuda aynı sıra, en yeniler.
- Etiket: `❤️ Ad · Sanatçı`, `🕘 Ad · Sanatçı`, `📃 Liste adı`. Uzun etiket `clip` ile kısalır.
- Değer: `song:<public_key>` ya da `list:<ad>`. 100 karakteri aşan değer önerilmez, **kısaltılmaz**. Anahtar bulunamazsa metin düz arama sayılır; gerçek bir şarkı adı "song:" ile başlıyorsa aranır.
- Link yazılırken öneri yoktur. Öneriler YouTube'a sormaz.
- Süre sınırı 2 sn (`SUGGEST_SECONDS`); aşılırsa boş liste ve bir uyarı logu.
- Seçilen dosya klasörden, `url:` anahtarlı şarkı `require_playable_address`'ten geçer (`Catalog.find`'daki kural; ortak işlev çıkarılır, kopyalanmaz). `download` seçiliyken liste: mevcut `_NO_LISTS` hatası.

- [ ] **Step 1: Testleri yaz**

| Test | Doğrular |
|---|---|
| `test_suggestions.py::test_order_and_no_song_twice` | favori geçmişten önce, tek kez |
| `::test_typed_words_ignore_accents_and_case` | `"sarki"` → "Şarkı" |
| `::test_lists_always_have_room` | 40 şarkı eşleşirken 2 liste görünür, toplam ≤ 25 |
| `::test_values_never_exceed_100_characters` | uzun dosya adı önerilmez |
| `::test_link_gets_no_suggestions` | `https://…` → `[]` |
| `::test_text_that_only_looks_like_a_suggestion_is_searched` | `"song:bilinmeyen"` → `None` |
| `test_cog.py::test_play_with_a_suggested_song_asks_youtube_for_nothing_else` | arama yok, doğru şarkı kuyrukta |
| `::test_play_with_a_suggested_list_queues_the_list` | `played_text` yanıtı |
| `::test_play_with_a_list_deleted_meanwhile` | `🔍 Bu adda bir liste yok!` |
| `::test_slow_database_gives_no_suggestions` | 2 sn sonra `[]`, `/play metin` çalışır |

- [ ] **Step 2:** `python -m uv run pytest tests/test_suggestions.py -q` → FAIL
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** `python -m uv run pytest tests/test_suggestions.py tests/test_cog.py tests/test_web_library.py -q` → PASS; ruff temiz
- [ ] **Step 5:** Commit `feat: /play suggests songs and lists while typing`

### Task 4: Şarkı sözleri

**Files:** Create: `core/lyrics.py`, `core/lrclib.py`, `tests/test_lyrics.py`; Modify: `youtube/worker.py`, `youtube/client.py`, `discord_ui/fun_cog.py`, `discord_ui/pages.py`, `discord_ui/pickers.py`, `core/commands.py` (`ACTION_NAMES`), `main.py`, `selfcheck.py`; Test: `tests/test_worker_mapping.py`, `tests/test_youtube_client.py`, `tests/test_fun_cog.py`

**Interfaces — Produces:**

```python
# youtube/client.py
@dataclass(frozen=True, slots=True)
class Lyrics:
    text: str
    source: str     # "LyricFind", "Musixmatch", "LRCLIB"; boş olabilir
async def YouTube.lyrics(self, video_id: str) -> Lyrics | None      # Priority.BROWSE
# core/lrclib.py
def terms_of(track: Track) -> tuple[str, str] | None                # (şarkı, sanatçı); sanatçı bilinmiyorsa None
def best_of(found: list[dict], track: Track) -> str | None          # düz metin
async def ask(title: str, artist: str) -> list[dict]                # ağ; 8 sn, en fazla 1 MB
# core/lyrics.py
class LyricsFinder:                                 # youtube, ask ile kurulur
    async def of(self, track: Track) -> Lyrics      # yoksa ya da alınamazsa UserError
```

Kurallar:

- İşçi: `get_watch_playlist(videoId, limit=1)["lyrics"]` → varsa `get_lyrics(browseId)`; yoksa `None`. "Source: " öneki silinir. İşin adı panelde "Sözler aranıyor".
- Sıra: YouTube şarkısında önce YT Music, bulunamazsa ya da hata verirse LRCLIB. Dosya ve başka linklerde yalnızca LRCLIB.
- LRCLIB: `GET https://lrclib.net/api/search?track_name=…&artist_name=…`, başlık `User-Agent: discord-music-bot`. Başka alan gönderilmez.
- `terms_of`: başlıktaki, içinde `official, video, audio, lyric(s), visualizer, remaster(ed), hd, 4k, mv, klip, clip` geçen parantezler ve `feat./ft.` bölümü atılır. Sanatçı başlığın başında "Sanatçı - Ad" biçiminde yineleniyorsa çıkarılır. Sanatçı boşsa başlık " - " ile ikiye ayrılır; ayrılamıyorsa `None`.
- `best_of`: `fold` ile başlık eşit **ve** sanatçılardan biri diğerini içeriyor olmalı; iki süre de biliniyorsa fark en fazla 10 sn. En yakın süreli, `plainLyrics`'i dolu olan alınır. Hiçbiri uymuyorsa `None`.
- Bellek: son 50 şarkı; bulunan 24 saat, bulunamayan 1 saat. Hata saklanmaz. Aynı şarkı aynı anda bir kez sorulur (`web/api_library.py`'deki `Answers` `core/answers.py`'ye taşınır, iki yer de onu kullanır).
- Yok: `🔍 Bu şarkının sözleri bulunamadı.` İki kaynak da hata verdiyse: `❌ Sözler şu an alınamadı, birazdan tekrar dene.`
- `/lyrics [song]`: boşsa çalan şarkı, yoksa ilk arama sonucu. Uzun söz satır sınırından sayfalara bölünür (sayfa ≤ 3500 karakter), altta kaynak yazar. Markdown kaçışlanır.

- [ ] **Step 1: Testleri yaz**

| Test | Doğrular |
|---|---|
| `test_lyrics.py::test_terms` (parametreli) | `"Ada - Deniz (Official Video)"`, sanatçı `""` → `("Deniz", "Ada")`; `"Deniz (feat. Can) [4K]"`, `"Ada"` → `("Deniz", "Ada")`; `"Deniz"`, `""` → `None` |
| `::test_same_title_of_another_artist_is_refused` | `None` |
| `::test_same_song_of_another_length_is_refused` | 271 sn / 190 sn → `None`; canlı yayında (süre yok) kabul |
| `::test_youtube_first_then_lrclib` | YT `None` → LRCLIB; YT bulursa LRCLIB sorulmaz |
| `::test_only_title_and_artist_leave_the_bot` | istek adresinde tam olarak iki alan, başlıkta ad yok |
| `::test_large_or_broken_answer` | 1 MB üstü, HTML, 500, zaman aşımı → "alınamadı" |
| `::test_not_found_is_remembered_and_failures_are_not` | ikinci sorgu ağa çıkmaz / çıkar |
| `test_worker_mapping.py::test_lyrics_of_a_song_without_any` | `{"text": None}` |
| `test_fun_cog.py::test_long_lyrics_have_pages` | satır ortadan bölünmez, 4096 aşılmaz |

- [ ] **Step 2:** `python -m uv run pytest tests/test_lyrics.py -q` → FAIL
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** `python -m uv run pytest tests/test_lyrics.py tests/test_worker_mapping.py tests/test_youtube_client.py tests/test_fun_cog.py tests/test_web_library.py -q` → PASS; ruff temiz
- [ ] **Step 5:** Commit `feat: lyrics, from YouTube Music or LRCLIB`

### Task 5: İstatistiğin ayrıntısı ve unvanların verisi

**Files:** Modify: `storage/stats.py`; Test: `tests/test_stats.py`

**Interfaces — Produces:**

```python
@dataclass(frozen=True, slots=True)
class Person: id: int; name: str; count: int        # id 0: panelden, adıyla tanınır
@dataclass(frozen=True, slots=True)
class Titles:                                       # verisi yetmeyen None
    dj: Person | None
    night_owl: Person | None
    skipped: tuple[Track, int] | None
    impatient: Person | None
    explorer: Person | None
    obsession: tuple[Person, Track] | None          # count: o şarkıyı kaç kez
@dataclass(frozen=True, slots=True)
class Report:
    summary: Summary
    heatmap: list[list[int]]                        # [gün 0=pazartesi][saat], biten şarkılar
    timeline: list[tuple[float, float]]             # dilimin başı (epoch), dinlenen saniye
    unit: Literal["day", "month"]
    titles: Titles
async def Stats.report(self, guild_id: int, since: float, until: float, tz: str, *, top: int = 10) -> Report
```

`Stats.summary` aynı kalır (`top=5`). İkisi satırları aynı tek geçişten sayar; satırlar listede toplanmaz.

Unvan eşikleri (eşitlikte en son yapan kazanır, adı bilinmeyenler sayılmaz, autoplay'in seçtikleri kişiye yazılmaz):

| Unvan | Ölçü | En az |
|---|---|---|
| DJ | eklediği ve çalınan şarkı | 5 |
| Gece Kuşu | 00:00–06:00 arasında biten şarkıları | 3 |
| En Çok Geçilen Şarkı | `Summary.skipped`'ın ilki | 2 |
| Sabırsız | geçtiği şarkı (ne kadar dinlendiği önemsiz) | 3 |
| Kaşif | farklı şarkı | 5 |
| Takıntı | bir kişinin aynı şarkıyı tekrarı | 3 |

Zaman çizgisi: dönem en fazla 31 günse gün, uzunsa ay; yerel saat dilimine göre, boş dilimler 0 ile dolu. `since == 0` ise ilk çalmanın ayından başlar.

- [ ] **Step 1: Testleri yaz**

| Test | Doğrular |
|---|---|
| `::test_report_has_the_numbers_of_the_summary` | aynı veriyle eşit |
| `::test_heatmap_uses_the_local_time` | UTC 21:30 pazar, `Europe/Istanbul` → pazartesi 0 |
| `::test_timeline_has_empty_days` | yerel gece yarısından başlayan 7 günün 2'si dolu → 7 dilim, 5'i 0 |
| `::test_timeline_over_a_change_of_the_clock` | `America/New_York` Mart: günler tekrar etmez, eksilmez |
| `::test_timeline_of_all_time_starts_with_the_first_play` | boş yıllar yok |
| `::test_titles` (her unvan için sınırın altı ve üstü) | eşikler |
| `::test_same_person_in_the_panel_by_name` | "Emre" ve "EMRE" id 0 → bir kişi |
| `::test_night_owl_of_an_interrupted_song` | bölünen şarkı bir kez, bittiği saatle |
| `::test_report_of_nothing` | boş listeler, bütün unvanlar `None` |

- [ ] **Step 2:** `python -m uv run pytest tests/test_stats.py -q` → yeni testler FAIL
- [ ] **Step 3:** Uygula. 100.000 çalmada süreyi ölç ve rapora yaz (kılavuz 400 ms, sınır değil).
- [ ] **Step 4:** Aynı komut → PASS; ruff temiz
- [ ] **Step 5:** Commit `feat: statistics in detail, and who earned which title`

### Task 6: Özetin içeriği ve ayarları

**Files:** Create: `core/recap_text.py`, `tests/test_recap_text.py`; Modify: `core/settings.py`, `discord_ui/pages.py` (`settings_embed`); Test: `tests/test_settings.py`, `tests/test_settings_cog.py`

**Interfaces — Produces:**

```python
type Kind = Literal["weekly", "monthly"]
@dataclass(frozen=True, slots=True)
class RecapView:                                    # hepsi düz metin, markdown'sız
    title: str
    intro: str
    sections: tuple[tuple[str, tuple[str, ...]], ...]   # başlık, satırlar
def recap_view(kind: Kind, report: Report, before: Summary, since: float, until: float, tz: str) -> RecapView | None
# None: dönemde çalınan şarkı yok
```

Ayarlar (`SETTINGS`, `alert_user`'dan sonra):

| Anahtar | Ad | Varsayılan | Olabilir |
|---|---|---|---|
| `recap_channel` | Özetlerin kanalı | `None` | kanal |
| `recap_time` | Özetlerin saati | `"21:00"` | `HH:MM`, 00:00–23:59 |
| `weekly_recap` | Haftalık özet | `True` | açık/kapalı |
| `weekly_day` | Haftalık özetin günü | `6` | 0 (pazartesi) – 6 (pazar) |
| `monthly_recap` | Aylık özet | `True` | açık/kapalı |
| `monthly_day` | Aylık özetin günü | `1` | 1–28 |

İçerik, bu sırayla; boş bölüm yazılmaz:

- Başlık: `📅 Haftanın özeti (20–27 Aralık)` / `🗓️ Aralık ayının özeti`. Türkçe ay adları koddadır, `locale` kullanılmaz.
- Giriş: `142 şarkı, 9 sa 40 dk müzik.` Önceki dönemde en az 10 şarkı varsa ve fark en az %10 ise bir cümle: `Geçen haftadan %20 fazla.` / `Geçen aydan %35 az.`
- `🔥 En çok çalınanlar` (5), `🎤 En çok çalınan sanatçılar` (3), `🏆 Unvanlar`, `✨ Ayrıca` (en yoğun saat, autoplay'in payı).
- Unvan satırları: `🎧 Haftanın DJ'i: Emre, 42 şarkı açtı` (aylıkta `Ayın DJ'i`), `🦉 Gece Kuşu: …, gece yarısından sonra 12 şarkı`, `⏭️ En Çok Geçilen Şarkı: …, 6 kez`, `😤 Sabırsız: …, 15 şarkıyı geçti`, `🧭 Kaşif: …, 31 farklı şarkı`, `🔁 Takıntı: …, "X" şarkısını 9 kez açtı`.

- [ ] **Step 1: Testleri yaz**

| Test | Doğrular |
|---|---|
| `test_recap_text.py::test_weekly_and_monthly_titles` | ay sınırını aşan hafta: `27 Aralık – 3 Ocak`; iki uç da yerel tarihtir |
| `::test_missing_titles_have_no_line` | hiç unvan yoksa bölüm de yok |
| `::test_comparison_only_if_it_says_something` | 9 şarkılık dönem ya da %5 fark → cümle yok; önceki 0 → bölme hatası yok |
| `::test_nothing_played_gives_none` | `None` |
| `::test_names_stay_as_they_are` | `*_[x](y)` düz kalır (kaçışı gösteren yer yapar) |
| `test_settings.py::test_recap_settings` | varsayılanlar; `"24:00"`, `"9:5"`, gün 7 ve 29, `True` gün olarak reddedilir |
| `test_settings_cog.py::test_show_names_the_day_of_the_recap` | `Pazar 21:00`, `Her ayın 1'i 21:00` |

- [ ] **Step 2:** `python -m uv run pytest tests/test_recap_text.py -q` → FAIL
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** `python -m uv run pytest tests/test_recap_text.py tests/test_settings.py tests/test_settings_cog.py -q` → PASS; ruff temiz
- [ ] **Step 5:** Commit `feat: what a recap says, and its settings`

### Task 7: Özetlerin gönderilmesi

**Files:** Create: `core/recaps.py`, `discord_ui/recap_post.py`, `tests/test_recaps.py`; Modify: `discord_ui/channels.py`, `discord_ui/settings_cog.py`, `core/commands.py` (`ACTION_NAMES`), `main.py`; Test: `tests/test_settings_cog.py`, `tests/test_startup.py`

**Interfaces — Produces:**

```python
# core/recaps.py
GRACE = {"weekly": 2 * 86400, "monthly": 5 * 86400}
RETRY_SECONDS = 300
def last_due(kind: Kind, now: float, tz: str, day: int, at: str) -> float     # now'dan önceki ya da now
def next_due(kind: Kind, now: float, tz: str, day: int, at: str) -> float     # now'dan sonraki
def period_of(kind: Kind, due: float, tz: str) -> tuple[float, float]         # since, until
class Poster(Protocol):
    async def post(self, guild_id: int, view: RecapView) -> None              # olmazsa UserError
class Recaps:   # commands, stats, settings, meta, poster, guild_ids: Callable[[], list[int]], clock
    async def run(self) -> None                                               # bitmez; iptal edilir
    async def view(self, guild_id: int, kind: Kind) -> RecapView | None       # şimdi gönderilse
    async def send(self, guild_id: int, kind: Kind, actor: Actor) -> None
```

Kurallar:

- `meta` anahtarı `recap:{guild_id}:{kind}` = son sonuçlanan gönderim anı. Kayıt yoksa (ilk kurulum) `now` yazılır, hiçbir şey gönderilmez.
- Her uyanışta her sunucu ve tür için: açık ve `last_due > kayıt` ise gönderilir. `now - last_due > GRACE` ise atlanır, `recap_missed` (`warning`) ve kayıt ilerler. Dönem boşsa kayıt ilerler, `recap_empty` (`info`).
- Başarı: önce mesaj, sonra kayıt, sonra `recap_sent` (`info`). Başarısızlık: `recap_not_sent` **o özet için bir kez** (`error`; kanal seçilmemişse `warning`, metni `🔕 Haftalık özet gönderilemedi: Ayarlar'dan özet kanalı seç.`), sonra `RETRY_SECONDS`'ta bir denenir. Kanal bu arada seçilirse gider.
- `weekly_day`, `monthly_day`, `recap_time`, `timezone` değişince ya da özet açılınca o türün kaydı `now` olur. `recap_channel` değişince kayda dokunulmaz, hemen yeniden denenir. Bunun için `setting_changed` dinlenir.
- Uyku: bütün sunucuların en yakın `next_due`'suna kadar tek `asyncio` beklemesi, en fazla 24 saat (saat ayarı değişebilir); ayar değişince uyanır.
- Haftalık dönem yerel saatle 7 gün öncesinden başlar; aylık dönem `due`'dan önceki takvim ayıdır. Yaz saati geçişinde var olmayan saat ileri alınır, iki kez yaşanan saatte ilki kullanılır.
- `view`/`send`: haftalıkta şu ana kadarki 7 gün, aylıkta biten son ay. `send` zamanlanmış gönderimi etkilemez; boşsa `📭 Bu dönemde hiç şarkı çalınmadı, gönderilecek özet yok.`
- `recap_post.py`: embed; bütün metin `safe` ile kaçışlanır, `NO_MENTIONS`, alan sınırları (1024/6000) aşılırsa satır düşer. Kanal `chosen_channel(..., "recap_channel")`; embed yetkisi aranır.
- `/settings recaps [channel] [weekly] [monthly] [time]` (vermediğin değişmez, `silent` yok; kapatma `weekly`/`monthly` ile). Yanıt sıradaki iki tarihi yazar.
- Görev `_was_ready`'den sonra başlar, `_shut_down`'da diğer görevlerle iptal edilir.

- [ ] **Step 1: Testleri yaz** (sahte saat ve sahte `Poster`; gerçek bekleme yok)

| Test | Doğrular |
|---|---|
| `test_recaps.py::test_first_start_sends_nothing` | kayıt oluşur |
| `::test_bot_was_away_when_it_was_due` | 1 gün sonra dönünce bir kez; ikinci başlangıçta yok |
| `::test_too_late_is_told_and_left_out` | haftalık 3 gün → `recap_missed`, gönderim yok |
| `::test_failure_is_told_once_and_tried_again` | 3 başarısız, 4. başarılı → tek `recap_not_sent`, tek mesaj |
| `::test_no_channel_then_one_is_chosen` | uyarı bir kez; seçilince hemen gider |
| `::test_day_changed_to_one_that_passed` | gönderim yok, sıradaki doğru |
| `::test_switched_on_again` | kapalıyken geçen özet gitmez |
| `::test_weekly_and_monthly_at_the_same_moment` | iki ayrı mesaj |
| `::test_due_over_the_change_of_the_clock` | `America/New_York`, 02:30, Mart ve Kasım |
| `::test_period_of_january_is_december` | yıl sınırı |
| `::test_send_now_leaves_the_schedule_alone` | kayıt değişmez |
| `::test_run_sleeps_until_the_next_one` | bir günde en fazla birkaç uyanış |
| `test_settings_cog.py::test_recaps_tells_the_next_dates` | yanıtta iki tarih |
| `test_startup.py::test_recaps_end_with_the_bot` | kapanış süre sınırları içinde |

- [ ] **Step 2:** `python -m uv run pytest tests/test_recaps.py -q` → FAIL
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** `python -m uv run pytest tests/test_recaps.py tests/test_settings_cog.py tests/test_startup.py -q` → PASS; ruff temiz
- [ ] **Step 5:** Commit `feat: weekly and monthly recaps that arrive`

### Task 8: Panelin uçları

**Files:** Create: `web/api_fun.py`, `tests/test_web_fun.py`; Modify: `web/interfaces.py` (`Parts`: `favorites`, `blocks`, `stats`, `recaps`, `lyrics`), `web/server.py`, `web/live.py`, `web/api_admin.py`, `web/views.py`, `main.py`, `tools/panel_demo.py`; Test: `tests/test_web_live.py`, `tests/test_web_admin.py`, `tests/test_panel_demo.py`

**Interfaces — Consumes:** Görev 1–7'nin arayüzleri. **Produces:** yukarıdaki API tablosu; `GET /stats` yanıtı:

```python
{"plays": int, "listened": float, "autoplay": int, "busiest_hour": int | None,
 "songs": [{"track": track_view, "count": int}], "skipped": [{"track": track_view, "count": int}],
 "artists": [{"name": str, "count": int}], "people": [{"name": str, "count": int}],
 "heatmap": [[int]], "timeline": [{"start": float, "seconds": float}], "unit": "day" | "month"}
```

Kurallar:

- `period` yalnızca dört değerden biri olabilir. Dönemler yerel gün başında başlar: `week` 6 gün önce (7 dilim), `month` 29 gün önce (30 dilim), `year` 11 ay önceki ayın 1'i (12 dilim), `all` baştan. Yanıtlar `Answers` ile 60 sn bellekte kalır. Şarkılar `catalog.remember` ile hatırlanır; listeden eklenebilirler.
- Kişilerin yalnızca adı gider, kimliği gitmez.
- `_CHANGES`: `favorites_changed` → `favorites`, `blocks_changed` → `blocks`.
- `api_admin`: `recap_channel` `_CHANNELS`'a (embed yetkisiyle), `monthly_day` ve `weekly_day` `_BOUNDS`'a girer.
- Demo: favori, engel, istatistik, özet ve uydurma sözler dört sahnede çalışır; `long` sahnesinde uzun adlar, `empty` sahnesinde boş istatistik vardır.

- [ ] **Step 1: Testleri yaz**

| Test | Doğrular |
|---|---|
| `test_web_fun.py::test_favorites_of_the_panel_are_the_shared_ones` | kişisel favori görünmez |
| `::test_marks_have_public_keys_only` | imzalı adresli şarkının anahtarı `url#…` |
| `::test_block_and_take_back` | çalar da engeli bilir |
| `::test_stats_of_each_period_and_a_wrong_one` | 400 ve Türkçe metin |
| `::test_stats_tell_no_ids` | yanıtta 17+ haneli sayı yok |
| `::test_preview_is_what_is_sent` | `GET /recaps` = `Poster`'ın aldığı |
| `::test_send_without_a_channel` | 400, "Ayarlar'dan özet kanalı seç" |
| `::test_lyrics_of_an_unknown_song` | 400, `_UNKNOWN` metni |
| `::test_foreign_origin_is_refused` | her yeni `POST` için 403 |
| `test_web_live.py::test_favorites_and_blocks_tell_what_changed` | `changed` iletisi |

- [ ] **Step 2:** `python -m uv run pytest tests/test_web_fun.py -q` → FAIL
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** `python -m uv run pytest tests/test_web_fun.py tests/test_web_live.py tests/test_web_admin.py tests/test_panel_demo.py tests/test_startup.py -q` → PASS; ruff temiz
- [ ] **Step 5:** Commit `feat: the panel can ask for favourites, statistics, recaps and lyrics`

---

## Bölüm B: Panel

Her görevde: `npm test`, `npm run check`, `npm run build` temiz; demo sunucusunda 1280×800 ve 375×812, açık ve koyu temada bakılır; klavyeyle kullanılır; ekran okuyucu metinleri vardır. Demo portu her görevde bitince kapatılır.

### Task 9: Favoriler ve engeller

**Files:** Create: `lib/marks.svelte.ts`, `lib/marks.test.ts`, `pages/Favorites.svelte`, `pages/Blocks.svelte`; Modify: `lib/route.svelte.ts`, `lib/types.ts`, `lib/live.svelte.ts`, `lib/songs.ts`, `pages/Playlists.svelte`, `pages/Play.svelte`, `parts/Nav.svelte`, `parts/Icon.svelte`

**Interfaces — Produces:**

```ts
// lib/marks.svelte.ts
export function openMarks(): void;                       // $effect için, App'te bir kez
export const marks: { isFavorite(track: Track): boolean; isBlocked(track: Track): boolean };
export function setFavorite(track: Track, on: boolean): Promise<boolean>;
export function setBlocked(track: Track, on: boolean): Promise<boolean>;
```

- Her şarkı menüsüne iki satır: `Favorilere ekle` / `Favorilerden çıkar`, `Autoplay'de çalma` / `Autoplay'de yine çalsın`.
- Çal sayfasında, şarkı menüsünün yanında kalp düğmesi (`aria-pressed`, dolu/boş simge).
- "Listeler"in en üstünde `Ortak favoriler` satırı (şarkı sayısı, çal düğmesi); en altta `Autoplay'de çalmayanlar` bağlantısı. İki sayfa da menüde "Listeler"i etkin gösterir. Boş engel sayfası ne işe yaradığını tek cümleyle anlatır.
- Basınca hemen değişir, sunucu reddederse geri döner ve nedeni yazar.

- [ ] **Step 1: Testler** (`marks.test.ts`): reddedilince geri döner; iki hızlı basışta son istenen kalır; bağlantı dönünce yeniden sorulur; sunucu değişince eski sunucunun işaretleri görünmez; `songs.test.ts`: menü satırları duruma göre değişir.
- [ ] **Step 2:** `npm test -- marks` → FAIL
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** `npm test`, `npm run check`, `npm run build` → PASS; tarayıcı kontrolü
- [ ] **Step 5:** Commit `feat: favourites and autoplay blocks in the panel`

### Task 10: İstatistik sayfası

Uygulayan önce `dataviz` becerisini okur; renk ve biçim kararlarında "Kapak ışığı" belgesi önceliklidir.

**Files:** Create: `pages/Stats.svelte`, `parts/Heatmap.svelte`, `parts/Timeline.svelte`, `parts/Ranking.svelte`, `lib/stats.svelte.ts`, `lib/charts.ts`, `lib/charts.test.ts`; Modify: `lib/route.svelte.ts`, `lib/types.ts`, `parts/Nav.svelte`, `pages/More.svelte`

**Interfaces — Produces:**

```ts
// lib/charts.ts (saf)
export function levelOf(count: number, most: number): 0 | 1 | 2 | 3 | 4;   // ısı haritasının koyuluğu
export function barsOf(timeline: Slice[], width: number, height: number): Bar[];
export function sliceName(slice: Slice, unit: "day" | "month"): string;     // "23 Aralık", "Aralık 2026"
export function heatText(day: number, hour: number, count: number): string; // "Pazar 21.00: 14 şarkı"
```

- Menüde "İstatistik", "Geçmiş"ten sonra; telefonda "Diğer" altında.
- Üstte dönem seçimi (7 gün, 30 gün, 1 yıl, tüm zamanlar; adreste `?period=`, varsayılan 30 gün). Altında tek cümle: `142 şarkı, 9 sa 40 dk. Şarkıların %18'ini autoplay seçti.` Büyük sayı kutuları yoktur.
- Sıra: zaman çizgisi (dinlenen süre), en çok çalınan şarkılar (`TrackRow` ile, tek tıkla eklenir), sanatçılar ve ekleyenler yan yana, ısı haritası (7 satır, 24 sütun, pazartesi üstte), en çok geçilenler.
- Grafiklerin değeri fareyle, dokunmayla ve klavyeyle okunur; ekran okuyucuya aynı veri tablo olarak verilir. Renk tek başına bilgi taşımaz. Telefonda yatay kaydırma olmaz.
- Her şey sayfa açıkken bir kez sorulur, dönem değişince yeniden. Kendiliğinden yenilenmez.
- Boş dönem: `Bu dönemde hiç şarkı çalınmadı.` ve başka dönem seçme önerisi.

- [ ] **Step 1: Testler** (`charts.test.ts`): hepsi 0 iken bölme hatası yok; tek dolu dilim görünür; en küçük 0'dan büyük değer boş görünmez; ay ve gün adları Türkçe.
- [ ] **Step 2:** `npm test -- charts` → FAIL
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** `npm test`, `npm run check`, `npm run build` → PASS; demoda `playing`, `empty`, `long`
- [ ] **Step 5:** Commit `feat: the statistics page`

### Task 11: Özet ayarları, önizleme, şimdi gönder

**Files:** Create: `parts/Recaps.svelte`, `parts/RecapPreview.svelte`; Modify: `pages/Settings.svelte`, `parts/SettingChoice.svelte`, `parts/SettingText.svelte`, `lib/types.ts`, `lib/settings.svelte.ts`; Test: `lib/settings.test.ts`

- "Ayarlar"da "Uyarılar"dan önce `Özetler` bölümü: kanal, saat (`<input type="time">`), haftalık açık/kapalı ve günü (gün adları), aylık açık/kapalı ve günü (1–28). Kapalı özetin günü pasiftir.
- Kanal seçili değilken bölümün başında, uyarı renginde: `Kanal seçilmediği için özetler gönderilmiyor.`
- Her özet için `Önizle` ve `Şimdi gönder`. Önizleme pencerede `RecapView`'ı düz metin gösterir, `Şimdi gönder` orada da vardır. Gönderince `Haftalık özet gönderildi.` Kanal yokken `Şimdi gönder` pasiftir ve nedeni yazar.
- Dönem boşsa pencere bunu söyler, gönderme düğmesi olmaz.

- [ ] **Step 1: Testler** (`settings.test.ts`): gün sayı olarak gider; `recap_channel` için embed yetkisi olmayan kanal seçilemez; saat alanı boş bırakılınca eski değer kalır.
- [ ] **Step 2:** `npm test -- settings` → FAIL
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** `npm test`, `npm run check`, `npm run build` → PASS; demoda gönderme, kanalsız durum
- [ ] **Step 5:** Commit `feat: recaps are set up, previewed and sent from the panel`

### Task 12: Sözler

**Files:** Create: `parts/Lyrics.svelte`, `lib/lyrics.svelte.ts`, `lib/lyrics.test.ts`; Modify: `pages/Play.svelte`, `lib/types.ts`

- Çal sayfasında `Sözler` düğmesi (`aria-expanded`). Açılınca sözler şarkı adımlarının yerine, onların üstünde görünür; en fazla 65 karakter genişlikte, satırlar olduğu gibi, altta küçük yazıyla kaynak.
- Yalnızca açıkken sorulur; açık kalırsa her yeni şarkıda bir kez. Sayfadan çıkınca sorulmaz, dönünce açık/kapalı durumu hatırlanır. Şarkı hızlı geçilirse yalnızca sonuncusunun sözü gösterilir ve 1 sn'den kısa çalan şarkı sorulmaz.
- Bulunamadı ve alınamadı metinleri sunucudandır; ikincisinde `Tekrar dene`.

- [ ] **Step 1: Testler** (`lyrics.test.ts`): kapalıyken istek yok; şarkı değişince eski söz yeni şarkının altında görünmez; hızlı üç geçişte tek istek; hata sonrası yeniden deneme.
- [ ] **Step 2:** `npm test -- lyrics` → FAIL
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** `npm test`, `npm run check`, `npm run build` → PASS; JS gzip boyutu rapora yazılır (< 100 KB)
- [ ] **Step 5:** Commit `feat: lyrics in the panel`

---

## Bölüm C: Kapanış

### Task 13: Önceki aşamalardan kalan küçük işler

**Files:** Modify: `youtube/worker.py`, `discord_ui/card_manager.py`; Test: `tests/test_worker_mapping.py`, `tests/test_card.py`

1. Keşfet'in bölüm başlıkları Türkçe gelsin: ana sayfa için `YTMusic(language="tr", location="TR")` ayrı kurulur; arama, liste ve radyo bugünkü gibi kalır. Kart türü ve süre çözümü Türkçe metinle de doğru olmalıdır.
2. `/queue` ya da `/history`'den sonra panelden müzik açılınca, kart kanalı seçilmemişse kart o kanala gelir (`offer()` kanalı unutmaz).
3. Discord kartı izinlere rağmen reddederse her değişiklikte değil, 60 sn'de bir denenir.

- [ ] **Step 1: Testler:** `test_home_in_turkish_has_cards` (kayıtlı biçime benzer uydurma yanıt), `test_card_comes_where_a_command_was_used_before`, `test_refused_card_waits_before_the_next_try`
- [ ] **Step 2:** `python -m uv run pytest tests/test_worker_mapping.py tests/test_card.py -q` → yeni testler FAIL
- [ ] **Step 3:** Uygula. Gerçek YouTube Music'e **bir** ana sayfa isteğiyle dene, başlıkları rapora yaz.
- [ ] **Step 4:** Aynı komut → PASS; ruff temiz
- [ ] **Step 5:** Commit `fix: Turkish headings in Explore, and two gaps of the card`

### Task 14: Haftalık yt-dlp güncellemesi

**Files:** Create: `.github/workflows/refresh.yml`; Modify: `.github/workflows/build.yml` (`workflow_call`, girdi `ref`), `README.md`

- Pazartesi 03:17 UTC ve elle: `v2`'yi alır, `uv lock --upgrade-package yt-dlp --upgrade-package yt-dlp-ejs --upgrade-package ytmusicapi`. Kilit değişmediyse biter. Değiştiyse testler, sonra `v2`'ye commit (`chore: update yt-dlp`), sonra aynı `build.yml` ile imaj. İmaj etiketi yeni commit'inkidir.
- Test ya da `selfcheck` geçmezse `:v2` imajı değişmez.
- Yetkiler iş başına en az: yalnızca commit atan işte `contents: write`.
- GitHub zamanlanmış işleri yalnızca varsayılan dalda çalıştırır: `v2` varsayılan dal olana (ya da `master`'a birleşene) kadar bu iş **çalışmaz**. README ve son rapor bunu söyler.

- [ ] **Step 1:** Yaz; `actionlint` varsa onunla, yoksa YAML ayrıştırıp işleri elle izleyerek denetle.
- [ ] **Step 2:** `uv lock` komutunu geçici bir kopyada çalıştır: yalnızca bu paketler değişmeli.
- [ ] **Step 3:** Commit `ci: a new yt-dlp every week`

### Task 15: Belgeler, dağıtım, kabul

**Files:** Modify: `README.md`, `selfcheck.py`; Create: `docs/asama-2-sonuclari.md`, `docs/asama-3-sonuclari.md`, `docs/asama-4-sonuclari.md`

- [ ] **Step 1:** README: yeni komutlar, özetlerin kurulumu, favoriler, sürüm 3 ve geri dönüş, LRCLIB'e ne gittiği. `selfcheck` yeni modülleri yükler. Commit `docs: phase 4`
- [ ] **Step 2:** Bütün dal incelemesi (tek), bir düzeltme turu, bir yeniden inceleme.
- [ ] **Step 3:** Kullanıcı onayıyla push → CI yeşil → Coolify Redeploy. Kontrol: `/health` 200, veritabanı sürümü 3 ve `eca.db.before-3` var, logda hata yok, kuyruk yerinde, bütün sayfalar gerçek veriyle açılıyor.
- [ ] **Step 4:** Kullanıcıyla deneme listesi (Aşama 2, 3 ve 4 birlikte):
  - uyarı ve özet kanalını seç; `Önizle`, `Şimdi gönder`
  - karttaki ❤️ ve 🚫; `/favorites show`, `/favorites play`; bir arkadaşının favorileri sende görünmez
  - `/play` yazarken öneri; bir liste seç
  - `/lyrics` Türkçe ve yabancı bir şarkıda, panelde Sözler
  - yalnızca panelden müzik açma, ses ve kart; `/volume 30` ve `/skip` panelde bir saniyede; iki kişi aynı anda sürükleme; telefonda çift dokunma ve sürükleme
  - şarkı çalarken yeniden dağıtım; oturumsuz çerez, sonra geçerli çerez; `/settings alerts`; boş kanaldan ayrılma
  - bir akşam kullanım, ardından bellek ölçümü (boşta < 120 MB)
- [ ] **Step 5:** Sonuç belgeleri, kararların ve ertelenen küçük eksiklerin listesi; ardından superpowers:finishing-a-development-branch (v2'nin varsayılan dal olması dahil).
