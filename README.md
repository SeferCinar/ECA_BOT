# ECA-BOT

Ses kanalında YouTube'dan müzik çalan Discord botu (v2). `/play` ile başlar, `/help` bütün
komutları gösterir.

Python 3.14, disnake, yt-dlp, Deno ve FFmpeg kullanır. İmajı GitHub Actions `v2` dalına yapılan
her push'ta derler, dener ve `ghcr.io/sefercinar/eca_bot:v2` olarak yayınlar.

## Komutlar

Köşeli parantez içindekiler isteğe bağlıdır.

| Komut | Ne yapar |
|---|---|
| `/play query [download]` | Şarkı adı, link, YouTube listesi ya da müzik klasöründeki bir dosya çalar. `download:aç` şarkıyı MP3 olarak da kaydeder (listelerde olmaz) |
| `/search query` | YouTube'da arar, sonucu düğmeyle seçersin |
| `/join`, `/leave` | Botu bulunduğun ses kanalına çağırır, kanaldan çıkarır. `/leave` kuyruğu korur, `/join` kaldığı yerden sürdürür |
| `/pause`, `/resume` | Duraklatır, devam ettirir |
| `/skip`, `/previous` | Şarkıyı geçer; önceki şarkıya döner (5 saniyeden fazla çaldıysa başa sarar) |
| `/seek position` | Şarkıda bir yere atlar: `1:30`, `90`, `+15`, `-10` |
| `/stop` | Müziği durdurur ve kuyruğu temizler |
| `/queue`, `/nowplaying` | Kuyruğu, çalan şarkıyı gösterir |
| `/remove position`, `/clear`, `/shuffle` | Kuyruktan bir şarkı çıkarır, kuyruğu temizler, karıştırır |
| `/volume [vol]` | Ses seviyesi, 0-100 (başlangıçta 50) |
| `/crossfade [seconds]` | Şarkılar arası geçiş, 0-12 saniye (başlangıçta 6, 0 = kapalı) |
| `/loop [mode]` | Döngü: kapalı, şarkı ya da kuyruk |
| `/filter effect` | Bass Boost, Nightcore, Slowed + Reverb, 8D ya da kapalı |
| `/autoplay [state]` | Kuyruk bitince benzer şarkılarla sürer (başlangıçta kapalı) |
| `/history [query]` | Çalınan şarkılar; menüden seçilen yeniden kuyruğa girer |
| `/stats [period]` | Dinleme istatistikleri: son 7 gün, son 30 gün ya da tüm zamanlar |
| `/logs` | Botun son 15 olayı, yalnızca yazana görünür |
| `/help` | Bütün komutlar |

Ses, geçiş, döngü, filtre ve autoplay her sunucu için ayrı saklanır. Bot yeniden başlayınca kuyruk da
durur. Müzik çalarken kapandıysa, yarım saat içinde açılınca ve kanalda biri varsa kendisi döner ve
kaldığı yerden sürdürür; dönmezse `/join` yaz.

**Listeler.** Sunucudaki herkes bütün listeleri kullanabilir ve değiştirebilir.

| Komut | Ne yapar |
|---|---|
| `/playlist list` | Bütün listeler |
| `/playlist create name` | Boş liste açar |
| `/playlist show name` | Listedeki şarkılar |
| `/playlist play name` | Listenin tamamını kuyruğa ekler |
| `/playlist add name song` | Tek şarkı ekler: ad, link ya da dosya adı |
| `/playlist remove name position` | `/playlist show`'daki numarayla şarkı çıkarır |
| `/playlist link name url` | YouTube listesini bağlar: çalınca hep güncel hâli gelir, burada değiştirilemez |
| `/playlist import name url` | YouTube listesinin şarkılarını kopyalar, sonra düzenleyebilirsin |
| `/playlist delete name` | Listeyi siler |

Bir listeden en fazla 500 şarkı alınır.

**Ayarlar.** `/settings` başlangıçta yalnızca "Sunucuyu Yönet" yetkisi olanlara görünür, yanıtları
da yalnızca yazan görür.

| Komut | Ne yapar |
|---|---|
| `/settings show` | Bütün ayarlar ve bilinen YouTube sorunu |
| `/settings alerts [channel] [user]` | Uyarıların kanalı ve etiketlenecek kişi. İkisini birlikte ver: boş bırakılan sıfırlanır |
| `/settings card [channel]` | "Şimdi çalıyor" kartının kanalı; boşsa son komutun yazıldığı kanal |
| `/settings leave [minutes] [channel] [message] [silent]` | Boş kanaldan kaç dakika sonra çıkılacağı (başlangıçta 5, en çok 120, 0 = hiç) ve çıkınca yazılacak mesaj |
| `/settings normalize state` | Bütün şarkıları aynı yükseklikte çalar (başlangıçta açık) |
| `/settings timezone name` | `/stats` için saat dilimi (başlangıçta `Europe/Istanbul`) |

## Coolify'da kurulum

1. Discord Developer Portal'da botu oluştur ve `bot` ile `applications.commands` yetkileriyle
   sunucuna ekle. Kanalda görme, mesaj yazma, bağlanma ve konuşma izinleri gerekir. Ayrıcalıklı
   intent gerekmez.
2. Coolify'da bu depodan, `v2` dalıyla ve **Docker Compose** türünde bir kaynak oluştur.
3. Ortam değişkeni olarak `DISCORD_TOKEN` ekle ve deploy et.

- GHCR paketi gizliyse sunucuda bir kez `docker login ghcr.io` gerekir ya da paket herkese açık
  yapılır.
- Aynı token ile iki bot çalıştırma: v1 açıkken denemek için ayrı bir test botu kullan.
- Dışarıya port açılmaz. Bot, Docker ağı içinde 8080'i dinler; `/health` bağlıyken 200, değilken
  503 döner.
- Bütün veriler `eca-data` adlı volume'dadır ve deploy'lar arasında kalır.

## Veri klasörü

`DATA_DIR`, imajda `/app/data`. Coolify'da uygulamanın **Files** sayfasındaki `data` klasörüdür.

| Ad | İçinde ne var |
|---|---|
| `eca.db` | Ayarlar, kuyruk, listeler, geçmiş ve olaylar. Yanındaki `eca.db-wal` ve `eca.db-shm` onun parçasıdır |
| `eca.db.before-2` | Aşama 2'ye geçerken alınan kopya |
| `cookies.txt` | YouTube çerezi, isteğe bağlı |
| `music/` | Kendi müzik dosyaların ve `download` ile kaydedilenler |
| `v1/` | Yalnızca eski botun verisini almak için, klasörü sen açarsın |

### YouTube çerezi ve uyarılar

`cookies.txt` dosyasını `data` klasörüne yükle. Yenisini yüklerken de yeniden başlatma gerekmez: bot
dosyayı iki dakika içinde kendisi kullanır ve çalışıp çalışmadığını yazar. Dosyayı değiştirmez.

Çerez geçersiz olursa ya da YouTube botu engellerse bot uyarır, aynı sorun için günde en fazla bir kez.
Uyarının nereye gideceğini ve kimin etiketleneceğini `/settings alerts channel:#kanal user:@kişi` ile
seç. Seçmezsen uyarı son komutun yazıldığı kanala gider ve kimse etiketlenmez.

### Kendi müzik dosyaların

Dosyaları alt klasör açmadan doğrudan `music/` içine koy: `.mp3`, `.wav`, `.ogg`, `.m4a` ya da
`.flac`. Yeniden başlatma gerekmez.

`/play` dosya adının tamamını ister: `Tarkan - Kuzu Kuzu.mp3` için `/play Tarkan - Kuzu Kuzu`. Uzantı,
büyük-küçük harf ve Türkçe harfler fark etmez. Yalnızca `kuzu kuzu` yazarsan YouTube'da aranır.

`/play … download:aç` ile kaydedilenler de buraya gelir; bot bitince `/play`'e yazacağın adı söyler.
2 saatten uzun şarkılar ve canlı yayınlar kaydedilmez, diskte en az 1 GB boş yer kalır.

### Eski botun (v1) verisini almak

Sıra önemlidir:

1. v2'yi durdur. v1 de kapalı olsun ki dosyalar yarım kopyalanmasın.
2. Önce v1'in `music/` klasöründeki dosyaları, adlarını değiştirmeden, `music/` içine kopyala.
3. Sonra v1'in `data/stats.db` dosyasını `v1/stats.db` olarak, `playlists/` klasörünü de
   `v1/playlists/` olarak kopyala. Başka dosya gerekmez.
4. v2'yi başlat. Discord'a bağlanınca veriyi alır ve sonucu `/logs`'ta gösterir.

- Sonradan kopyaladığın parça bir sonraki açılışta alınır, alınmış olan ikinci kez eklenmez.
- Bir listenin MP3'lerinden bazıları o anda `music/` içinde yoksa liste onlarsız gelir ve bu kalıcıdır;
  sonra `/playlist add` ile ekleyebilirsin. Dosyalarının hiçbiri yoksa liste bekler, dosyalar gelince
  bir sonraki açılışta alınır.
- Aynı adda bir liste varsa eskisi `ad (v1)` olur. Listeler, bot birden çok sunucudaysa v1'in en çok
  kullanıldığı sunucuya gider.
- v1'in dosyaları yalnızca okunur, hiçbir zaman değiştirilmez.

### Önceki sürüme dönmek

Aşama 2'den önceki sürüm yeni `eca.db` ile açılmaz. Dönmek için:

1. Botu durdur.
2. `eca.db` dosyasını, varsa `eca.db-wal` ve `eca.db-shm` ile birlikte başka bir klasöre taşı. Geride
   kalırlarsa eski veritabanını bozabilirler.
3. `eca.db.before-2` dosyasının adını `eca.db` yap. Kopyalama, taşı: bot, o adda bir dosya dururken
   sonraki yükseltmede yeni kopya almaz.
4. `docker-compose.yaml`'daki imajın sonunda `:v2` yerine eski commit'in tam kimliğini yaz ve deploy et.

Kopya alındıktan sonraki ayarlar, listeler ve geçmiş eski sürümde görünmez; taşıdığın dosyada durur.

## Ortam değişkenleri

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `DISCORD_TOKEN` | – | Zorunlu |
| `POT_PROVIDER_BASE_URL` | boş | PO token servisinin adresi; boşsa kullanılmaz |
| `DATA_DIR` | `data` | Veri klasörü; imajda `/app/data` |
| `PORT` | `8080` | `/health` portu |

Compose dosyası yalnızca ilk ikisini bota iletir.

## Yerelde deneme

`.env.example` dosyasını `.env` adıyla kopyala ve token'ı yaz. `.env` dosyası git'e de imaja da
girmez.

```sh
docker build -t eca-bot:local .
docker run --rm --init --env-file .env eca-bot:local
```

Testler ve biçim denetimi ([uv](https://docs.astral.sh/uv/) gerekir; FFmpeg, Deno ve token
gerekmez):

```sh
uv run pytest -q
uv run ruff check .
```

## Denetimler

**selfcheck:** imajdaki programlar ve kütüphaneler yerinde mi, çalışıyor mu? Token ve ağ
gerekmez. Coolify'da kapsayıcının terminalinde de çalışır.

```sh
docker run --rm --init eca-bot:local python -m eca_bot.selfcheck
```

**netcheck:** makine Discord'a ve YouTube'a ulaşabiliyor mu? Çerezle denemek için
dosyanın klasörünü de bağla ve `--cookies` ile yolunu ver.

```sh
docker run --rm --init -v ./tools:/tools:ro eca-bot:local python /tools/netcheck.py
```

**playcheck:** komutları Discord olmadan, gerçek şarkılarla dener ve sesin gelip gelmediğini dinler.
Çalma, duraklatma, sarma, filtre, liste, geçiş, otomatik çalma, bağlantı kopması ve ayrılıp kaldığı
yerden sürme yaklaşık bir dakika sürer. Adını yazınca tek sahne çalışır; `leave` ve `controls` birer
şarkı kullanır. FFmpeg ve Deno kurulu olmalı. Art arda çalıştırma: YouTube çok istek gönderen bağlantıyı
engeller, aynı bağlantıdaki bot da şarkı açamaz.

```bash
uv run python tools/playcheck.py
uv run python tools/playcheck.py leave
```

**voicecheck:** bir ses kanalına girip 60 saniye boyunca test tonu çalar.

```sh
docker build -f tools/voicecheck.Dockerfile -t eca-voicecheck tools
docker run --rm --env-file .env -e VOICE_CHANNEL_ID=<kanal kimliği> eca-voicecheck
```
