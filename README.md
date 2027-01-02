# ECA-BOT

Ses kanalında YouTube'dan müzik çalan Discord botu (v2). `/play` ile başlar, `/help` bütün
komutları gösterir. Aynı işler tarayıcıdaki web panelinden de yapılır.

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
| `/lyrics [song]` | Çalan ya da adını yazdığın şarkının sözleri |
| `/favorites show`, `/favorites play`, `/favorites remove` | Favorileri gösterir (yalnızca sana), kuyruğa ekler, kendi favorinden şarkı çıkarır |
| `/logs` | Botun son 15 olayı, yalnızca yazana görünür |
| `/help` | Bütün komutlar |

Ses, geçiş, döngü, filtre ve autoplay her sunucu için ayrı saklanır. Bot yeniden başlayınca kuyruk da
durur. Müzik çalarken kapandıysa, yarım saat içinde açılınca ve kanalda biri varsa kendisi döner ve
kaldığı yerden sürdürür; dönmezse `/join` yaz.

`/play` yazarken geçmişten, favorilerden, listelerden ve müzik klasöründen öneriler çıkar.

**Favoriler ve engeller.** "Şimdi çalıyor" kartındaki ❤️ şarkıyı kendi favorilerine ekler, ikinci basış
çıkarır. Kişisel favoriler panelde ve loglarda görünmez, onları yalnızca `/favorites` ile sen görürsün.
Sunucunun ortak favorileri panelde **Listeler** altındadır ve `/favorites` ile de çalınır. Kişi başına
ve ortak listede en fazla 500 şarkı olur. Karttaki 🚫 şarkıyı autoplay'e kapatır: çalan şarkı kesilmez,
isteyen onu yine elle çalabilir. Engeli panelden kaldırırsın.

**Şarkı sözleri** önce YouTube Music'te, orada yoksa [LRCLIB](https://lrclib.net)'de aranır. LRCLIB'e
yalnızca şarkının ve sanatçının adı gider; kim ya da hangi sunucu için arandığı gitmez.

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
| `/settings show` | Sunucunun ayarları ve bilinen YouTube sorunu |
| `/settings alerts [channel] [user]` | Uyarıların kanalı ve etiketlenecek kişi. İkisini birlikte ver: boş bırakılan sıfırlanır |
| `/settings card [channel]` | "Şimdi çalıyor" kartının kanalı; boşsa son komutun yazıldığı kanal |
| `/settings leave [minutes] [channel] [message] [silent]` | Boş kanaldan kaç dakika sonra çıkılacağı (başlangıçta 5, en çok 120, 0 = hiç) ve çıkınca yazılacak mesaj |
| `/settings normalize state` | Bütün şarkıları aynı yükseklikte çalar (başlangıçta açık) |
| `/settings recaps [channel] [weekly] [monthly] [time]` | Özetlerin kanalı, saati ve açık olup olmadığı. Vermediğin değişmez |
| `/settings timezone name` | `/stats` ve özetler için saat dilimi (başlangıçta `Europe/Istanbul`) |

**Haftalık ve aylık özet.** İkisi de açık gelir, ama **bir kanal seçilene kadar hiçbir yere yazılmaz**.
Kanalı `/settings recaps channel:#kanal` ile ya da panelde **Ayarlar → Özetler**'den seç. Günleri panelden
değişir, orada özeti önizleyebilir ve hemen gönderebilirsin.

- Haftalık özet son 7 günü, aylık özet biten ayı anlatır. Kimseyi etiketlemez.
- O dönemde hiç şarkı çalınmadıysa özet yazılmaz.
- Bot o saatte kapalıysa özet dönünce gider: haftalık 2, aylık 5 gün içinde. Daha geç kalırsa atlanır.
  Gönderilen, gönderilemeyen ve atlanan her özet loglarda yazar.

## Coolify'da kurulum

1. Discord Developer Portal'da botu oluştur ve `bot` ile `applications.commands` yetkileriyle
   sunucuna ekle. Kanalda görme, mesaj yazma, bağlanma ve konuşma izinleri gerekir. Ayrıcalıklı
   intent gerekmez.
2. Coolify'da bu depodan, `v2` dalıyla ve **Docker Compose** türünde bir kaynak oluştur.
3. Ortam değişkeni olarak `DISCORD_TOKEN` ekle.
4. Panel için alan adı ver ve deploy etmeden önce [korumasını](#paneli-koru) kur. Coolify'da
   `eca-bot` servisinin alan adı `https://bot.example.com:8080` gibi yazılır: sondaki `:8080`,
   Traefik'e kapsayıcıdaki portu söyler, tarayıcıda adres portsuz açılır.
5. Deploy et.

- GHCR paketi gizliyse sunucuda bir kez `docker login ghcr.io` gerekir ya da paket herkese açık
  yapılır.
- Aynı token ile iki bot çalıştırma: v1 açıkken denemek için ayrı bir test botu kullan.
- Dışarıya port açılmaz (compose dosyasında `ports` yoktur). Bot, Docker ağı içinde 8080'i dinler,
  Coolify'da verilen alan adından gelen istekleri Traefik oraya yönlendirir.
- `/health`, süreç yanıt verdiği sürece 200 döner, Discord'a bağlantı yokken de: Coolify'daki
  "Healthy" Discord hakkında bir şey söylemez. Bağlantının durumunu panel gösterir.
- Bütün veriler `eca-data` adlı volume'dadır ve deploy'lar arasında kalır.

## Web paneli

Coolify'da verilen alan adında açılır, telefonda da kullanılır.

- Şarkı adı ya da linkle çalma, duraklatma, geçme, sarma, ses, döngü, filtre; kuyruğu sıralama,
  karıştırma, temizleme; botu bir ses kanalına çağırma ve çıkarma
- Arama ve **Keşfet** (YouTube Music): en üstte sunucunun dinlediklerine göre öneriler,
  günde bir yenilenir
- **Listeler** (müzik klasörü, ortak favoriler ve autoplay engelleri de oradadır) ve **Geçmiş**
- **İstatistik** ve çalan şarkının sözleri
- **Loglar**, botun o an yaptığı işler ve son hata
- **Ayarlar**: geçiş, ses eşitleme, autoplay, ayrılma, kart ve uyarı kanalları, özetler,
  saat dilimi, logların kaç gün saklanacağı (başlangıçta 14) ve YouTube çerezi

Panelden yönetenin ses kanalında olması gerekmez. Bot kanalda değilken şarkı eklenirse ve yalnızca bir
ses kanalında insan varsa oraya girer. Yoksa şarkı kuyrukta bekler, kanalı panelden seçersin.

### Paneli koru

**Panelin kendi giriş ekranı yoktur: adrese ulaşabilen herkes botu yönetir.** Alan adını mutlaka
[Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/policies/access/) arkasına al
ya da yalnızca VPN'den ulaşılır yap. Korumasız bir panelde yabancı biri müziği açıp durdurabilir,
botu ses kanallarına sokabilir, listeleri silebilir, ayarları değiştirebilir (Discord'daki "Sunucuyu
Yönet" şartı panelde yoktur), geçmişi ve logları içlerindeki adlarla okuyabilir ve YouTube çerezinin
yerine kendi dosyasını koyabilir. Çerezin içeriği panelde gösterilmez.

Access yalnızca Cloudflare üzerinden gelen istekleri durdurur. Sunucuya Cloudflare'i atlayarak,
doğrudan ulaşılabiliyorsa panel yine açıktır; bunu güvenlik duvarıyla ya da Cloudflare Tunnel ile
kapat.

Panelden şarkı ekleyenin adı, Cloudflare Access'in gönderdiği e-postanın `@` öncesidir; e-posta
gelmezse "Panel" yazar. Adresin tamamı saklanmaz. Bu ad yalnızca gösterim içindir, yetki vermez ve
doğrulanmaz.

## Veri klasörü

`DATA_DIR`, imajda `/app/data`. Coolify'da uygulamanın **Files** sayfasındaki `data` klasörüdür.

| Ad | İçinde ne var |
|---|---|
| `eca.db` | Ayarlar, kuyruk, listeler, geçmiş ve olaylar. Yanındaki `eca.db-wal` ve `eca.db-shm` onun parçasıdır |
| `eca.db.before-2`, `eca.db.before-3` | Veritabanının yapısı değişirken alınan kopyalar |
| `cookies.txt` | YouTube çerezi, isteğe bağlı |
| `music/` | Kendi müzik dosyaların ve `download` ile kaydedilenler |
| `v1/` | Yalnızca eski botun verisini almak için, klasörü sen açarsın |

### YouTube çerezi ve uyarılar

Çerezleri Firefox'ta ya da gizli bir pencerede, YouTube'da oturum açıkken Netscape biçiminde
(`cookies.txt`) dışa aktar. Sonra oturumdan çıkmadan pencereyi kapat: açık kalırsa YouTube çerezleri
yeniler, dosya eskir. Yeniden başlatma gerekmez.

**Panelden yükle:** Ayarlar → YouTube çerezi. En fazla 1 MB. Oturum bilgisi olmayan ya da okunamayan
dosya alınmaz. Bot yeni dosyayı hemen dener ve sonucu yazar. YouTube onu geçersiz sayarsa dosya geri
alınır ve eskisi kullanılır (eskisi yoksa ya da o da geçersiz biliniyorsa yenisi kalır). Deneme
sonuç vermezse yeni dosya kullanılır ve bot sonra yine dener.

**İkinci yol:** dosyayı Coolify'dan `data` klasörüne yükle. Bot iki dakika içinde kendisi kullanır ve
çalışıp çalışmadığını Discord'a yazar. Bu yolda eskisine geri dönmez.

Çerezler hesabının oturumudur, dosyayı kimseyle paylaşma. Bot içeriğini hiçbir yerde göstermez.

Çerez geçersiz olursa ya da YouTube botu engellerse bot uyarır, aynı sorun için günde en fazla bir kez.
Uyarının nereye gideceğini ve kimin etiketleneceğini `/settings alerts channel:#kanal user:@kişi` ile
seç. Seçmezsen uyarı son komutun yazıldığı kanala gider ve kimse etiketlenmez. Bot o kanalı yeniden
başlayınca unutur ve uyarılar Discord'da biri komut kullanana kadar bekler, bu yüzden bir kanal seç.

### Kendi müzik dosyaların

Dosyaları alt klasör açmadan doğrudan `music/` içine koy: `.mp3`, `.wav`, `.ogg`, `.m4a` ya da
`.flac`. Yeniden başlatma gerekmez.

`/play` dosya adının tamamını ister: `Tarkan - Kuzu Kuzu.mp3` için `/play Tarkan - Kuzu Kuzu`. Uzantı,
büyük-küçük harf ve Türkçe harfler fark etmez. Yalnızca `kuzu kuzu` yazarsan YouTube'da aranır.

`/play … download:aç` ile kaydedilenler de buraya gelir; bot bitince `/play`'e yazacağın adı söyler.
2 saatten uzun şarkılar ve canlı yayınlar kaydedilmez, diskte en az 1 GB boş yer kalır. Bot kayıt
sürerken yeniden başlarsa o şarkı kaydedilmez ve haber de verilmez; `/play`'i yeniden yaz.

### YouTube değişince: yt-dlp güncellemesi

Her pazartesi GitHub yeni bir `yt-dlp` ya da `ytmusicapi` var mı diye bakar. Varsa testlerden geçirir,
`v2` dalına işler ve yeni imajı yayınlar (`refresh` iş akışı, elle de başlatılır). Bir denetim
geçmezse yayındaki `:v2` imajı değişmez. Sunucudaki bot kendiliğinden yenilenmez: Coolify'da
**Redeploy**'a bas.

GitHub bunu yalnızca deponun varsayılan dalında çalıştırır. Varsayılan dal `v2` olana ya da `v2` ona
birleşene kadar bu iş **çalışmaz**; o zamana dek `uv lock --upgrade-package yt-dlp` ile elle güncelle.

### Eski botun (v1) verisini almak

Sıra önemlidir:

1. Yeni sürümü kur ve bir kez açılmasını bekle: `music/` klasörünü doğru sahiple kendisi açar.
   (v1 aynı token'ı kullanıyorsa önce onu durdur.)
2. v1'i durdur, artık verisine bir şey eklenmesin.
3. v1'in `music/` klasöründeki MP3'leri, adlarını değiştirmeden, `music/` içine kopyala.
4. Sonra v1'in `data/stats.db` dosyasını `v1/stats.db` olarak, `playlists/` klasörünü de
   `v1/playlists/` olarak kopyala. Başka dosya gerekmez.
5. Botu yeniden başlat. Discord'a bağlanınca veriyi alır ve sonucu `/logs`'ta gösterir.

- Dosyaları sunucuda root olarak kopyaladıysan veri klasöründe `chown -R 1000:1000 music v1` çalıştır.
  Bot 1000 numaralı kullanıcıdır: ikisini de okuyabilmeli, `music/` içine yazabilmeli. Yazamazsa
  `download` çalışmaz.
- Bekleyen listeler ve bulunamayan MP3'lerin adları yalnızca kapsayıcının günlüğünde (Coolify'da
  **Logs**) yazar.
- Sonradan kopyaladığın parça bir sonraki açılışta alınır, alınmış olan ikinci kez eklenmez.
- Bir listenin MP3'lerinden bazıları o anda `music/` içinde yoksa liste onlarsız gelir ve bu kalıcıdır;
  sonra `/playlist add` ile ekleyebilirsin. Dosyalarının hiçbiri yoksa liste bekler, dosyalar gelince
  bir sonraki açılışta alınır.
- Aynı adda bir liste varsa eskisi `ad (v1)` olur. Listeler, bot birden çok sunucudaysa v1'in en çok
  kullanıldığı sunucuya gider.
- v1'in dosyaları yalnızca okunur, hiçbir zaman değiştirilmez.

### Önceki sürüme dönmek

Yayınlanan her imaj, commit'inin tam kimliğiyle de saklanır. Dönmek için `docker-compose.yaml`'daki
imajın sonunda `:v2` yerine o kimliği yaz ve deploy et.

**Bir önceki sürüm** (favoriler, sözler, istatistik sayfası ve özetler gelmeden önce):
`ba8a1ef6fbd6bf93f00978754fd6f71f87ddd740`. Bu sürüm yeni `eca.db` ile açılmaz: [aşağıdaki
adımları](#eski-veritabanını-geri-koymak) `eca.db.before-3` ile uygula.

**Web paneli gelmeden önceki sürüm:** `91fe3a201bd17cda283ead3af97df8dee2ee3652`. Bunda da
`eca.db.before-3` geri konur. Panel olmaz, çerez yalnızca `data` klasöründen verilir.
Eski sürüm loglardaki saklama süresi ayarını bilmez (14 gün kullanır) ve bildiği YouTube sorununu
unutup baştan başlayabilir.

**Müzik klasörü, listeler ve `/stats` gelmeden önceki sürüm:**
`f83ab2d40a9ed1fd24fd218b79affc19b859ab8d`. Bunda da `eca.db.before-3` geri konur.

**Aşama 2'den önceki sürüm:** `818a8b4c77b348bb4d29e884eff3d64ca68d56c5`. Bunda `eca.db.before-2`
geri konur.

#### Eski veritabanını geri koymak

Kopyanın alındığı günden sonraki ayarlar, listeler, favoriler ve geçmiş kaybolur.

1. Botu durdur.
2. `eca.db` dosyasını, varsa `eca.db-wal` ve `eca.db-shm` ile birlikte başka bir klasöre taşı. Geride
   kalırlarsa eski veritabanını bozabilirler.
3. Yukarıda adı geçen kopyanın (`eca.db.before-3` ya da `eca.db.before-2`) adını `eca.db` yap.
   Kopyalama, taşı: bot, o adda bir dosya dururken sonraki yükseltmede yeni kopya almaz.
4. İmajın kimliğini yukarıdaki gibi değiştir ve deploy et.

## Ortam değişkenleri

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `DISCORD_TOKEN` | – | Zorunlu |
| `POT_PROVIDER_BASE_URL` | boş | PO token servisinin adresi; boşsa kullanılmaz |
| `DATA_DIR` | `data` | Veri klasörü; imajda `/app/data` |
| `PORT` | `8080` | Web sunucusunun portu (panel ve `/health`) |

Compose dosyası yalnızca ilk ikisini bota iletir.

## Yerelde deneme

`.env.example` dosyasını `.env` adıyla kopyala ve token'ı yaz. `.env` dosyası git'e de imaja da
girmez.

```sh
docker build -t eca-bot:local .
docker run --rm --init --env-file .env eca-bot:local
```

Bu komut port yayınlamaz. Paneli de açmak için `-p 127.0.0.1:8080:8080` ekle ve
`http://127.0.0.1:8080` adresine git.

Testler ve biçim denetimi ([uv](https://docs.astral.sh/uv/) gerekir; FFmpeg, Deno ve token
gerekmez):

```sh
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

Panel `panel/` içindedir ve Node 26 gerekir (imaj ve CI 26.13.1 kullanır). İmaj derlenirken
kurulur, depoda derlenmiş hâli yoktur.

```sh
cd panel
npm ci --ignore-scripts
npm run build              # botun ve panel_demo'nun gösterdiği sayfa
npm run dev                # ya da: değişiklikleri hemen gösteren geliştirme sunucusu
npm run check && npm test  # denetimler
```

`npm run dev` sayfayı kendi adresinde açar (adresi terminale yazar) ve istekleri 8080'de çalışan bota
ya da `panel_demo`'ya iletir. Token gerekmeden denemek için aşağıdaki `panel_demo`'yu kullan.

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

**panel_demo:** paneli Discord, token ve ağ olmadan, uydurma şarkılarla açar. Gerçek web sunucusu
`http://127.0.0.1:8080` adresinde çalışır ve yalnızca bu bilgisayardan açılır. Sahneleri ve tuşları
dosyanın başında yazar.

```bash
uv run python tools/panel_demo.py --scene trouble
```

**voicecheck:** bir ses kanalına girip 60 saniye boyunca test tonu çalar.

```sh
docker build -f tools/voicecheck.Dockerfile -t eca-voicecheck tools
docker run --rm --env-file .env -e VOICE_CHANNEL_ID=<kanal kimliği> eca-voicecheck
```
