# ECA-BOT v2 Aşama 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bot yeniden başlayınca kaldığı yerden devam etsin, ayarları unutmasın, YouTube sorununu kendisi haber versin ve v1'in Discord'daki bütün özelliklerine sahip olsun.

**Architecture:** Süreç yapısı değişmez. Kalıcı her şey `storage/` altındaki küçük depo sınıflarından geçer; kurallar `core/`'da, Discord'a özgü olan yalnızca `discord_ui/`'dadır. Çalar ayarları ve veritabanını tanımaz: ayarı komut katmanı uygular ve kaydeder, kuyruğu `Keeper` olayları dinleyerek saklar. Yerel dosyalar, `Resolver` arayüzünün arkasında YouTube'un yanına eklenir.

**Tech Stack:** Aşama 1 ile aynı. Yeni çalışma zamanı bağımlılığı yok; geliştirmeye yalnızca Windows için `tzdata` eklenir.

**Spec:** `docs/superpowers/specs/2026-12-26-eca-bot-v2-design.md` (Bölüm 5 "Yeniden başlatma", 6, 7, 8, 10). Aşama 1'de alınan kararlar: `docs/asama-1-kararlar.md`.

## Global Constraints

- `requires-python = ">=3.14"`. Yeni çalışma zamanı bağımlılığı eklenmez.
- `eca_bot/player/`, `eca_bot/core/` ve `eca_bot/storage/` altında `import disnake` yasak.
- Kullanıcıya görünen metinler Türkçe ve v1 tonunda (emoji ile başlar). Kod, olay ve ayar adları İngilizce.
- Token, cookie ve imzalı ses adresleri loga ve veritabanına yazılmaz. `QueueItem.stream` hiçbir zaman saklanmaz.
- Cookie dosyası `DATA_DIR/cookies.txt`'tir; bot onu değiştirmez, içeriğini göstermez.
- Zorunlu ortam değişkeni yalnızca `DISCORD_TOKEN`. Yeni ortam değişkeni eklenmez, ayarlar veritabanındadır.
- Eski geçiş (`MIGRATIONS[0]`) değiştirilmez; Aşama 2'nin bütün tabloları tek yeni geçiştedir.
- Yeniden başlatma: konum 15 saniyede bir yazılır, 30 dakika içinde dönülürse ve kanalda biri varsa devam edilir.
- Bir listeden en fazla 500 şarkı alınır.
- Uyarı mesajı aynı sorun için günde en fazla bir kez.
- YouTube'a otomatik istek azdır: sorun yokken günde bir deneme. Testler gerçek YouTube'a çıkmaz; `tools/playcheck.py` görev başına değil, yalnızca Görev 7 ve 15'te birer kez çalıştırılır.
- Kaynak hedefleri: boşta 120 MB altı, çalarken bir çekirdeğin %10'undan az.
- Commit mesajları oturumdaki attribution satırıyla biter. Push ve dağıtım yalnızca kullanıcı onayıyla. `ONBOARDING.md` kullanıcının dosyasıdır, commit'e girmez.

## Review Focus

1. Bot kapalıyken herkes kanaldan çıktı → bot dönünce boş kanala girmez; kuyruk durur, sonradan `/join` kaldığı yerden sürdürür. (Görev 6)
2. Discord bağlantısı yenilenirken biri `/leave` yazdı ya da botu kanaldan attı → bot kendiliğinden geri gelmez. (Görev 6)
3. Ayarlı kanal silindi ya da bota kapatıldı → uyarı ve kart sessizce kaybolmaz, son komutun yazıldığı kanala gider, neden loga düşer. (Görev 4)
4. Liste veya dosya adında `İ/ı`, markdown, tırnak ya da `../` var → doğru liste bulunur, mesaj bozulmaz, müzik klasörünün dışına çıkılmaz. (Görev 10, 12)
5. Çerez dosyası yarım yüklendi ya da boş → çalışan işçi bozulmaz, dosya tamamlanınca yeniden denenir. (Görev 8)

## Bu planda verilen kararlar

Tasarımda açık kalanlar. Kullanıcı planı okurken değiştirebilir.

| Karar | Neden |
|---|---|
| `/leave`, atılma ve kopmadan sonra şarkı baştan değil kaldığı yerden sürer | Yeniden başlatmadaki kuralın aynısı; tek kural olur |
| Duraklatılmışken kapanan bot kanala dönmez, kuyruk ve konum durur | Sessiz bot kanalda beklemesin |
| `/volume`, `/filter`, `/loop`, `/crossfade`, `/autoplay` ile seçilen değer kalıcıdır | Tasarım Bölüm 8 hepsini "ayar" sayıyor |
| Uyarı kanalı seçilmemişse uyarı, son komutun yazıldığı kanala gider | Kullanıcı bu uyarıyı özellikle istedi; seçim unutulduğu için kaybolmamalı |
| Yeni `cookies.txt` en geç 2 dakikada kendiliğinden kullanılır, yeniden başlatma gerekmez | Panel gelene kadar dosya Coolify'dan yükleniyor |
| Düz metin yazılınca önce aynı adlı yerel dosya, yoksa YouTube araması | v1 önce dosyaya bakıyordu |
| Kaydedilen MP3, 2 saatten uzun olamaz ve diskte 1 GB boş yer bırakır | Sunucu diski dolmasın |
| `/stats` bu aşamada, haftalık/aylık özet Aşama 4'te | Tasarımın aşama tablosu böyle ayırıyor |

**Aşama 4'e bırakılanlar:** özetler ve onların ayarları, favoriler, autoplay engeli, sözler, `/play` önerileri.

**Aşama 3'e bırakılanlar** (yalnızca panelden anlamlı): log saklama süresi ve proxy ayarı, cookie'yi panelden yükleme, YT Music göz atma, yerel kütüphanede gezinme, kayıtlı listeyi sürükleyerek sıralama.

## Dosya yapısı

| Dosya | Sorumluluk |
|---|---|
| `eca_bot/player/connection.py` (yeni) | `player.py`'den çıkan: çıkışa bağlanma, başlatma, bırakma |
| `eca_bot/player/loads.py` (yeni) | `player.py`'den çıkan: ses yükleme görevleri |
| `eca_bot/storage/schema.py` (yeni) | Geçişler (`db.py`'den taşınır) |
| `eca_bot/storage/settings.py`, `queues.py`, `playlists.py`, `history.py`, `stats.py`, `meta.py` (yeni) | Birer tablo grubunun sorguları |
| `eca_bot/storage/library.py` (yeni) | `DATA_DIR/music`: dosya bulma, bilgi okuma, MP3 kaydetme |
| `eca_bot/storage/v1_import.py` (yeni) | v1 verisini bir kez aktarma |
| `eca_bot/core/settings.py` (yeni) | Ayar tanımları, denetim, bellekteki değerler |
| `eca_bot/core/keeper.py` (yeni) | Kuyruğu ve konumu saklama, geri yükleme |
| `eca_bot/core/playlists.py` (yeni) | Liste kuralları |
| `eca_bot/core/sources.py` (yeni) | `Resolver`: yerel dosya ya da YouTube |
| `eca_bot/youtube/health.py` (yeni) | Cookie ve erişim denetimi |
| `eca_bot/discord_ui/returning.py`, `idle.py`, `presence.py` (yeni) | Kanala dönme, boş kanaldan ayrılma, bot durumu |
| `eca_bot/discord_ui/settings_cog.py`, `library_cog.py` (yeni) | `/settings`; `/playlist`, `/history`, `/stats` |
| `core/commands.py`, `main.py`, `discord_ui/cog.py`, `notices.py`, `card_manager.py`, `pages.py`, `pickers.py`, `channels.py`, `storage/db.py`, `recorder.py` | Değişir |

---

## Bölüm A: Unutmayan bot

### Task 1: `player.py`'yi böl

**Files:** Create: `eca_bot/player/connection.py`, `eca_bot/player/loads.py`; Modify: `eca_bot/player/player.py`, `tests/test_player*.py` (yalnızca özel alan adları)

**Interfaces — Produces:** `Player`'ın açık yüzü aynen kalır. İçeride:

```python
# connection.py
class Connection:                                   # çaların bağlı olduğu Output, en fazla bir tane
    output: Output | None; started: bool
    def __init__(self, mixer: Mixer) -> None
    def replace(self, output: Output) -> Output | None        # eskisini döndürür, kapatmaz
    def start(self, *, paused: bool) -> None                  # ses ve bağlantı varsa; hata olduğu gibi çıkar
    def pause(self) -> None; def resume(self) -> None; def stop(self) -> None
    def drop(self) -> Output | None
    def close_later(self, output: Output) -> None; @staticmethod async def close(output: Output) -> None

# loads.py
class Loads:
    current: Load | None; next: Load | None         # bugünkü _loader ve _next
    def __init__(self, resolver: Resolver, make_deck: Callable[..., Deck], events: LoadEvents) -> None
    def start(self, item: QueueItem, start: float) -> None; def begin(self, load: Load) -> None
    def cancel_current(self) -> None; def claim_next(self, item: QueueItem | None) -> Load | None
    def discard(self, load: Load) -> None
class LoadEvents(Protocol):                         # Player karşılar
    def sound(self) -> tuple[str | None, bool]                # filtre, eşitleme
    def store_stream(self, item: QueueItem, stream: Stream) -> None
    def loaded(self, load: Load, deck: Deck) -> None; def load_failed(self, load: Load, error: Exception) -> None
```

Durum kararları (`_switch`, `_advance`, `_recover`, `_fail`, autoplay) `Player`'da kalır. `VOICE_LOST` duyurusunu ve `UserError`'u yine `Player` üretir.

- [ ] **Step 1:** `uv run pytest -q` → hepsi geçer; sayıyı not et.
- [ ] **Step 2:** `Connection`'ı çıkar, testleri çalıştır → PASS. Commit `refactor: give the player's output a class of its own`.
- [ ] **Step 3:** `Loads`'u çıkar, testleri çalıştır → PASS. Testlerde yalnızca `player._loader`, `_next`, `_output`, `_make_deck`, `_resolver` erişimleri değişebilir; hiçbir beklenti (assert) değişmez, test sayısı aynı kalır.
- [ ] **Step 4:** `player.py` 650 satırın altındadır. Commit `refactor: move loading audio out of the player`.

### Task 2: Şema, depolar, dayanıklı loglar

**Files:** Create: `eca_bot/storage/schema.py`, `eca_bot/storage/meta.py`, `eca_bot/core/texts.py` içine `fold`; Modify: `eca_bot/storage/db.py`, `eca_bot/storage/recorder.py`; Test: `tests/test_storage.py`

**Interfaces — Produces:**

```python
# core/texts.py
fold(text: str) -> str      # arama ve ad karşılaştırma: "ŞARKI", "şarkı", "sarki" aynı olur
# storage/db.py: her bağlantıda SQL işlevi fold(text) tanımlıdır
# storage/meta.py
class Meta: async def get(self, key: str) -> str | None; async def set(self, key: str, value: str) -> None
# storage/recorder.py: listeler, kuyruk ve aktarım da kullanır
upsert_track(connection: sqlite3.Connection, track: Track) -> None
```

Tek yeni geçiş (`schema.MIGRATIONS[1]`):

| Tablo | Sütunlar |
|---|---|
| `meta` | `key` PK, `value` |
| `settings` | `guild_id`, `key`, `value` (JSON); PK (`guild_id`, `key`) |
| `player_state` | `guild_id` PK, `channel_id` null, `active`, `saved_at` |
| `queue_items` | `guild_id`, `place`, `item_id`, `track_key` → `tracks`, `requester_id`, `requester_name`, `autoplay`, `position` REAL; PK (`guild_id`, `place`) |
| `playlists` | `id` PK, `guild_id`, `name`, `folded`, `kind` (`saved`/`linked`), `ref` null, `created_at`; UNIQUE (`guild_id`, `folded`) |
| `playlist_items` | `playlist_id` → `playlists` ON DELETE CASCADE, `place`, `track_key` → `tracks`; PK (`playlist_id`, `place`) |

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_phase_1_database_is_upgraded` | Aşama 1 şemasıyla, içinde bir `plays` satırı olan dosya açılır; satır durur, yeni tablolar vardır |
| `test_old_file_is_kept_before_an_upgrade` | yanında `eca.db.before-2` vardır ve eski şemayla açılır; yeni kurulan veritabanında bu dosya oluşmaz |
| `test_fold` | `fold("ŞARKI") == fold("şarkı") == fold("sarki")`; `fold("İstanbul") == fold("istanbul")` |
| `test_one_bad_event_does_not_block_the_others` | `guild_id=2**70` olan olay düşer ve loglanır, aynı topluluktaki diğer ikisi yazılır |
| `test_full_disk_keeps_all_events` | `sqlite3.OperationalError` → hiçbiri düşmez, sonraki yazmada hepsi yazılır |
| `test_storage_does_not_import_disnake` | `tests/test_core_basics.py`'deki denetim `storage/`'ı da kapsar |
| `test_secrets_are_removed_by_name` | `data={"cookies": "a", "token": "b", "headers": {...}, "title": "c"}` → ilk üçü `"..."`, `title` durur |

- [ ] **Step 2: Run** `uv run pytest tests/test_storage.py -q` → FAIL.
- [ ] **Step 3: Uygula.** Yedek `VACUUM INTO` ile, geçişten önce alınır; aynı adda yedek varsa üstüne yazılmaz. Olaylar tek tek eklenir: `sqlite3.OperationalError` bütün topluluğu geri alır, bağlama hataları (`OverflowError`, `sqlite3.ProgrammingError`, `sqlite3.IntegrityError`, `sqlite3.DataError`) yalnızca o satırı düşürür. Ada göre ayıklanan alanlar: `cookie(s)`, `authorization`, `token`, `password`, `secret`, `signature`, `headers`.
- [ ] **Step 4: Run** → PASS. **Step 5: Commit** `feat: add the tables of phase 2 and keep one bad event from blocking the log`.

### Task 3: Ayarlar

**Files:** Create: `eca_bot/core/settings.py`, `eca_bot/storage/settings.py`; Modify: `eca_bot/core/commands.py`, `eca_bot/player/player.py`, `eca_bot/main.py`; Test: `tests/test_settings.py`, `tests/test_commands.py`

**Interfaces:**
- Consumes: `settings` tablosu.
- Produces:

```python
# storage/settings.py
class SettingsStore: async def load(self) -> dict[int, dict[str, Any]]
                     async def save(self, guild_id: int, key: str, value: Any) -> None
# core/settings.py
class Settings:
    def __init__(self, store: SettingsStore, bus: EventBus) -> None
    async def load(self) -> None                    # açılışta bir kez, sonra okuma bellektendir
    def get(self, guild_id: int, key: str) -> Any   # kayıt yoksa varsayılan
    async def set(self, guild_id: int, key: str, value: Any) -> None   # geçersizse UserError
# core/commands.py
Commands(youtube, bus, make_player, settings)
Commands.set_setting(guild_id: int, key: str, value: Any, actor: Actor) -> None
# player.py
Player.set_normalize(on: bool) -> None              # sıradaki şarkıdan itibaren
```

| Anahtar | Tür ve sınır | Varsayılan |
|---|---|---|
| `volume` | 0–100 | 50 |
| `crossfade` | 0–12 sn | 6 |
| `normalize` | açık/kapalı | açık |
| `autoplay` | açık/kapalı | kapalı |
| `loop` | `LOOP_MODES` | `off` |
| `filter` | `FILTERS` ya da boş | boş |
| `leave_after` | 0–120 dk, 0 = hiç ayrılma | 5 |
| `leave_channel`, `card_channel`, `alert_channel` | kanal kimliği ya da boş | boş |
| `leave_message` | en çok 500 karakter | v1'deki metin, `{channel}` ve `{minutes}` ile |
| `alert_user` | kullanıcı kimliği ya da boş | boş |
| `timezone` | `zoneinfo` adı | `Europe/Istanbul` |

Kurallar: Çalmayla ilgili altı anahtarın tek yolu `Commands.do()`'dur; eylem başarılı olunca değer kaydedilir, başarısızsa kaydedilmez. `set_setting` bu anahtarlarda ilgili eylemi çağırır (`normalize` için yeni eylem). Yeni oluşan `Player` değerlerini ayarlardan alır. Başarılı her değişiklik `setting_changed` olayı gönderir (`key`, `value`, kişi).

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_volume_survives_a_restart` | `do("volume", level=30)`; aynı dosyayla yeni `Settings` + `Commands` → yeni oyuncunun `volume == 30`, mikserinki `0.3` |
| `test_all_playback_settings_reach_a_new_player` | altısı da kayıtlıyken yeni `Player` altısını da taşır |
| `test_failed_filter_is_not_saved` | filtre yüklenemez → `UserError`, `get("filter")` eski değer |
| `test_guilds_have_their_own_settings` | sunucu 5'teki değişiklik 6'yı etkilemez |
| `test_invalid_values_are_refused` | `volume=101`, `loop="x"`, `timezone="Mars/Base"`, `leave_after=-1`, bilinmeyen anahtar → `UserError`, kayıt değişmez |
| `test_unreadable_stored_value_becomes_the_default` | tabloda bozuk JSON ve `volume=900` → varsayılan, bir uyarı logu, açılış sürer |
| `test_failed_write_is_told` | depo hata verir → `UserError`; bellekteki değer eski kalır |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula.** `pyproject.toml` geliştirme grubuna `tzdata; sys_platform == 'win32'`; `selfcheck`'e `Europe/Istanbul`'u açan `timezone` denetimi.
- [ ] **Step 4: Run** → PASS. **Step 5: Commit** `feat: keep settings in the database`.

### Task 4: `/settings`, kart kanalı, uyarıların yeri

**Files:** Create: `eca_bot/discord_ui/settings_cog.py`; Modify: `eca_bot/discord_ui/card_manager.py`, `notices.py`, `channels.py`, `pages.py`, `main.py`; Test: `tests/test_settings_cog.py`, `tests/test_card.py`, `tests/test_cog.py`

**Interfaces:**
- Consumes: `Settings.get`, `Commands.set_setting`.
- Produces:

```python
# channels.py
text_channel(guild: disnake.Guild, channel_id: int | None) -> disnake.abc.Messageable | None   # yok ya da yazılamıyorsa None ve log
# notices.py
Notices.post(guild_id: int, text: str, *, setting: str | None = None, mention: int | None = None) -> None
#   sıra: ayardaki kanal, son komutun kanalı; ikisi de yoksa "notice_not_sent" uyarı olayı
```

`/settings`, `default_member_permissions(manage_guild=True)` ister. Alt komutlar: `show` (bütün ayarlar), `normalize state`, `leave [minutes] [channel] [message]`, `card [channel]`, `alerts [channel] [user]`, `timezone name`. Kanal seçeneği boş bırakılınca ayar silinir ve yanıt o an ne olacağını söyler ("Kart, son komutun yazıldığı kanalda görünecek"). `leave`'de verilmeyen alan değişmez. Yanıtlar yalnızca yazana görünür.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_settings_need_manage_guild` | komutun `default_member_permissions` değeri `manage_guild` |
| `test_show_lists_every_setting` | `Settings` tanımlarındaki her anahtar için bir satır |
| `test_card_goes_to_its_channel` | `card_channel` ayarlı, komut başka kanalda → kart ayarlı kanalda |
| `test_deleted_card_channel_falls_back` | kanal yok ya da `send_messages` izni yok → kart komutun kanalında, bir uyarı logu |
| `test_notice_falls_back_to_the_last_channel` | `alert_channel` silinmiş → mesaj son komutun kanalında |
| `test_notice_without_any_channel_is_logged` | `notice_not_sent` olayı, istisna yok |
| `test_only_the_chosen_user_is_mentioned` | `allowed_mentions` yalnızca `alert_user`'ı içerir |
| `test_leave_message_cannot_ping` | `@everyone` içeren mesaj `NO_MENTIONS` ile gider |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula.** `help_embed` alt komutları da listeler ve 4096 karakteri aşmaz (testi `tests/test_cog.py`'de). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: add /settings and a channel for the card`.

### Task 5: Kuyruğu sakla ve geri yükle

**Files:** Create: `eca_bot/core/keeper.py`, `eca_bot/storage/queues.py`; Modify: `eca_bot/model.py`, `eca_bot/player/player.py`, `eca_bot/main.py`; Test: `tests/test_keeper.py`, `tests/test_player_recovery.py`, `tests/test_startup.py`

**Interfaces:**
- Consumes: `player_state`, `queue_items`, `upsert_track`.
- Produces:

```python
# model.py
QueueItem.resume_at: float = 0.0        # nereden başlayacağı; şarkı sırasını alınca sıfırlanır
# player.py
@dataclass(frozen=True, slots=True)
class Snapshot: items: tuple[QueueItem, ...]; position: float; active: bool
#   items: varsa önce çalan şarkı; position onun konumu; active: çalıyor ya da hazırlanıyor (duraklatılmış değil)
Player.snapshot() -> Snapshot
Player.restore(items: list[QueueItem]) -> None       # çıkış yokken; çalmayı başlatmaz
# storage/queues.py
@dataclass(frozen=True, slots=True)
class Saved: guild_id: int; items: list[QueueItem]; channel_id: int | None; active: bool; saved_at: float
class QueueStore: async def save(self, guild_id: int, snapshot: Snapshot, channel_id: int | None) -> None
                  async def load(self) -> list[Saved]
# core/keeper.py
class Keeper:
    def __init__(self, commands: Commands, store: QueueStore, channel_of: Callable[[int], int | None], bus: EventBus) -> None
    async def restore(self) -> list[Saved]           # kuyrukları oyunculara koyar; Discord'a bağlanmadan önce
    def start(self) -> None; async def close(self) -> None   # close: son kez yazar, sonra dinlemez
```

Kurallar: `queue_items.position` her satırda o öğenin `resume_at`'idir, çalan şarkıda `Snapshot.position`. `player_changed` olayından 1 sn sonra yazılır, art arda gelenler birleşir; çalarken ayrıca 15 sn'de bir yalnızca konum ve `saved_at` güncellenir. Çalan şarkı kuyruğa dönerken (`detach`, kopma) konumu `resume_at`'e yazılır; süresi bilinmiyorsa ya da sona 10 saniyeden az kaldıysa 0 olur. `_next` de sıradaki şarkının `resume_at`'inden yüklenir. Kapanışta `session` adımı `players`'tan önce gelir (sınır 0,4 sn; `LIMITS` toplamı 8'in altında kalır).

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_song_goes_on_where_it_was_left` | 150. saniyede `detach`, `attach` → yeni deck `start≈150` |
| `test_restarting_a_left_song_starts_at_zero` | aynı şarkı sonradan `/previous` ile açılır → `start == 0` |
| `test_almost_finished_song_starts_over` | sona 5 sn kala `detach` → `resume_at == 0` |
| `test_queue_comes_back` | çalan + 2 bekleyen, biri autoplay → yeni `Keeper` aynı sırayı, ekleyenleri, `id`'leri ve konumu geri getirir, hiçbir şey çalmaz |
| `test_position_is_saved_while_playing` | olay gelmeden 15 sn → konum yenilenir, `queue_items` yeniden yazılmaz |
| `test_many_changes_are_one_write` | 500 şarkılık ekleme + 10 değişiklik → tek yazma |
| `test_shutdown_saves_before_players_let_go` | kapanıştan sonra `active` doğru, konum son konum |
| `test_leaving_is_not_active` | `/leave` → `active` yanlış, kuyruk kayıtlı |
| `test_no_address_is_stored` | `stream`'i olan öğe saklanır → dosyada adres metni geçmez |
| `test_unreadable_queue_does_not_stop_the_start` | `load` hata verir → hata olayı, bot boş kuyrukla açılır |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: keep the queue and the position over a restart`.

### Task 6: Kanala dön

**Files:** Create: `eca_bot/discord_ui/returning.py`; Modify: `eca_bot/discord_ui/channels.py`, `eca_bot/main.py`; Test: `tests/test_returning.py`, `tests/discord_fakes.py`

**Interfaces:**
- Consumes: `Saved`, `Keeper.restore`, `_connect`, `_has_listeners`.
- Produces:

```python
# channels.py
async def return_to(channel, commands: Commands) -> None      # ensure_voice gibi kilitli; canlı çıkış varsa bir şey yapmaz
# returning.py
class Returner:
    def __init__(self, bot, commands: Commands, notices: Notices, saved: list[Saved]) -> None
    def on_disconnect(self) -> None      # çalanları ve kanallarını not eder; ilk not kalır
    def on_resumed(self) -> None         # notlar düşer, bağlantı zaten sürüyor
    async def on_ready(self) -> None     # ilkinde `saved`, sonrakilerde notlar
```

Kanala şu koşulların hepsi varsa dönülür: `active`, kayıt 30 dakikadan yeni, kanal var ve izinler yetiyor, kanalda bot olmayan biri var, bu arada kimse `/leave`, `/stop` ya da `/join` kullanmadı ve bot atılmadı. Dönünce `playback_returned` olayı: "▶️ Geri geldim, kaldığım yerden devam ediyorum: …". Dönülmezse `return_skipped` olayı nedeni yazar; kuyruk doluysa kullanıcıya "Kuyruk duruyor, `/join` yazınca devam ederim" gider. İlk açılışta son komutun kanalı bilinmediği için mesaj yalnızca kart kanalı ayarlıysa gönderilir.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_returns_after_a_restart` | 2 dk önce, kanalda Ali → bağlanır, şarkı kayıtlı konumdan |
| `test_does_not_return_to_an_empty_channel` | yalnız botlar → bağlanmaz; sonra `/join` → kayıtlı konumdan |
| `test_does_not_return_after_30_minutes` | 31 dk → bağlanmaz, kuyruk durur |
| `test_paused_playback_does_not_return` | `active` yanlış → bağlanmaz |
| `test_returns_after_a_new_session` | `on_disconnect`, disnake istemciyi unutur, `voice_lost`, ikinci `on_ready` → bağlanır, konumdan sürer |
| `test_resumed_session_changes_nothing` | `on_disconnect`, `on_resumed` → yeni bağlantı kurulmaz, ses kesilmez |
| `test_leave_during_the_outage_wins` | arada `/leave` → `on_ready` dönmez |
| `test_kick_is_not_undone` | atılma, 10 dk sonra yeni oturum → dönmez |
| `test_failed_connection_keeps_the_queue` | bağlanma hatası → tek uyarı, kuyruk durur, istisna çıkmaz |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: go back to the voice channel after a restart or a new session`.

### Task 7: Boş kanaldan ayrılma, bot durumu, ara dağıtım

**Files:** Create: `eca_bot/discord_ui/idle.py`, `eca_bot/discord_ui/presence.py`; Modify: `eca_bot/discord_ui/channels.py`, `eca_bot/main.py`; Test: `tests/test_idle.py`, `tests/test_presence.py`

**Interfaces — Produces:**

```python
# idle.py
class IdleWatcher:
    def __init__(self, commands: Commands, settings: Settings, notices: Notices, *, minute: float = 60.0) -> None
    def update(self, guild: disnake.Guild) -> None     # on_voice_state_update, kanala giriş ve leave_after değişince
    def stop(self) -> None
# presence.py
class Presence:
    def __init__(self, bot, commands: Commands) -> None
    def start(self) -> None; def stop(self) -> None
presence_text(players: list[Player]) -> str | None     # "Şarkı - Sanatçı", duraklatıldıysa başında "⏸ ", en çok 128 karakter
```

Kurallar: Yalnız kalma süresi `leave_after` dolunca bot ayrılır, kuyruk ve konum durur (v1 siliyordu). Mesaj yalnızca `leave_channel` ayarlıysa gider. Biri girerse sayaç sıfırlanır. Durum, değişiklikten 2 sn sonra ve yalnızca metin değiştiyse güncellenir; birden çok sunucuda çalıyorsa ilki gösterilir.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_leaves_after_being_alone` | süre dolunca kanaldan çıkar, kuyruk durur, `left_idle` olayı |
| `test_somebody_coming_back_stops_the_timer` | kalır |
| `test_only_other_bots_count_as_alone` | ayrılır |
| `test_zero_never_leaves` | `leave_after=0` → kalır |
| `test_changed_time_applies_at_once` | beklerken ayar değişir → yeni süre geçerli |
| `test_leave_message_names_channel_and_minutes` | `{channel}` ve `{minutes}` dolar, diğer süslü parantezler durur |
| `test_presence_follows_the_song` | çalan şarkı → metin; bitince boş; beş hızlı geçişte tek güncelleme |
| `test_failed_presence_update_is_tried_with_the_next_change` | Discord hatası → log, sonraki değişiklikte yazılır |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** `uv run pytest -q` ve `uv run ruff check .` → PASS. **Step 5: Commit** `feat: leave empty channels and show the song as status`.
- [ ] **Step 6:** `tools/playcheck.py` bir kez → bütün adımlar geçer.
- [ ] **Step 7 (kullanıcı onayıyla): Ara dağıtım.** Push, yeşil CI, Coolify'da yeniden dağıtım. Kullanıcıyla denenir: şarkı çalarken yeniden dağıt → bot döner ve kaldığı yerden sürer; `/volume 30` yeniden başlatmadan sonra durur; kanal boşalınca ayrılır. Sorun çıkarsa Bölüm B'den önce düzeltilir. Geri dönüş: `eca.db.before-2` → `eca.db` ve önceki imaj etiketi.

---

## Bölüm B: v1'in geri kalanı

### Task 8: YouTube sağlığı ve cookie uyarısı

**Files:** Create: `eca_bot/youtube/health.py`; Modify: `eca_bot/youtube/worker.py`, `client.py`, `eca_bot/discord_ui/notices.py`, `eca_bot/main.py`; Test: `tests/test_youtube_health.py`, `tests/test_youtube_client.py`, `tests/test_worker_mapping.py`, `tests/fake_worker.py`

**Interfaces:**
- Consumes: `Meta`, `Notices.post`, `youtube_auth_problem` ve `youtube_job_failed` olayları.
- Produces:

```python
# worker.py: yeni işlem
Service.check(log: Log) -> dict          # {"problem": None | "cookies" | "bot_check" | "blocked"}
# client.py
YouTube.check() -> str | None            # sonuçsuz kaldıysa (ağ, zaman aşımı) YouTubeError
YouTube.renew() -> None                  # süren işler bitince işçi yenilenir, yeni işler yenisini bekler
# health.py
class Health:
    problem: str | None
    def __init__(self, youtube: YouTube, bus: EventBus, meta: Meta, cookies: Path, *, clock: Callable[[], float] = time.time) -> None
    async def run(self) -> None          # iptal edilene kadar
```

`check`, `dQw4w9WgXcQ` için varsayılan istemcilere cookie ile bir kez sorar; uyarılar arasında "cookies are no longer valid" varsa sonuç, video açılsa bile `cookies`'tir.

| Olan | Yapılan |
|---|---|
| Son denemeden 24 saat geçti (zamanı `meta`'da) | `check` |
| `youtube_auth_problem`, ya da art arda 3 `resolve` işi `blocked` ile bitti | `check`; 10 dakikada en fazla bir kez |
| Sorun sürüyor | 6 saatte bir `check` |
| `check` sorun buldu | `youtube_alert` olayı; aynı sorun için 24 saatte bir, zaman `meta`'da (yeniden başlatma tekrar ettirmez) |
| `bot_check` ya da `blocked` varken bir `resolve` başarılı; ya da `check` temiz | `youtube_recovered` olayı |
| `cookies` varken bir `resolve` başarılı | bir şey değişmez, cookie'siz yol da çalışır; yalnızca `check` temize çıkarır |
| `cookies.txt` değişti, eklendi ya da silindi (60 sn'de bir bakılır, iki bakışta aynıysa) | `renew()`, sonra `check`; sonuç `cookies_changed` olayıyla: "🍪 Yeni çerez dosyası çalışıyor." ya da neden çalışmadığı |

`youtube_alert` metni ne yapılacağını söyler: "🍪 YouTube çerezleri geçersiz. Yeni `cookies.txt` dosyasını Coolify'da Files → data klasörüne yükle, iki dakika içinde kendim kullanırım." Üç olay da bütün sunucuların `alert_channel`'ına gider; `youtube_alert` `alert_user`'ı etiketler. `/settings show` bir satırda YouTube durumunu yazar.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_invalid_cookies_are_told_once_a_day` | iki `check` aynı gün → tek uyarı; 25 saat sonra ikincisi |
| `test_restart_does_not_repeat_the_alert` | aynı `meta` ile yeni `Health` → uyarı yok |
| `test_one_strange_video_is_no_alert` | `bot_check` olayı, `check` temiz → uyarı yok |
| `test_recovery_is_told` | sorun, sonra başarılı `resolve` → `youtube_recovered` bir kez |
| `test_playing_does_not_clear_bad_cookies` | `cookies` sorunu, başarılı `resolve` → sorun sürer |
| `test_new_cookie_file_is_used` | dosya değişir → `renew`, `check`, "çalışıyor" |
| `test_file_still_being_uploaded_waits` | iki bakış arasında boyut değişti → henüz `renew` yok |
| `test_empty_cookie_file_is_explained` | geçerli satır yok → `cookies_changed` uyarısı, işçi çerezsiz çalışır |
| `test_renew_lets_running_jobs_finish` | süren `resolve` sonuç verir, sonraki iş yeni süreçte |
| `test_network_trouble_changes_nothing` | `check` ağ hatası → `problem` aynı, uyarı yok |
| `test_alert_mentions_the_chosen_user` | kanal ve etiket ayarlardan |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: watch over YouTube access and tell about bad cookies`.

### Task 9: Geçmiş

**Files:** Create: `eca_bot/storage/history.py`, `eca_bot/discord_ui/library_cog.py`; Modify: `eca_bot/core/commands.py`, `pages.py`, `pickers.py`, `main.py`; Test: `tests/test_history.py`, `tests/test_library_cog.py`

**Interfaces — Produces:**

```python
# storage/history.py
@dataclass(frozen=True, slots=True)
class Heard: track: Track; requester_name: str; ended_at: float; times: int
class History: async def page(self, guild_id: int, query: str = "", number: int = 0, size: int = 10) -> tuple[list[Heard], int]
#   şarkı başına bir satır, en son çalınan önce; ikinci değer sayfa sayısı
# core/commands.py
Commands.add_tracks(guild_id: int, tracks: list[Track], actor: Actor, *, title: str | None = None, action: str = "add_track") -> Added
#   yalnızca kendi veritabanımızdan ya da search()'ten gelen şarkılar için; add_track bunu çağırır
# pickers.py
class TracksView(disnake.ui.View)      # açılır menüden seçilen şarkı eklenir; ◀️ ▶️ sayfalar
```

`/history [query]`: başlık ve sanatçıda `fold` ile arar. Menüyü herkes kullanabilir; şarkıyı seçen kişi "ekleyen" olur. Boş geçmiş ve sonuçsuz arama ayrı metin gösterir.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_each_song_is_listed_once` | A, B, A → `[A (2 kez), B]` |
| `test_search_ignores_case_and_marks` | "sarki" → "ŞARKI" bulunur; `%` ve `_` düz karakterdir |
| `test_choice_queues_the_song` | menüden seçim → kuyrukta, ekleyen seçen kişi, bot kanalda değilse kanala girer |
| `test_other_guilds_are_not_shown` | sunucu 6'nın şarkısı görünmez |
| `test_tracks_keep_the_order_of_calls` | yavaş bir `/play`'den sonra seçilen şarkı onun arkasına girer |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** → PASS. **Step 5: Commit** `feat: add /history`.

### Task 10: Yerel kütüphane

**Files:** Create: `eca_bot/storage/library.py`, `eca_bot/core/sources.py`; Modify: `eca_bot/youtube/errors.py`, `eca_bot/player/records.py`, `eca_bot/main.py`, `eca_bot/core/commands.py`; Test: `tests/test_library.py`, `tests/test_commands.py`

**Interfaces — Produces:**

```python
# storage/library.py
SUFFIXES = (".mp3", ".wav", ".ogg", ".m4a", ".flac")
class Library:
    def __init__(self, folder: Path) -> None               # DATA_DIR / "music"
    async def find(self, name: str) -> Track | None        # tam ad, uzantı isteğe bağlı, fold ile
    def path(self, track: Track) -> Path | None            # "file:<ad>" için; klasör dışıysa ya da yoksa None
# Track: key="file:<ad>", source="file", url="", title ve artist etiketlerden (yoksa dosya adı), duration
# core/sources.py
class Sources:                                             # Resolver
    def __init__(self, youtube: YouTube, library: Library) -> None
    async def resolve(self, track: Track, priority: Priority, op: str | None) -> Stream
    async def related(self, video_id: str, limit: int) -> list[Track]
# commands.py
Commands.find(text: str) -> tuple[str | None, list[Track]]  # liste adı ve şarkılar; Görev 12 de kullanır
```

Süre ve etiketler `ffmpeg -hide_banner -i <dosya>` çıktısından okunur (imajda `ffprobe` yok), sonuç dosyanın değişme zamanıyla bellekte tutulur. Silinmiş dosyada `Sources.resolve`, yeni `file_missing` türünde bir `YouTubeError` verir (metni "📁 Dosya artık kütüphanede yok."); `is_gone` bu türü de kapsar, yani şarkı yeniden denenmez.

`Commands.play` link için bugünkü gibi hemen kuyruğa ekler, ayrıntıyı arkadan öğrenir. `Commands.find` ise linkin ayrıntısını bekler; listeye yazılacak şarkının adı belli olmalıdır.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_play_prefers_a_local_file` | `music/Şarkı.mp3` var, `/play şarkı` → `file:Şarkı.mp3`, YouTube'a sorulmaz |
| `test_play_searches_if_there_is_no_file` | arama yapılır |
| `test_name_cannot_leave_the_folder` | `../eca.db`, `C:\x.mp3`, `/etc/passwd`, klasör dışını gösteren sembolik bağ → `None` |
| `test_tags_and_duration_are_read` | örnek FFmpeg çıktısı → başlık, sanatçı, `duration == 201` |
| `test_untagged_file_uses_its_name` | başlık dosya adı, sanatçı boş |
| `test_local_song_can_be_seeked_and_faded` | süre bilindiği için `seek` çalışır, geçiş yapılır |
| `test_deleted_file_is_skipped_with_a_reason` | sıradaki şarkıya geçilir, kartta neden yazar |
| `test_card_and_queue_show_a_song_without_address` | link olmadan, hatasız |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** → PASS. **Step 5: Commit** `feat: play files from the music folder`.

### Task 11: MP3 olarak kaydetme

**Files:** Modify: `eca_bot/storage/library.py`, `eca_bot/core/commands.py`, `eca_bot/discord_ui/cog.py`, `notices.py`, `eca_bot/selfcheck.py`; Test: `tests/test_library.py`, `tests/test_cog.py`, `tests/test_selfcheck.py`

**Interfaces — Produces:**

```python
Library.save(stream: Stream) -> Track          # UserError: metni kullanıcıya gösterilebilir
Commands.play(guild_id: int, text: str, actor: Actor, *, download: bool = False) -> Added   # kayıt arka planda; olaylar: track_saved, save_failed
```

`/play query [download: aç/kapat]`: şarkı hemen kuyruğa girer, kayıt arkadan sürer; bitince "💾 Kütüphaneye kaydedildi: …" mesajı. Adres, çalma için bulunanla aynı yoldan alınır; ses `ffmpeg -c:a libmp3lame -q:a 2` ile, başlık ve sanatçı etiketiyle `.part` dosyasına yazılır, bitince yeniden adlandırılır. Ad: "Sanatçı - Başlık.mp3", geçersiz karakterler `_`, en çok 150 karakter. Aynı ad varsa yeniden indirilmez.

Sınırlar: tek seferde bir kayıt, 10 dakika, süresi bilinen ve 2 saati aşmayan şarkı, bitince en az 1 GB boş disk. Liste linkinde `download` reddedilir.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_saved_song_can_be_played_by_name` | kayıt biter, `/play sanatçı - başlık` → `file:` |
| `test_song_plays_while_it_is_saved` | kayıt beklerken şarkı çalıyor |
| `test_broken_save_leaves_nothing` | FFmpeg hatası, zaman aşımı, bot kapanışı → `.part` kalmaz, süreç kalmaz, `save_failed` |
| `test_live_and_long_songs_are_refused` | süre bilinmiyor / 7201 sn → `save_failed` metni nedeni söyler, şarkı yine çalar |
| `test_full_disk_is_refused` | boş yer 1 GB altı → kayıt başlamaz |
| `test_odd_titles_become_valid_names` | `a/b:c?`, yalnız noktalar, 300 karakter, `CON` → geçerli ve klasör içinde |
| `test_address_never_reaches_the_log` | FFmpeg hatasında adres geçmez |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula.** `selfcheck`: üretilen tonu MP3 olarak yazar, etiketini ve süresini geri okur. **Step 4: Run** → PASS. **Step 5: Commit** `feat: save songs as MP3`.

### Task 12: Playlist'ler

**Files:** Create: `eca_bot/core/playlists.py`, `eca_bot/storage/playlists.py`; Modify: `eca_bot/discord_ui/library_cog.py`, `pages.py`, `main.py`; Test: `tests/test_playlists.py`, `tests/test_library_cog.py`

**Interfaces:**
- Consumes: `Commands.find`, `Commands.add_tracks`, `Commands.recorded`, `YouTube.collection`, `links.parse`.
- Produces:

```python
@dataclass(frozen=True, slots=True)
class Playlist: id: int; name: str; kind: str; ref: str | None; count: int | None    # bağlı listede count None
class Playlists:
    def __init__(self, commands: Commands, store: PlaylistStore, youtube: YouTube) -> None
    async def all(self, guild_id: int) -> list[Playlist]
    async def tracks(self, guild_id: int, name: str) -> tuple[Playlist, list[Track]]  # bağlıysa güncel içerik
    async def create(self, guild_id, name, actor) -> None
    async def link(self, guild_id, name, url, actor) -> None          # denenir; en az bir şarkı çıkmalı
    async def import_(self, guild_id, name, url, actor) -> int        # kayıtlı listeye kopyalar
    async def add(self, guild_id, name, text, actor) -> Track
    async def remove(self, guild_id, name, position: int, actor) -> Track
    async def play(self, guild_id, name, actor) -> Added
    async def delete(self, guild_id, name, actor) -> None
```

`/playlist` alt komutları: `list`, `create name`, `show name`, `play name`, `add name song`, `remove name position`, `link name url`, `import name url`, `delete name`. `name` alanı yazarken var olan adları önerir (en çok 25). `/play` ile yapıştırılan liste linki eskisi gibi yalnızca kuyruğa girer, kaydedilmez.

Kurallar: Ad 1–60 karakter, `fold` ile karşılaştırılır. Kayıtlı listede en çok 500 şarkı ve her şarkı bir kez. Bağlı listeye şarkı eklenemez ve çıkarılamaz; yanıt bunun yerine `import`'u önerir. Bağlı liste açılamazsa hata gösterilir, eski içerik çalınmaz. Sahiplik yoktur. `delete` yanıtı listenin adını ve şarkı sayısını söyler.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_saved_list_round_trip` | oluştur, link + metin + dosya ekle, çal → üç şarkı bu sırayla, ekleyen çalan kişi |
| `test_linked_list_is_always_fresh` | iki `play` arasında YouTube içeriği değişir → ikincisi yeni içeriği çalar |
| `test_linked_list_that_fails_plays_nothing` | `YouTubeError` → `UserError`, kuyruk değişmez |
| `test_name_is_found_however_it_is_typed` | "İSTANBUL şarkıları" → `istanbul sarkilari` bulur; aynı adla ikinci liste reddedilir |
| `test_song_is_in_a_list_once` | ikinci ekleme → "zaten listede" |
| `test_removing_closes_the_gap` | 3 şarkıdan 2.'si silinir → sıralar 1, 2 |
| `test_import_takes_500_at_most` | 600 → 500 ve yanıt bunu söyler |
| `test_import_into_an_existing_list_adds` | yeni şarkılar sona, tekrarlar atlanır |
| `test_names_with_markdown_are_shown_literally` | `**x** @everyone` → kaçışlı, etiketlemez |
| `test_missing_local_file_is_left_out_with_a_note` | dosyası silinmiş şarkı atlanır, yanıt kaç tane olduğunu söyler |
| `test_two_guilds_can_use_the_same_name` | listeler karışmaz |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** → PASS. **Step 5: Commit** `feat: add playlists`.

### Task 13: `/stats`

**Files:** Create: `eca_bot/storage/stats.py`; Modify: `eca_bot/discord_ui/library_cog.py`, `pages.py`; Test: `tests/test_stats.py`

**Interfaces — Produces:**

```python
@dataclass(frozen=True, slots=True)
class Summary:
    plays: int; listened: float; autoplay: int; busiest_hour: int | None
    songs: list[tuple[Track, int]]; artists: list[tuple[str, int]]
    requesters: list[tuple[int, str, int]]; skipped: list[tuple[Track, int]]
class Stats: async def summary(self, guild_id: int, since: float, until: float, tz: str) -> Summary
```

v1'in kuralları: `ended` ya da 30 sn+ dinlenen şarkı "çalındı"; 30 sn'den önce geçilen "geçildi" sayılır. İlk 5 şarkı, sanatçı ve kişi, en az iki kez geçilen ilk 3 şarkı. Autoplay kişi sıralamasına girmez. `requester_id` 0 olanlar ada göre gruplanır. `/stats [period: son 7 gün | son 30 gün | tüm zamanlar]`, varsayılan 7 gün.

- [ ] **Step 1: Testleri yaz**

| Test | Beklenen |
|---|---|
| `test_what_counts_as_played_and_skipped` | 29 ve 31 sn'de geçilen, biten, durdurulan şarkılar doğru gruba düşer |
| `test_busiest_hour_uses_the_time_zone` | 20:30 UTC → İstanbul'da 23 |
| `test_autoplay_is_counted_apart` | kişi listesinde yok, `autoplay` sayısında var |
| `test_period_has_sharp_edges` | `since` dahil, `until` hariç |
| `test_empty_period_has_its_own_text` | "Bu dönemde hiç şarkı çalınmadı. 🤫" |
| `test_embed_fits_with_long_titles` | 5 × 300 karakterlik başlık → Discord sınırları içinde |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** → PASS. **Step 5: Commit** `feat: add /stats`.

### Task 14: v1 verisini aktar

**Files:** Create: `eca_bot/storage/v1_import.py`; Modify: `eca_bot/main.py`; Test: `tests/test_v1_import.py`

**Interfaces — Produces:**

```python
@dataclass(frozen=True, slots=True)
class Imported: plays: int; playlists: int; songs: int; missing: list[str]
async def import_v1(folder: Path, db: Database, library: Library, guild_ids: list[int]) -> Imported | None   # yapılacak bir şey yoksa None
```

Kaynak `DATA_DIR/v1/`: `stats.db` ve `playlists/*.json`. İkisi de salt okunur açılır, değiştirilmez. İlk `on_ready`'de bir kez çalışır; tek işlemde yazar ve `meta`'ya `v1_imported` koyar. Klasör yoksa işaret konmaz, sonradan kopyalanınca bir sonraki açılışta aktarılır. MP3'ler `DATA_DIR/music/`'e elle kopyalanır.

Eşleme: 11 karakterlik `song_key` → `yt:<id>`, değilse `file:<ad>`; `file:` ve başka adresler istatistikte durur. v1 listelerinde sunucu bilgisi yoktur: tek sunucu varsa o, yoksa `stats.db`'de en çok çalması olan. Listelerdeki tam yolun dosya adı kısmı `Library.find` ile aranır, bulunamayan atlanır. `owner` ve `editors` alınmaz.

- [ ] **Step 1: Testleri yaz** (örnek dosyalar v1 şemasıyla testte üretilir)

| Test | Beklenen |
|---|---|
| `test_plays_and_playlists_arrive` | `/stats` ve `/playlist show` v1 verisini gösterir |
| `test_second_start_imports_nothing` | sayılar aynı |
| `test_originals_are_untouched` | dosya özetleri (hash) aynı, yanlarında `-wal` oluşmaz |
| `test_missing_files_are_logged_and_skipped` | `v1_imported` olayında sayı ve ilk 20 ad |
| `test_broken_playlist_does_not_stop_the_others` | bozuk JSON → uyarı, diğerleri gelir |
| `test_failure_leaves_no_half_import` | ortada hata → hiçbir satır yok, sonraki açılışta yeniden denenir, bot açılır |
| `test_existing_v2_list_wins` | aynı adlı v2 listesi varsa v1'inki "ad (v1)" olur |

- [ ] **Step 2: Run** → FAIL. **Step 3: Uygula. Step 4: Run** → PASS. **Step 5: Commit** `feat: import the data of v1`.

### Task 15: Belgeler ve gerçek ortamda kabul

**Files:** Modify: `README.md`, `docs/asama-1-kararlar.md` ("Aşama 2'de yapılacak" bölümü kapanır), `tools/playcheck.py` (çalarken bırakıp kaldığı yerden sürme sahnesi); Create: `docs/asama-2-sonuclari.md`

- [ ] **Step 1:** README: `/settings`, `DATA_DIR` içindekiler (`eca.db`, `cookies.txt`, `music/`, `v1/`), çerezin yeniden başlatmadan kullanılması. Bütün testler, `ruff check`, `ruff format --check` → PASS; `playcheck` bir kez → bütün adımlar geçer. Commit.
- [ ] **Step 2 (kullanıcı onayıyla): Sunucuda v1 verisine bak.** Yalnızca okunur: v1 uygulamasının klasöründe `playlists/`, `data/stats.db` ve `music/` var mı, ne kadar yer tutuyor. Komut önce kullanıcıya gösterilir; `.env` ve cookie dosyaları açılmaz.
- [ ] **Step 3 (kullanıcı onayıyla): Kopyala.** Kopyalama komutu kullanıcıya gösterilir, v1 dosyaları yerinde kalır. Müzik klasörü büyükse yalnızca listelerde geçen dosyalar kopyalanır.
- [ ] **Step 4 (kullanıcı onayıyla): Push ve dağıtım.** Yeşil CI, Coolify'da yeniden dağıtım, log okunur (açılış uyarısı, `v1_imported`).
- [ ] **Step 5 (kullanıcıyla): Discord'da dene.** Bu tablonun her satırı `docs/asama-2-sonuclari.md`'ye yazılır:

| Deneme | Beklenen |
|---|---|
| Şarkı çalarken yeniden dağıt | bot döner, şarkı en çok 20 sn geriden sürer |
| `/volume`, `/filter`, `/autoplay` değiştir, yeniden başlat | değerler durur |
| Kanalı boşalt | `leave_after` sonunda ayrılır, sonra `/join` kaldığı yerden sürer |
| `/settings alerts`, sonra geçersiz satırlı bir `cookies.txt` yükle | uyarı seçilen kanala, etiketle gelir |
| Geçerli `cookies.txt`'yi geri yükle | 2 dakika içinde "çalışıyor" mesajı, yeniden başlatma yok |
| YT Music listesi: `link`, `import`, yalnızca `/play` | üçü de tasarımdaki gibi davranır |
| `/play … download:aç`, sonra adıyla `/play` | ikinci seferde yerelden çalar |
| `/history` ve `/stats` | v1 ve v2 verisi birlikte görünür |

- [ ] **Step 6: Ölçüm.** Boşta RAM ve çalarken CPU, Aşama 1 sonuçlarının yanına yazılır. Boşta 120 MB aşılırsa nedeni bulunmadan aşama kapanmaz.
- [ ] **Step 7:** Bir akşam sorunsuz kullanım; loglar okunur, sonuç yazılır, commit'lenir. Bitti sayılması için: v1'in Discord'daki her özelliği v2'de var (`/sync`, sahiplik ve editörler tasarımda çıkarıldı).
