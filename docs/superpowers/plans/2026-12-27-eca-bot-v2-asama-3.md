# ECA-BOT v2 Aşama 3 (Web Paneli) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bot tarayıcıdan yönetilsin: çalma, kuyruk, listeler, ayarlar; ne yaptığı ve neyin bozulduğu canlı görünsün, çerez panelden yenilensin.

**Architecture:** Bugün yalnızca `/health` veren aiohttp sunucusu aynı süreçte büyür: JSON API, tek bir WebSocket ve derlenmiş panel. Kurallar `core/`'da kalır; `web/` isteği komuta, sonucu JSON'a çevirir. Discord'a özgü işler (kanallar, katılma) bir arayüzün arkasında `discord_ui/panel.py`'dedir. Panel Svelte ile yazılır, imaj derlenirken statik dosyaya döner; sunucuda Node çalışmaz.

**Tech Stack:** aiohttp 3.14 (zaten var), Svelte 5, Vite 8, TypeScript, Vitest, svelte-check; derlemede Node 26 LTS. Python'a yeni çalışma zamanı bağımlılığı eklenmez.

**Spec:** `docs/superpowers/specs/2026-12-26-eca-bot-v2-design.md` (Bölüm 4, 6 "Playlist'ler" ve "Geçmiş", 7, 8, 9, 10). Önceki kararlar: `docs/asama-1-kararlar.md`, `docs/superpowers/plans/2026-12-26-eca-bot-v2-asama-2.md`.

## Global Constraints

- `requires-python = ">=3.14"`. Yeni Python çalışma zamanı bağımlılığı ve yeni ortam değişkeni eklenmez.
- `import disnake` `player/`, `core/`, `storage/` altında yasak; bu aşamadan itibaren `web/` altında da yasak.
- Panelde giriş yoktur (koruma Cloudflare Access ve VPN'de). Değişiklik yapan istekler ve WebSocket yalnızca panelin kendi adresinden kabul edilir.
- Token, çerez içeriği ve imzalı ses adresleri hiçbir yanıtta, logda ve veritabanında yer almaz. Çerez içeriği panelde gösterilmez.
- Discord kimlikleri JSON'da **metindir** (`"123…"`): JavaScript 2^53'ten büyük sayıları bozar.
- Panelde `{@html}` kullanılmaz; başlıklar ve adlar yabancılardan gelir.
- Panel dışarıdan dosya yüklemez (yazı tipi, betik, analiz). Tek istisna kapak resimleridir.
- Kullanıcıya görünen metinler Türkçe ve v1 tonunda. Kod, olay ve API adları İngilizce.
- Açık panel yokken panel iş yapmaz: durum hazırlanmaz, zamanlayıcı çalışmaz.
- YouTube'a istek azdır: Keşfet yalnızca açılınca sorar, ana sayfa 1 saat, arama 10 dakika bellekte kalır. Testler gerçek YouTube'a çıkmaz.
- Kaynak hedefleri: boşta 120 MB altı; imaj 500 MB altı; panelin derlenmiş JS'i gzip ile 100 KB altı.
- Yerelde yalnızca etkilenen test dosyaları çalıştırılır; tamamını CI çalıştırır.
- Commit mesajları oturumdaki attribution satırıyla biter. Push ve dağıtım yalnızca kullanıcı onayıyla. `ONBOARDING.md` commit'e girmez.

## Review Focus

1. Cloudflare Access oturumu panel açıkken doldu → panel sonsuza dek "bağlanıyor" demez, "Oturum doldu, sayfayı yenile" der; yeniden dağıtım sırasındaki 502 sayfasını ise oturum dolması sanmaz. (Görev 11)
2. Discord'a ulaşılamıyor → panel yine açılır ve bunu söyler; `/health` yüzünden Traefik paneli gizlemez. (Görev 2)
3. Şarkı sürüklenirken kuyruk değişti (şarkı bitti, biri ekledi) → doğru şarkı taşınır ya da anlaşılır bir hata çıkar, başka şarkı oynamaz. (Görev 3)
4. Liste adında `/`, `%`, `?`, emoji ya da HTML var → açılır, çalınır, silinir ve düz metin görünür. (Görev 8, 13)
5. Çalışan çerezin üstüne bozuk ya da oturumsuz dosya yüklendi → eskisi yerinde kalır, nedeni yazılır. (Görev 7)

## Bu planda verilen kararlar

Tasarımda açık kalanlar. Kullanıcı planı okurken değiştirebilir.

| Karar | Neden |
|---|---|
| Panelden yöneten kişinin ses kanalında olması gerekmez | Adrese ulaşabilen herkes zaten yönetebiliyor; v1 de böyleydi |
| Panelden şarkı eklenince bot kanalda değilse ve yalnızca **bir** ses kanalında insan varsa oraya girer; yoksa şarkı kuyruğa girer ve panel kanal sordurur | Tek kanal varken sormak gereksiz, birkaç taneyken tahmin yanlış olur |
| Panelden kanal seçilince bot, bulunduğu kanalda dinleyen olsa da geçer | Seçim açıkça yapılıyor; Discord'daki kural (`/join`) değişmez |
| Ekleyen adı, Cloudflare'in verdiği e-postanın `@` öncesidir; yoksa "Panel" | Tasarım Bölüm 9; e-postanın tamamı saklanmaz ve gösterilmez |
| `/health`, Discord bağlantısı kopsa da 200 döner; bağlantı durumu panelde görünür | Traefik sağlıksız kapsayıcıyı yayından çekiyor: Discord'a ulaşılamadığında panel de kapanırdı. Bedeli: Coolify'ın "Healthy" yazısı yalnızca sürecin yanıt verdiğini söyler |
| Çalışmayan yeni çerez geri alınır, eskisi kullanılmaya devam eder | "Denenir ve çalışıyorsa kullanılır" (Bölüm 7) |
| Müzik klasörü "Listeler" sayfasında bir bölümdür, ayrı menü değildir | Tasarımdaki menü korunur |
| **Proxy ayarı yapılmaz** (tasarım Bölüm 8, "Bakım") | Sunucu YouTube'a proxysiz ulaşıyor; gerekirse ayrı küçük bir iş |
| İstatistik sayfası menüde yer almaz, Aşama 4'te gelir | Tasarımın aşama tablosu böyle ayırıyor; boş sayfa gösterilmez |
| Birden çok sunucu varsa üstte seçici çıkar, tek sunucuda görünmez | Tasarım tek sunucuya göre |

**Aşama 4'e bırakılanlar:** istatistik sayfası, özetler ve ayarları, favoriler, autoplay engeli, sözler, `/play` önerileri.

**Aşama 2'den açık olanlar** bu planı bekletmez, ama orada çıkan hata önce düzeltilir: Discord denemeleri, boştaki bellek ölçümü, bir akşam kullanım.

## Dosya yapısı

| Dosya | Sorumluluk |
|---|---|
| `eca_bot/web/server.py` (yeni, `health.py`'nin yerine) | Uygulamayı kurar, `/health`, statik panel, kapanış |
| `eca_bot/web/guard.py` | Aynı adres kontrolü, güvenlik başlıkları, hatayı JSON'a çevirme, `actor_of` |
| `eca_bot/web/views.py` | Çalar, kuyruk, şarkı ve olayların JSON hâli |
| `eca_bot/web/catalog.py` | Panele gösterilen şarkıları anahtarla geri bulur |
| `eca_bot/web/live.py` | WebSocket istemcileri ve gönderilecek değişiklikler |
| `eca_bot/web/interfaces.py` | `Discord` arayüzü (kanallar, katılma) |
| `eca_bot/web/api_player.py`, `api_library.py`, `api_admin.py` | Uçlar: çalma ve ses / keşfet, listeler, geçmiş, dosyalar / ayarlar, loglar, çerez |
| `eca_bot/discord_ui/panel.py` | `Discord` arayüzünün disnake'li hâli |
| `eca_bot/core/tracks.py` | `public_address`, `raw_title` (`discord_ui/text.py`'den taşınır) |
| `eca_bot/core/plain.py` | Veriyi gizli bilgisiz JSON'a çevirme (`recorder.py`'den taşınır) |
| `eca_bot/storage/events.py` | Logları süzerek okuma |
| `panel/` | Svelte kaynağı; çıktı `eca_bot/web/static/` (git'e girmez) |
| `tools/panel_demo.py` | Token ve Discord olmadan, sahte çalarla gerçek web sunucusu |

## API

Hepsi `/api/guilds/{guild_id}` altındadır, `*` işaretliler `/api` altında. Hata yanıtı her zaman `{"error": "<Türkçe metin>"}`: `UserError` 400, yabancı adres 403, bilinmeyen sunucu 404, beklenmeyen hata 500. Gövde ve yanıt JSON'dur.

| Uç | Ne yapar | Görev |
|---|---|---|
| `GET /bootstrap`* | sunucular, filtreler, sınırlar, panel sürümü | 2 |
| `POST /do/{action}` | çalar komutları | 3 |
| `POST /play` `{text}` · `POST /queue` `{key}` · `POST /save` `{item_id}` | ekle / bilinen şarkıyı ekle / MP3 kaydet | 3 |
| `GET /live`* (WebSocket, `?guild=`) | canlı durum | 4 |
| `POST /voice/join` `{channel_id}` · `POST /voice/leave` | ses kanalı | 5 |
| `GET /settings` · `PATCH /settings` `{values}` | ayarlar | 6 |
| `GET /events?level&kind&op&q&before&limit` | loglar | 6 |
| `POST /cookies`* (düz metin gövde) | çerez yükleme | 7 |
| `GET /playlists` · `GET /playlists/songs?name=` · `POST /playlists/{create,link,import,add,remove,move,rename,delete,play}` | listeler; ad hep gövdede ya da sorguda, yolda değil | 8 |
| `GET /history?q&page` · `GET /library?q` | geçmiş, müzik klasörü | 8 |
| `GET /explore/home` · `GET /explore/search?q&kind` · `GET /explore/collection?ref=` | YT Music | 9 |

---

## Bölüm A: Sunucu tarafı

### Task 1: Görsel taslaklar (kullanıcı seçer)

Alt ajan görevi değildir; yöneten oturum `frontend-design` becerisiyle yapar. Görev 2–10 cevabı beklemeden ilerler, Görev 11 bekler.

- [ ] **Step 1:** Aynı içeriği (çalan şarkı, 6 şarkılık kuyruk, uyarı şeridi, "şu an yapılan", loglardan bir bölüm) üç ayrı tarzda, tek HTML sayfasında göster. Her taslak masaüstü ve 375 px telefon görünümünü içerir. Gerçek kişi adı, sunucu adı ya da gizli bilgi kullanılmaz.
- [ ] **Step 2:** Kullanıcı birini seçer ya da karıştırır. Karar `docs/superpowers/specs/2026-12-27-panel-gorsel.md`'ye yazılır: renkler (koyu ve açık), yazı tipi yığını, ölçüler, kapak kullanımı, simgeler, hareket. Commit `docs: choose the look of the panel`.

### Task 2: Web sunucusu, koruma, sağlık

**Files:** Create: `web/server.py`, `web/guard.py`, `web/interfaces.py`; Delete: `web/health.py`; Modify: `main.py`, `Dockerfile` (yorum), `README.md` (`/health` satırı); Test: `tests/test_web_server.py` (`test_health.py`'nin yerine)

**Interfaces — Produces:**

```python
# web/interfaces.py
@dataclass(frozen=True, slots=True)
class Guild: id: int; name: str; icon: str
class Discord(Protocol):
    @property
    def connected(self) -> bool: ...
    def guilds(self) -> list[Guild]: ...            # Görev 5 kanal yöntemlerini ekler
# web/server.py
@dataclass(frozen=True, slots=True)
class Parts:                                        # sonraki görevler alan ekler
    commands: Commands; settings: Settings; discord: Discord
async def serve(parts: Parts, port: int, host: str = "0.0.0.0", *, static: Path = STATIC) -> web.AppRunner
PARTS: web.AppKey[Parts]
# web/guard.py
actor_of(request: web.Request) -> Actor             # Requester(0, ad), via="web"
guild_of(request: web.Request, *, none: bool = False) -> int   # bilinmiyorsa 404; `none`: 0 (sunucusuz) da olur
async def body_of(request: web.Request, **fields: type) -> dict[str, Any]   # eksik/yanlış tür: UserError
```

Kurallar:

- `GET`/`HEAD` dışındaki istekler ve WebSocket: `Origin` başlığı var ve ana makinesi (port dahil) `Host` ile aynı; değilse 403. Gövdeli istek `application/json` ister (çerez hariç).
- Her yanıtta: `Content-Security-Policy: default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`; `/api` yanıtlarında `Cache-Control: no-store`.
- `Cf-Access-Authenticated-User-Email` yalnızca ad içindir: `@` öncesi, `without_unseen` ve 40 karakter sınırıyla. Yetki kararı verilmez.
- Discord'a hiç bağlanılamadıysa bilinen sunucu yoktur (`guilds: []`). Canlı bağlantı ve loglar o zaman `0` ile çalışır ve sunucusuz olayları verir; panel yalnızca Loglar'ı ve çerez bölümünü açar.
- Statik: `/` → `index.html` (`no-cache`), `/assets/*` → `max-age=31536000, immutable`. Klasörün dışına çıkılmaz. `index.html` yoksa `/` 503 ve "Panel bu kurulumda yok." döner, API ve `/health` çalışır.
- `build` = `index.html` içeriğinin SHA-256'sının ilk 12 karakteri.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_health_does_not_need_discord` | `connected=False`, sunucu yok → `/health` 200 `ok`; `GET /api/bootstrap` 200, `connected: false`, `guilds: []` |
| `test_foreign_origin_is_refused` | `POST` + `Origin: https://evil.example` → 403, komut çalışmaz; `Origin` yok → 403; aynı ana makine → geçer |
| `test_websocket_of_another_page_is_refused` | yabancı `Origin` ile yükseltme → 403 |
| `test_name_comes_from_cloudflare` | `ayse.k@example.com` → `Requester(0, "ayse.k")`; başlık yok → `"Panel"`; yanıtta e-postanın tamamı geçmez |
| `test_errors_are_json` | `UserError("x")` → 400 `{"error": "x"}`; `RuntimeError("gizli")` → 500, gövdede "gizli" yok, logda iz var |
| `test_ids_are_text` | kimliği `2**60 + 1` olan sunucu bootstrap'ta `str(2**60 + 1)` |
| `test_static_files` | başlıklar; `/assets/../server.py` ve kodlanmış hâli 404; `index.html` yokken 503 |
| `test_port_in_use` | bugünkü beklenti aynen |
| `test_web_does_not_import_disnake` | `test_core_basics.py`'deki denetim `web/`'i de kapsar |

- [ ] **Step 2: Run** `uv run pytest tests/test_web_server.py tests/test_core_basics.py -q` → FAIL.
- [ ] **Step 3: Uygula.** `main.py` sunucuyu bugünkü yerde (Discord'a bağlanmadan hemen önce) açar. Bootstrap: `{build, connected, guilds: [{id, name, icon}], filters: [{name, label}], loops, max_volume, max_crossfade}`.
- [ ] **Step 4: Run** (ayrıca `tests/test_startup.py`) → PASS. **Step 5: Commit** `feat: serve a guarded API next to /health`.

### Task 3: Çalma ve kuyruk uçları

**Files:** Create: `core/tracks.py`, `web/views.py`, `web/catalog.py`, `web/api_player.py`; Modify: `core/commands.py`, `discord_ui/text.py`, `storage/history.py`; Test: `tests/test_web_player.py`, `tests/test_commands.py`

**Interfaces — Produces:**

```python
# core/commands.py: ACTIONS'a eklenir
"move": item_id: str, before: str | None      # `before` şarkısının önüne; None: sona
Commands.save_track(guild_id: int, item_id: str, actor: Actor) -> None     # çalan ya da bekleyen şarkıyı MP3 yap
# storage/history.py
History.track(key: str) -> Track | None       # tracks tablosundan
# web/catalog.py
class Catalog:                                # son 2000 şarkı bellekte, sonra veritabanı
    def __init__(self, history: History, library: Library) -> None
    def remember(self, tracks: Iterable[Track]) -> None
    async def find(self, key: str) -> Track   # bilinmiyorsa UserError
# web/views.py
track_view(track: Track) -> dict      # key, title, artist, duration, thumbnail, link, source
item_view(item: QueueItem) -> dict    # id, track, requester, autoplay
player_view(player: Player) -> dict   # state, current, position, rate, volume, loop, filter, crossfade,
                                      # normalize, autoplay, connected, waiting
```

Kurallar:

- Tarayıcıdan şarkı bilgisi ya da adres **kabul edilmez**, yalnızca `key`: `add_track` adresi denetlemez, uydurulmuş bir adres iç ağa istek attırabilirdi. Bilinmeyen ama geçerli bir `yt:<kimlik>` `play()` üzerinden geçer.
- `POST /do/{action}` izinli eylemler ve alan türleri tek bir tabloda durur: `skip previous pause resume stop shuffle clear` (alansız), `seek {to: str}`, `remove {item_id}`, `move {item_id, before}`, `volume {level}`, `loop {mode}`, `filter {name}`, `crossfade {seconds}`, `normalize {on}`, `autoplay {on}`.
- `link` ve `thumbnail` kartla aynı kuraldan geçer: YouTube dışı imzalı adresler verilmez, başlığı adres olan şarkıda sorgu kısmı görünmez.
- `rate` geçerli filtrenin hızıdır (`FILTERS[…][2]`): tarayıcı çubuğu onunla ilerletir.
- Ekleme yanıtı: `{count, title, position, connected, paused}`.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_move_while_the_queue_changes` | kuyruk `A B C`; A çalmaya başladıktan sonra `move(C, before=B)` → `C B`; `before` artık kuyrukta değilse `UserError`, sıra aynı |
| `test_move_replaces_a_prepared_song` | ilk sıra değişince hazırlanan eski şarkı çalmaz, yenisi çalar |
| `test_action_table` | bilinmeyen eylem 404; `volume {level: "50"}` ve `{level: true}` 400; `volume {level: 30}` uygulanır ve saklanır |
| `test_invented_address_is_refused` | `{key: "url:http://127.0.0.1/x"}` → 400, kuyruk boş |
| `test_known_song_is_queued` | veritabanındaki `url:` şarkısı ve `file:` şarkısı eklenir; ekleyen "Panel", olayda `via="web"` |
| `test_views_hide_signed_addresses` | `https://x/a.mp3?sig=S` → yanıtın hiçbir yerinde `S` yok; `QueueItem.stream` hiç görünmez |
| `test_save_from_the_queue` | `POST /save` → `track_saved`; bilinmeyen `item_id` → 400 |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** (`test_web_player test_commands test_card test_history`) → PASS. **Step 5: Commit** `feat: control the player over the API`.

### Task 4: Canlı durum

**Files:** Create: `web/live.py`, `core/plain.py`; Modify: `storage/recorder.py`, `core/commands.py` (`saving`), `core/saves.py`, `main.py`; Test: `tests/test_web_live.py`

**Interfaces — Produces:**

```python
# core/plain.py
plain(value: Any) -> Any                      # bugünkü recorder._plain, aynı davranış
# core/commands.py
Commands.saving -> list[QueueItem]            # ilki kaydediliyor, diğerleri sırada
# web/live.py
class Live:
    def __init__(self, parts: Parts) -> None  # bus'a abone olur
    async def handle(self, request: web.Request) -> web.WebSocketResponse
    def refresh(self, guild_id: int, part: str) -> None    # main.py: ses kanalı ve bağlantı değişince
    async def close(self) -> None             # hepsini 1001 ile kapatır
```

Sunucudan gelen iletiler, hepsinde `type`:

| `type` | İçerik | Ne zaman |
|---|---|---|
| `hello` | `build` | bağlanınca, hepsinin başında |
| `player` | `player_view` | değişince; çalarken 10 sn'de bir (saat kaymasın) |
| `queue` | `items` | yalnızca sıra ya da bir şarkının bilgisi değişince |
| `jobs` | `running: [{name, title, seconds}]`, `saving: [title]`, `last_error: {ts, message} \| null` | iş başlayınca, bitince |
| `health` | `problem`, `since`, `text`, `cookies: {present, changed_at}` | bağlanınca, değişince |
| `voice` | `connected` (Discord), `channel`, `channels` | Görev 5 |
| `event` | `ts, level, kind, op, message, data` | her olay (`player_changed` hariç) |
| `changed` | `what`: `playlists`, `settings`, `library` | ilgili olaydan sonra |

Her istemcinin tek gönderme görevi vardır. Durum iletileri türüne göre birbirinin yerini alır, olaylar en çok 200 birikir; taşarsa `{"type": "changed", "what": "events"}` gider ve panel logu yeniden okur. Değişiklikler 100 ms toplanır. 20 sn'lik ping; istemciden gelen iletiler okunup atılır.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_first_messages` | `hello`, ardından `player queue jobs health voice` birer kez |
| `test_queue_is_sent_only_when_it_changed` | ses değişince yalnızca `player`; şarkı eklenince ikisi de |
| `test_burst_is_one_message` | arka arkaya 50 değişiklik → en çok 2 `player`, sonuncusu son hâl |
| `test_slow_client_does_not_hold_the_others` | okumayan istemci varken diğeri iletiyi 1 sn içinde alır; 5000 olaydan sonra bekleyen ileti 210'u geçmez |
| `test_events_carry_no_secrets` | verisinde `cookies` ve imzalı adres olan olay → ayıklanmış |
| `test_nothing_is_built_without_clients` | istemci yokken `player_view` çağrılmaz |
| `test_other_guild_is_not_shown` | sunucu 6'nın olayı ve çaları 5'i izleyene gitmez; sunucusuz (`None`) ve bota ait (`0`) olay herkese gider; `guild=0` ile bağlanan yalnızca bunları, `jobs` ve `health`'i alır |
| `test_shutdown_closes_clients` | iki açık istemciyle `cleanup()` 0,4 sn'den kısa |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** (`test_web_live test_storage test_commands test_startup`) → PASS. **Step 5: Commit** `feat: push live state to the panel`.

### Task 5: Ses kanalı

**Files:** Create: `discord_ui/panel.py`; Modify: `discord_ui/channels.py`, `web/interfaces.py`, `web/api_player.py`, `web/live.py`, `main.py`; Test: `tests/test_panel_discord.py`, `tests/test_web_player.py`

**Interfaces — Produces:**

```python
# web/interfaces.py: Discord'a eklenir
class VoiceChannel: id: int; name: str; people: int; here: bool
class TextChannel: id: int; name: str; writable: bool; embeds: bool
def voice_channels(self, guild_id: int) -> list[VoiceChannel]   # Discord'daki sırayla
def text_channels(self, guild_id: int) -> list[TextChannel]
async def join(self, guild_id: int, channel_id: int) -> None
async def leave(self, guild_id: int) -> None
async def come(self, guild_id: int) -> bool       # kanalda mı; değilse tek dolu kanala girer
def require_writable(self, guild_id: int, channel_id: int, *, embeds: bool) -> None
# discord_ui/channels.py
async def go_to(channel, commands: Commands) -> None   # bağlanır ya da dinleyen olsa da geçer
```

`go_to`, `ensure_voice` ile aynı kilidi ve izin denetimini kullanır; `_move`'un "dinleyen var" koşulu çağırana taşınır. `POST /play`, `/queue` ve `/playlists/play` önce `come()` çağırır; `come()` hata verirse şarkı yine kuyruğa girer, hata metni yanıtta `voice_error` olur. `join` ve `leave` `commands.recorded("join"/"leave")` içindedir; `leave` `tell_leave_wanted` yollar ki bot geri dönmesin.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_comes_to_the_only_people` | bir kanalda insan, birinde yalnızca bot → insanlı kanala girer, şarkı çalar |
| `test_does_not_guess_between_two` | iki dolu kanal → girmez, şarkı kuyrukta, `connected: false` |
| `test_choice_moves_the_bot` | dinleyen varken panelden seçim → geçer; aynı durumda Discord `/join` bugünkü gibi reddeder |
| `test_leave_is_wanted` | `leave` → bağlantı kurulunca bot geri gelmez, kuyruk durur |
| `test_channel_without_permission` | 400, izin metni; şarkı eklenirken → 200 ve `voice_error` |
| `test_channels_are_pushed` | biri kanala girince `voice` iletisinde `people` artar |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** (`test_panel_discord test_web_player test_cog test_returning test_idle`) → PASS. **Step 5: Commit** `feat: join and leave voice channels from the panel`.

### Task 6: Ayarlar ve loglar

**Files:** Create: `storage/events.py`, `web/api_admin.py`; Modify: `core/settings.py`, `storage/recorder.py`, `main.py`; Test: `tests/test_web_admin.py`, `tests/test_settings.py`, `tests/test_storage.py`

**Interfaces — Produces:**

```python
# core/settings.py
BOT = 0                                       # bütün sunucular için olan ayarların "sunucusu"; çaları olmaz
SETTINGS["log_days"]                          # varsayılan 14, 1–90; yalnızca BOT altında
# storage/recorder.py: keep_days artık Callable[[], int]
# storage/events.py
@dataclass(frozen=True, slots=True)
class Stored: id: int; event: Event
class Events:
    def __init__(self, db: Database, recorder: Recorder) -> None
    async def page(self, guild_id: int, *, min_level: str = "info", kinds: list[str] = [],
                   op: str | None = None, query: str = "", before: int | None = None,
                   limit: int = 100) -> list[Stored]        # en yeni önce; önce bekleyenleri yazdırır
    async def people(self, guild_id: int) -> list[tuple[int, str]]   # `plays`'te şarkı ekleyenler: kimlik > 0, son adıyla
```

- `GET /settings`: `{values, bounds, text_channels, people}`. Kanal ve kişi kimlikleri iki yönde de metindir; sunucu sayıya çevirir. `alert_user` seçenekleri `people` ile kayıtlı değerdir, panel ayrıca elle kimlik kabul eder: bot üye listesini göremiyor.
- `log_days` GET ve PATCH'te diğer ayarlarla birlikte durur, sunucu onu `BOT` altına yazar.
- `PATCH /settings`: çalar ayarları `set_setting`, diğerleri tek `set_settings` ile. Kanal ayarı önce `require_writable`'dan geçer (kart için `embeds=True`). Biri reddedilirse çalar dışındakilerin hiçbiri değişmez.
- `query` mesajda `fold` ile, düz karakter olarak arar. `op` verilince düzey süzgeci uygulanmaz: bir şarkının bütün adımları görünür. `limit` en çok 200.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_channel_ids_survive` | `2**60 + 1` kimlikli kanal PATCH + GET sonrası aynı metin, `Settings.get` tam sayı |
| `test_channel_without_permission_changes_nothing` | iki ayardan biri yazılamayan kanal → 400, ikisi de eski |
| `test_player_setting_reaches_the_player` | `{volume: 20}` → çalar 20, saklanır, `via="web"` |
| `test_log_days` | 3 yapılınca `prune()` 4 günlük olayı siler; 0 ve 91 reddedilir |
| `test_steps_of_one_song` | aynı `op`: ekleme, adres, başlama, bitiş, eskiden yeniye çevrilebilir biçimde tam |
| `test_paging_of_events` | aynı `ts`'li 250 olay `before` ile üç sayfada eksiksiz ve tekrarsız |
| `test_query_is_plain_text` | `%` ve `_` düz karakter; "sarki" → "ŞARKI" |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** → PASS. **Step 5: Commit** `feat: settings and logs over the API`.

### Task 7: Çerez yükleme

**Files:** Modify: `youtube/health.py`, `youtube/worker.py` (`has_login`), `web/api_admin.py`, `web/live.py`; Test: `tests/test_youtube_health.py`, `tests/test_web_admin.py`

**Interfaces — Produces:**

```python
# youtube/worker.py
has_login(cookies: str) -> bool               # yt-dlp yüklemeden: youtube.com için LOGIN_INFO ve LOGIN_COOKIES'ten biri
# youtube/health.py
Health.text -> str | None                     # şu anki sorunun panelde gösterilecek metni
Health.replace_cookies(text: str) -> Awaitable[str]      # sonuç metni; kabul edilmezse UserError
```

`replace_cookies`, sırayla:

1. `clean_cookies` boş ya da `has_login` yanlış → `UserError`, diske bir şey yazılmaz.
2. Yeni içerik `cookies.txt.part`'a (izin `0600`) yazılır, eskisi `cookies.txt.previous` olur, `os.replace` ile yerine geçer; `renew()` ve hemen bir deneme.
3. Sonuç `cookies` ise ve eskisi vardıysa eskisi geri konur, `renew()` yapılır, `UserError`: "🍪 Bu çerezleri YouTube geçersiz sayıyor, eskisini kullanmaya devam ediyorum." Eskisi zaten geçersizse yenisi kalır.
4. `bot_check`, `blocked` ya da sonuçsuz deneme (ağ) çerezin bozuk olduğunu göstermez: yenisi kalır, metin durumu söyler. `cookies.txt.previous` her durumda silinir; açılışta kalmış `.part` ve `.previous` da silinir.

Yüklemeler birbirini ve `run()`'ın dosya bakışı ile denemesini bekler. Geri alınan yükleme Discord'a haber göndermez, yalnızca yükleyen görür. `_look_at_the_file` bu dosyayı ikinci kez "yeni" sanmaz; Coolify'dan yükleme bugünkü gibi çalışır. Discord uyarı metinleri artık önce paneli söyler: "Panelde Ayarlar → YouTube çerezi bölümünden yeni `cookies.txt` yükle." Uç en çok 1 MB alır (fazlası 413).

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_bad_file_leaves_the_old_one` | boş, HTML, oturumsuz dosya → `UserError`; `cookies.txt` bayt bayt aynı, `renew` çağrılmaz |
| `test_refused_cookies_are_taken_back` | deneme `cookies` der → eski içerik geri, `.part` ve `.previous` yok |
| `test_working_cookies_are_used_at_once` | tek deneme, "çalışıyor" metni; sonraki iki bakışta yeni deneme yok; süren uyarı `youtube_recovered` ile kapanır |
| `test_interrupted_upload` | adım 2 ile 3 arasında iptal → sonraki açılışta geçerli tek bir `cookies.txt` var, artık dosya yok |
| `test_block_does_not_take_cookies_back` | deneme `blocked` ya da ağ hatası → yeni içerik kalır, metin söyler |
| `test_cookie_text_never_leaves` | gövdede `GIZLI123` → yanıt, log, olay ve veritabanında yok; hatalı istekte de |
| `test_too_large` | 1 MB + 1 → 413 |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** (`test_youtube_health test_web_admin test_worker_mapping`) → PASS. **Step 5: Commit** `feat: upload the YouTube cookies in the panel`.

### Task 8: Listeler, geçmiş, müzik klasörü

**Files:** Create: `web/api_library.py`; Modify: `core/playlists.py`, `storage/playlists.py`, `storage/library.py`; Test: `tests/test_web_library.py`, `tests/test_playlists.py`, `tests/test_library.py`

**Interfaces — Produces:**

```python
# core/playlists.py
Playlists.add_track(guild_id: int, name: str, track: Track, actor: Actor) -> str
Playlists.move(guild_id: int, name: str, key: str, before: str | None, actor: Actor) -> None
Playlists.rename(guild_id: int, name: str, new_name: str, actor: Actor) -> str
Playlists.remove_key(guild_id: int, name: str, key: str, actor: Actor) -> tuple[str, Track]
# storage/library.py
Library.names(query: str = "") -> Awaitable[list[str]]     # fold ile süzülmüş, sıralı; dosyalar açılmaz
```

Gövdeler: `create {name}`, `link` ve `import {name, url}`, `add {name, key}` ya da `{name, text}`, `remove {name, key}`, `move {name, key, before}`, `rename {name, new_name}`, `delete {name}`, `play {name}`.

Bir şarkı listede bir kez olabildiği için panel sıra numarası değil `key` kullanır: liste bu arada değişse de yanlış şarkı silinmez. `rename` yalnızca yazımı değişen adı ("pop" → "Pop") kabul eder. Bağlı liste taşınamaz ve düzenlenemez, adı değişebilir. `GET /playlists` YouTube'a sormaz; bağlı listenin şarkıları ancak açılınca gelir. Dosya listesinde yalnızca adlar vardır; `POST /queue` `{key: "file:<ad>"}` o an okur.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_names_with_special_characters` | `a/b%2F?#<b>🎵` adlı liste: oluştur, aç, çal, yeniden adlandır, sil |
| `test_order_of_a_list` | 500 şarkıda ilk ↔ son taşıma; `place` 1..500 kesintisiz; aynı anda iki taşıma kayıp vermez |
| `test_song_is_removed_by_key` | biri araya şarkı eklemişken silme → doğru şarkı; listede yoksa `UserError` |
| `test_rename` | dolu ada 400; "pop" → "Pop" olur; bağlı listede çalışır |
| `test_play_from_the_panel` | bot tek dolu kanala girer, `missing` ve `cut` yanıtta |
| `test_history_page` | `/history`'deki sayfalamayla aynı; şarkılar `Catalog`'a girer ve `POST /queue` ile eklenir |
| `test_names_do_not_open_files` | 300 dosyada FFmpeg çağrılmaz |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** → PASS. **Step 5: Commit** `feat: playlists, history and own files over the API`.

### Task 9: YT Music'te gezinme

**Files:** Modify: `youtube/worker.py`, `youtube/client.py`, `web/api_library.py`; Test: `tests/test_worker_mapping.py`, `tests/test_youtube_client.py`, `tests/test_web_library.py`

**Interfaces — Produces:**

```python
# youtube/client.py
@dataclass(frozen=True, slots=True)
class Card: kind: str; ref: str; title: str; subtitle: str; thumbnail: str; track: Track | None
#   kind: "song" (track dolu), "album" (ref MPRE…), "playlist"
@dataclass(frozen=True, slots=True)
class Section: title: str; cards: list[Card]
YouTube.home() -> list[Section]
YouTube.find(query: str, kind: str, limit: int = 20) -> list[Card]     # kind: "songs" | "albums" | "playlists"
```

Eşleme kuralları v1'in `ytm.py`'sinden (`git show origin/master:ytm.py`): `videoId` → şarkı, `MPRE…` → albüm, `playlistId` → liste; sanatçı kartları ve çalınamayanlar atlanır. Bu iki işin yt-dlp yedeği yoktur, hata `YouTubeError` olur. Önbellek `api_library.py`'dedir: ana sayfa 1 saat, arama 10 dakika ve en çok 50 sorgu; hata saklanmaz, aynı anda gelen aynı soru tek iştir. `explore/collection` bugünkü `collection()`'ı kullanır; şarkılar `Catalog`'a girer.

- [ ] **Step 1: Testleri yaz:** `test_cards_of_the_home_page` (kaydedilmiş küçük bir örnek yanıt: dört tür kart), `test_unknown_cards_are_left_out`, `test_home_is_asked_once_an_hour`, `test_failure_is_not_kept`, `test_same_question_at_the_same_time`, `test_song_from_a_search_can_be_queued`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** → PASS. **Step 5: Commit** `feat: browse YouTube Music over the API`.

### Task 10: Token'sız deneme sunucusu

**Files:** Create: `tools/panel_demo.py`; Test: elle

Gerçek `serve()`, `Commands`, `Player`, veritabanı (geçici klasör) ve `tests/fakes.py`'deki sahte ses, YouTube ve Discord ile `127.0.0.1:8080`. Yalnızca bu adresi dinler; ağa çıkmaz. Klavyeden ya da `--scene` ile sahneler: `playing`, `empty`, `long` (500 şarkı, çok uzun ve HTML içeren başlıklar), `trouble` (çerez uyarısı, Discord kopuk, art arda hata).

- [ ] **Step 1: Uygula.** **Step 2:** her sahnede `curl` ile bootstrap ve bir komut; WebSocket'ten ilk iletiler → beklenen türler. **Step 3: Commit** `test: a web server without Discord for the panel`.

---

## Bölüm B: Panel

Her görevin sonunda: `npm run check`, `npm test`, `npm run build` temiz; yöneten oturum paneli `panel_demo` ile tarayıcıda 1280 px ve 375 px genişlikte açar, konsolda hata olmadığını görür.

### Task 11: Panelin iskeleti, çalar çubuğu, kuyruk

**Files:** Create: `panel/{package.json,package-lock.json,vite.config.ts,svelte.config.js,tsconfig.json,index.html}`, `panel/src/{main.ts,App.svelte,theme.css}`, `panel/src/lib/{api,live.svelte,clock,markup,route.svelte,types}.ts`, `panel/src/parts/{PlayerBar,Queue,Nav,Alerts,Toasts}.svelte`; Test: `panel/src/lib/*.test.ts`; Modify: `Dockerfile`, `.dockerignore`, `.gitignore`, `.github/workflows/build.yml`, `eca_bot/selfcheck.py`

**Interfaces — Produces:**

```ts
// lib/api.ts
get<T>(path: string): Promise<T>; send<T>(path: string, body?: object, method?: string): Promise<T>
class ApiError extends Error {}            // message: sunucunun Türkçe metni
class SessionExpired extends Error {}      // yalnızca yönlendirme (Cloudflare Access) ya da JSON olmayan 401/403
//   fetch `redirect: "manual"` ile yapılır: Access başka adrese yönlendirir, izlenirse ağ hatası gibi görünür
//   JSON olmayan diğer yanıtlar (Traefik'in 404/502 sayfası): ApiError("Bota ulaşılamıyor…"), yeniden denenir
// lib/live.svelte.ts
live: { status: "connecting" | "open" | "lost" | "expired"; outdated: boolean; player; queue; jobs; health; voice; events }
//   yeniden bağlanma 1, 2, 5, 10 sn; her kopmada bootstrap denenir, oturum dolmuşsa status "expired"
// lib/clock.ts
positionAt(player: PlayerView, receivedAt: number, now: number): number    // yalnızca "playing" iken ilerler, rate ile
startTimes(player: PlayerView, queue: Item[], receivedAt: number, now: number): (number | null)[]   // kuralları görünüm belgesinde
// lib/markup.ts
pieces(text: string): { text: string; bold: boolean; code: boolean }[]     // bot metinlerindeki ** ` ve \* 
```

Yerleşim tasarım Bölüm 9'daki, görünüm `docs/superpowers/specs/2026-12-27-panel-gorsel.md`'deki gibidir (yazı tipi `@fontsource-variable/instrument-sans`, panelin içinde). Çubukta: önceki, oynat/duraklat, geç, durdur, döngü, autoplay, ses, konum. Kuyruk başlığında: karıştır, temizle (onaylı). Sunucu yoksa sayfa yerinde "Discord'a bağlanılamadı" durur. Sayfa adresi `#/logs` biçimindedir. Ses, geçiş ve konum kaydırıcıları sürüklerken yerel değeri gösterir, bırakınca **bir** istek yollar. Kuyrukta fare, dokunma ve klavyeyle taşıma vardır (`↑ ↓` düğmeleri menüde). 500 şarkı takılmadan kayar.

- [ ] **Step 1: Testleri yaz** (Vitest)

| Test | Beklenen |
|---|---|
| `clock: advances only while playing` | `rate` 1,25 ile 4 sn → 5; duraklatılmış ve hazırlanıyorken sabit; süreyi aşmaz |
| `clock: start times of the queue` | kalan 60 sn, `rate` 1, süreler 100 ve 200 → +60, +160 sn; `rate` 1,25 ve `crossfade` 5 hesaba girer; duraklatılmış ya da tek şarkı döngüsünde hepsi `null`; süresi bilinmeyenden sonrakiler `null` |
| `live: replaces state and keeps 500 events` | iletiler sırayla işlenir, olaylar 500'de kalır |
| `live: a login page means expired` | bootstrap yönlendirme verir → `expired`, yeniden deneme durur |
| `live: a redeploy is no expired session` | 502 HTML, ardından JSON → `lost`, sonra `open` |
| `live: another build is outdated` | ikinci `hello` farklı `build` → `outdated` |
| `api: errors carry the text of the server` | 400 → `ApiError("…")`; ağ hatası → "Bota ulaşılamıyor…" |
| `markup: strangers stay text` | `<img onerror=…>` ve `\*` düz metin; `**a**` kalın |

- [ ] **Step 2: Run** `npm test` → FAIL. **Step 3: Uygula.** Vite geliştirme sunucusu `/api`'yi `127.0.0.1:8080`'e yönlendirir ve `Origin`'i ona uyarlar.
- [ ] **Step 4: İmaj ve CI.** Dockerfile'a Node 26'lı `panel` aşaması: `npm ci`, `npm run build`, çıktı `eca_bot/web/static/`'e, paket kurulmadan önce. Node son imaja girmez. CI'da `panel` işi (`npm ci`, `check`, `test`, `build`), `image` ikisini de bekler. `selfcheck`'e `panel` satırı: `index.html` ve içinde geçen bütün `/assets/` dosyaları pakettedir.
- [ ] **Step 5: Run** → PASS. **Step 6: Commit** `feat: the panel with player bar and queue`.
- [ ] **Step 7 (kullanıcı onayıyla): Ara dağıtım.** Yeşil CI, Coolify'da yeniden dağıtım; kullanıcı paneli bilgisayarda ve telefonda açar. Bakılacaklar: canlı bağlantı Cloudflare ve VPN üzerinden kuruluyor mu, `Origin`/`Host` eşleşiyor mu, ad doğru mu. Tutmazsa sonraki görevlerden önce düzeltilir.

### Task 12: Çal, arama, Keşfet

**Files:** Create: `panel/src/pages/{Play,Explore,Collection}.svelte`, `panel/src/parts/{SearchBox,TrackRow,CardGrid,VoicePicker,Menu}.svelte`, `panel/src/lib/input.ts`; Test: `panel/src/lib/input.test.ts`

`lib/input.ts`: `kindOf(text): "song-link" | "list-link" | "text"`, sunucudaki `links.parse` ile aynı örneklerle test edilir (`youtu.be/…`, `watch?v=…&list=…` tek şarkıdır, `playlist?list=…`, `browse/MPRE…`, düz metin).

Tek arama kutusu her sayfada üsttedir: şarkı linki eklenir; liste linki şarkılarını ve **Kuyruğa ekle / Bağla / Kayıtlı listeye aktar** seçeneklerini gösterir; metin Keşfet'te şarkı, albüm, liste sekmeleriyle aranır, aynı adlı kendi dosyan varsa en üstte çıkar. Şarkı satırının menüsü: kuyruğa ekle, listeye ekle; çalan ve bekleyen şarkıda ayrıca MP3 kaydet. Çal sayfası: büyük kapak, sanatçı, konum, filtre, geçiş, ses eşitleme, ses kanalı seçici ve ayrıl düğmesi. Ekleme sonrası bot kanalda değilse seçici öne çıkar.

- [ ] **Step 1: Testi yaz, Step 2: FAIL, Step 3: Uygula, Step 4: PASS.**
- [ ] **Step 5: Tarayıcıda (demo):** `empty` sahnesinde ilk açılış ne yapılacağını söyler; `long` sahnesinde taşma yok; Keşfet kapalıyken `/explore` isteği gitmez. **Step 6: Commit** `feat: search, explore and the page of the current song`.

### Task 13: Listeler ve geçmiş

**Files:** Create: `panel/src/pages/{Playlists,Playlist,History}.svelte`, `panel/src/parts/{SortableList,Confirm}.svelte`

Listeler: oluştur, bağla, aktar, yeniden adlandır, sil (onaylı), çal; kayıtlı listede sürükleyerek sıralama ve şarkı ekleme/çıkarma; bağlı listede kaynak linki ve "düzenlenebilir kopya" (aynı linkle `import`, yeni adla). Altında müzik klasörü (aramalı). Geçmiş: arama, sayfalar, tek tıkla yeniden ekleme. `Queue` ve listeler aynı `SortableList`'i kullanır. Başkası listeyi değiştirince (`changed`) açık sayfa sürüklemeyi bozmadan yenilenir.

- [ ] **Step 1: Uygula. Step 2: Tarayıcıda (demo):** `a/b%2F?#<b>🎵` adlı liste açılır, çalınır, silinir; iki sekmede aynı liste değiştirilince ikisi de doğru. **Step 3: Commit** `feat: playlists, own files and history in the panel`.

### Task 14: Şu an yapılan, uyarılar, loglar

**Files:** Create: `panel/src/pages/Logs.svelte`, `panel/src/parts/{Jobs,LogRow,SongSteps}.svelte`, `panel/src/lib/log.ts`; Modify: `Alerts.svelte`; Test: `panel/src/lib/log.test.ts`

**Interfaces — Produces:** `merge(stored: Stored[], live: LiveEvent[]): Entry[]` (`ts` + `kind` + `message` aynıysa tek kayıt, en yeni önce).

- **Şu an yapılan** kuyruğun altında, telefonda çalar çubuğundan açılır: süren işler ve geçen süre, kaydedilen MP3'ler, son hata ve saati.
- **Uyarı şeridi** her sayfada, sorun bitene kadar kalır, kapatılamaz: YouTube sorunu (ne zamandır, "Çerez yükle" düğmesi), Discord'a bağlı değil, panel bağlantısı koptu, oturum doldu, yeni sürüm var.
- **Loglar:** düzey, tür ve metin süzgeci; canlı akış, yukarı kaydırınca durur ve "N yeni" yazar; daha eskiler kaydırınca gelir. Şarkılı satıra tıklayınca o şarkının bütün adımları saatleriyle bir arada açılır.

- [ ] **Step 1: Testi yaz** (`merge`: tekrar yok, sıra doğru, süzgece uymayan canlı olay girmez). **Step 2: FAIL. Step 3: Uygula. Step 4: PASS.**
- [ ] **Step 5: Tarayıcıda (demo):** `trouble` sahnesinde şerit ve son hata; demo sunucusu kapatılıp açılınca panel kendiliğinden döner. **Step 6: Commit** `feat: logs, running jobs and alerts in the panel`.

### Task 15: Ayarlar ve çerez

**Files:** Create: `panel/src/pages/Settings.svelte`, `panel/src/parts/{CookieUpload,SettingField}.svelte`

Bölümler: Çalma, Kanal, Uyarılar, YouTube çerezi, Bakım (log saklama süresi, saat dilimi, sürüm). Her ayar değişince kaydedilir ve satırında "kaydedildi" ya da sunucunun hata metni görünür; hata olursa eski değer geri gelir. Kanal listesinde yazılamayan kanallar nedeniyle birlikte pasiftir. Çerez: dosya seçme ya da bırakma, yüklenirken "deneniyor", sonuç metni, son değişme zamanı; içerik hiçbir yerde gösterilmez ve tarayıcıda saklanmaz. Başkasının değiştirdiği ayar açık sayfaya yansır.

- [ ] **Step 1: Uygula. Step 2: Tarayıcıda (demo):** reddedilen ayar eski değerine döner; geçersiz çerez dosyasının hata metni görünür. **Step 3: Commit** `feat: settings and cookie upload in the panel`.

### Task 16: Telefon, erişilebilirlik, bütünün denenmesi

**Files:** Modify: gereken panel dosyaları

- [ ] **Step 1:** 320, 375, 768 ve 1280 px: yatay kaydırma yok, kenar sütunları açılır panel, dokunma alanı en az 44 px. Koyu ve açık tema.
- [ ] **Step 2:** Yalnızca klavyeyle: şarkı ara, ekle, kuyrukta taşı, duraklat, ayar değiştir. Odak görünür, simge düğmelerinin adı var, `prefers-reduced-motion`'a uyulur, metin karşıtlığı en az 4,5:1.
- [ ] **Step 3:** Dört demo sahnesinde konsol temiz; açık panel 10 dakika boyunca `playing` sahnesinde bellek ve istek sayısı artmaz. Derlenmiş JS gzip boyutu 100 KB altı.
- [ ] **Step 4: Commit** `fix: small screens, keyboard and contrast in the panel`.

### Task 17: Belgeler ve gerçek ortamda kabul

**Files:** Modify: `README.md` (panel, Cloudflare Access gereği, çerezin panelden yüklenmesi, `/health`'in anlamı); Create: `docs/asama-3-sonuclari.md`

- [ ] **Step 1:** README; yeşil CI. Commit.
- [ ] **Step 2 (kullanıcı onayıyla): Push ve dağıtım.** Log okunur, uyarı yok.
- [ ] **Step 3 (kullanıcıyla): Gerçek panelde dene.** Her satır `docs/asama-3-sonuclari.md`'ye yazılır:

| Deneme | Beklenen |
|---|---|
| Panelden link, liste linki ve adla ekle | çalar; ekleyen adı doğru; Discord kartı aynı durumu gösterir |
| Discord'dan `/volume`, `/skip` | panel 1 sn içinde değişir |
| Kuyruğu sürükle, iki kişi aynı anda | sıra ikisinde de aynı |
| Şarkı çalarken yeniden dağıt | panel kendiliğinden döner, şarkı sürer |
| Oturumsuz bir `cookies.txt` yükle, sonra geçerlisini | ilki reddedilir ve eskisi kalır; ikincisi "çalışıyor" der |
| Çalınamayan bir link ekle | nedeni kartta, son hatada ve o şarkının log adımlarında |
| Telefonda kullan | bütün sayfalar açılır, çalar çubuğu erişilebilir |
| Cloudflare oturumunu kapat | "Oturum doldu" görünür |

- [ ] **Step 4: Ölçüm** (komut önce kullanıcıya gösterilir): boşta ve çalarken bellek ile işlemci, panel açık ve kapalı. Boşta 120 MB aşılırsa nedeni bulunmadan aşama kapanmaz.
- [ ] **Step 5:** Bir akşam sorunsuz kullanım. v1 panelindeki her özellik v2'de var (giriş ekranı tasarımda çıkarıldı). Kullanıcı isterse v1 uygulaması Coolify'da kaldırılır; bunu kendisi yapar ya da ayrıca onaylar.
