# ECA-BOT v2 Tasarımı

**Tarih:** 2026-12-26
**Durum:** Onaylandı (2026-12-26)
**v1 referansı:** https://github.com/SeferCinar/ECA_BOT

İşaretler: **[İstek]** kullanıcının söylediği, **[Karar]** kullanıcı belirtmediği için tasarımda verilen karar. Kararların hepsi değiştirilebilir.

## 1. Amaç

Küçük bir grubun kullandığı Discord müzik botunu temiz bir yapıyla yeniden yazmak. v1'in iki temel derdi var: çalma arada takılıyor ve nedeni görülemiyor; ayrıca her değişiklik birkaç dosyaya birden dokunuyor.

### Hedefler

- Şarkı ekleme ve çalma güvenilir olsun. Sorun çıkınca nedeni panelde yazsın.
- Ayarlar kalıcı olsun, panelden ve Discord'dan değişsin.
- RAM, CPU ve disk kullanımı düşük kalsın.
- Güncel kütüphaneler kullanılsın, eski sürüme sabitlenme olmasın.
- Coolify'da redeploy kısa sürsün.
- Panel daha kullanışlı ve daha güzel olsun.

### Kapsam dışı

- WARP, tarayıcı eklentisi, `BOT_PREFIX`, playlist sahipliği ve editörlük, panel token'ı. **[İstek]**
- Herkese açık, çok sunuculu bir bot servisi. Veri modeli sunucu başına ayrılır, ama tasarım tek sunucuya göre yapılır.
- `/sync`: komutlar açılışta otomatik eşitlenir. **[Karar]**

### Başarısızlık sayılacak durumlar

- Bir şarkının sessizce kaybolması veya sebepsiz atlanması.
- v1'den daha fazla kaynak kullanması.
- Bir kuralın yine birden çok yerde yazılması.

## 2. Değerlendirilen yaklaşımlar

| Yaklaşım | Artı | Eksi | Sonuç |
|---|---|---|---|
| **Python'da temiz yeniden yazım** | Tek ana süreç; v1'in iyi parçaları taşınır; crossfade bizde kalır | Çalma mantığı bizim sorumluluğumuzda | **Seçildi [İstek]** |
| Lavalink | Olgun, yaygın | Ayrı Java süreci; resmi SSS en az 512 MB RAM diyor; hazır crossfade'e güvenemeyiz | Elendi |
| v1'i parça parça düzeltmek | Bot hep ayakta | Karışık yapı uzun süre yaşar | Elendi |

### Olgun proje araştırması (2026-12-26)

| Aday | Bulgu | Karar |
|---|---|---|
| **disnake 2.12.2** | Aktif geliştiriliyor. Ses şifrelemesi için Discord'un resmi `libdave` kütüphanesini kullanan `dave.py` 1.x'e bağlı. Python 3.10–3.14 destekliyor | **Seçildi** |
| discord.py 2.7.1 | Son sürüm Mart 2026. davey 0.2 desteği hâlâ birleşmemiş bir PR ([#10548](https://github.com/Rapptz/discord.py/pull/10548)); v1'i davey 0.1.7'ye mahkûm eden durum bu | Yedek |
| py-cord 2.8.1 | davey 0.x'e bağlı, Python 3.15 yok | Elendi |
| NodeLink | Lavalink'e hafif alternatif, ama yine ayrı bir Node süreci ve küçük bir topluluk | Elendi |
| songbird | Hafif ve hızlı, ama Rust; botun Python dışına taşınması gerekir | Elendi |

disnake, discord.py'nin çatallanmış bir sürümüdür; mikser gibi parçalar küçük değişikliklerle taşınır. Sesin gerçekten duyulduğu Aşama 0'da denenir. Çalışmazsa yedek discord.py + davey 0.1.7'dir.

## 3. Teknoloji

| Alan | Seçim **[Karar]** | Neden |
|---|---|---|
| Dil | Python 3.14 | disnake'in desteklediği en yeni sürüm |
| Discord | disnake + dave.py | Yukarıda |
| Ses | FFmpeg + v1'in mikseri, `audioop-lts` | numpy'ye göre çok daha küçük |
| YouTube | `yt-dlp[default]` + Deno | `[default]` gereken `yt-dlp-ejs` paketini kurar. v1'deki Node 20, yt-dlp'nin istediği en düşük sürümün (22) altında |
| YT Music | ytmusicapi | v1'den taşınır |
| Web sunucusu | `aiohttp.web` | disnake zaten aiohttp getiriyor; FastAPI, uvicorn ve pydantic gerekmez |
| Panel | Svelte 5 + Vite | Derlenince statik dosya olur; sunucuda Node çalışmaz |
| Veritabanı | SQLite (WAL), standart `sqlite3` | Aşağıda |

**SQLite yeterli mi?** Evet. Yük, şarkı başına birkaç yazma ve ara sıra okuma. PostgreSQL gibi bir sunucu ayrı süreç ve RAM ister, bu ölçekte fark edilir hız kazandırmaz.

## 4. Mimari

```
 Discord komutları   Kart butonları   Web paneli
          \               |               /
           +------ Komut katmanı --------+     kurallar yalnızca burada
                          |
        +-----------------+------------------+
        |                 |                  |
      Çalar          Playlist'ler         Ayarlar
   (durum makinesi)       |                  |
        |                 +---- SQLite ------+
        |                          |
   Ses motoru                 Olay kaydı ----> panel (canlı), loglar
 (FFmpeg + mikser)
        |
   YouTube işçisi (ayrı süreç: yt-dlp, ytmusicapi)
```

### Modüller

```
eca_bot/
  main.py            açılış ve kapanış
  core/
    commands.py      komut katmanı: play, skip, seek, ...
    errors.py        kullanıcıya gösterilecek hatalar
    events.py        olay yayını
  player/
    player.py        durum makinesi
    queue.py         kuyruk, döngü, geçmiş (saf mantık, Discord'suz)
    audio.py         FFmpeg kaynağı
    mixer.py         crossfade (v1'den)
    autoplay.py
  youtube/
    client.py        işçiyle konuşan taraf
    worker.py        yt-dlp ve ytmusicapi
    health.py        cookie ve erişim sağlığı
  storage/           şema, geçişler, sorgular
  discord_ui/        komutlar, kart, özetler
  web/               API, canlı bağlantı, statik dosyalar
panel/               Svelte kaynağı
tests/
```

Kurallar:

- Çalar ve kuyruk Discord'u tanımaz, mesaj göndermez. Sonuç döndürür veya hata fırlatır; metni arayüzler yazar.
- Komut katmanı her işlemde kimin, nereden yaptığını (`discord`, `card`, `web`, `system`) alır ve olay olarak kaydeder.
- Panel, değişiklik oldukça bilgi alır; v1'deki 1,5 saniyede bir gönderme kalkar. İlerleme çubuğunu tarayıcı kendi hesaplar.

## 5. Güvenilir çalma

### Durum makinesi

Çalarda aynı anda tek durum vardır: `boşta`, `hazırlanıyor`, `çalıyor`, `duraklatıldı`, `yeniden bağlanıyor`. v1'deki bayrakların yerini bu alır. Komutlar sunucu başına tek bir sıradan geçer; böylece aynı anda gelen iki komut birbirini bozamaz.

`çalıyor` durumuna ancak ilk ses verisi geldikten sonra geçilir.

### Şarkının yolu

1. Eklenen şarkı **hemen** kuyruğa girer. Bilinmiyorsa başlığı arkadan tamamlanır.
2. Çalmadan önce ses adresi alınır. Sıradaki şarkınınki önceden hazırlanır.
3. FFmpeg başlar, ilk ses beklenir (en fazla 15 sn).
4. Şarkı biter; beklenen süreyle karşılaştırılır.

### Hata davranışı

| Durum | Davranış |
|---|---|
| Adres alınamadı veya ses başlamadı | Yeni adresle bir kez daha denenir |
| İkinci deneme de başarısız | Şarkı "çalınamadı" diye işaretlenir, nedeni karta ve panele yazılır, sıradakine geçilir |
| Şarkı ortada koptu (süresinden 10 sn+ erken) | Kaldığı yerden yeni adresle bir kez sürdürülür |
| Arka arkaya 3 şarkı başarısız | Çalma durur, kuyruk **korunur**, uyarı gönderilir |
| YouTube işçisi 45 sn yanıt vermedi | İşçi kapatılıp yeniden başlatılır |
| Ses bağlantısı koptu | 60 sn boyunca yeniden bağlanma denenir, kuyruk korunur |
| Bot elle kanaldan atıldı | Durur, kuyruk korunur |
| Duraklatılmışken şarkı eklendi | Kuyruğa girer; yanıt "duraklatılmış, devam için ▶" der |

FFmpeg'in hata çıktısı artık okunur ve kaydedilir. v1'de atılıyordu; sessiz atlamaların görünmemesinin nedeni buydu.

### YouTube işçisi

yt-dlp ayrı bir süreçte çalışır. Takılırsa öldürülebilir ve yoğun işlemi ses akışını bölmez. İlk ihtiyaçta başlar, 10 dakika boş kalınca kapanır ve belleği bırakır. Aynı anda en fazla iki iş yapar; çalacak şarkı her zaman önceliklidir.

### Yeniden başlatma

Kuyruk, çalan şarkı, konum ve kanal saklanır. Kuyruk değiştikçe, konum 15 saniyede bir ve düzgün kapanışta yazılır. Bot 30 dakika içinde dönerse ve kanalda biri varsa kaldığı yerden devam eder. Daha uzun sürerse kuyruğu korur ama kendiliğinden çalmaz.

## 6. Özellikler

### v1'den korunanlar

Çalma komutları, seek, döngü, filtreler, crossfade, ses eşitleme, autoplay, yerel kütüphane, MP3 indirme, "şimdi çalıyor" kartı, bot durumu, boş kanaldan ayrılma, istatistik, YT Music göz atma.

### Değişenler

- **Kart:** Şarkıcı adı ayrı satırda görünür. Kaynak sırası: YT Music sanatçısı, yt-dlp sanatçı bilgisi, kanal adı (" - Topic" eki silinir). **[İstek]**
- **`/play`:** Link, dosya adı veya düz metin alır. Yazarken geçmişten, favorilerden ve playlist'lerden öneri gelir. Öneri seçilmezse YT Music'teki ilk sonuç çalınır. **[Karar]**
- **`/settings`:** Sunucuyu yönetme yetkisi ister; bu, Discord'un sunucu ayarlarından değiştirilebilir. Diğer komutlar herkese açıktır. **[Karar]**

### Playlist'ler [İstek]

| Tür | Davranış |
|---|---|
| **Kayıtlı liste** | Şarkılar botta tutulur. Panelden düzenlenir, YouTube'dan aktarılabilir |
| **Bağlı liste** | Yalnızca YouTube / YT Music linki tutulur. Çalınınca güncel içerik çekilir |
| **Sadece kuyruğa ekle** | Link hiçbir yere kaydedilmez, şarkıları mevcut kuyruğa girer |

Üçü de panelde ve Discord'da vardır. Bir listeden en fazla 500 şarkı alınır **[Karar]**. Herkese açık olmayan listeler cookie ile denenir. Bağlı liste o an açılamazsa hata gösterilir; eski bir kopya çalınmaz. Sahiplik yoktur, herkes düzenler.

### Geçmiş, favoriler, engelleme

- **Geçmiş:** `/history` ve panelde aranabilir liste. Şarkı tek tıkla yeniden eklenir. **[İstek]**
- **Favoriler:** Kartta ❤️. Discord'da kişiye özeldir; panelden eklenenler ortak favorilere girer.
- **Autoplay ve kullanıcı şarkısı:** Kullanıcı şarkı eklediğinde sırada bekleyen autoplay şarkısı kuyruktan kalkar ve eski öneriler atılır. Autoplay, kullanıcının eklediği son şarkının bitmesine yakın o şarkıya göre yeniden arar. O an çalan autoplay şarkısı kesilmez.
- **Autoplay'de çalma:** Kartta 🚫. Şarkı autoplay'den çıkarılır, elle yine açılabilir. Liste panelden düzenlenir.

### Şarkı sözleri

`/lyrics` ve panelde. Önce YT Music, bulunamazsa LRCLIB (ücretsiz, anahtar gerektirmez). LRCLIB'e yalnızca şarkı ve sanatçı adı gider.

### İstatistik ve özetler [İstek]

- Panel sayfası: en çok çalınan şarkılar ve sanatçılar, en çok ekleyenler, geçilenler, saat/gün ısı haritası, zaman içindeki dinleme, autoplay oranı. Dönem seçilebilir.
- **Haftalık** (varsayılan pazar 21:00) ve **aylık** (ayın 1'i 21:00) özet. Kanal, gün ve saat ayarlanır.
- Unvanlar: Ayın DJ'i, Gece Kuşu, En Çok Geçilen Şarkı, Sabırsız (en çok geçen), Kaşif (en çok farklı şarkı), Takıntı (bir kişinin en çok tekrarladığı şarkı). Verisi yetersiz unvan yazılmaz.
- Panelde "önizle" ve "şimdi gönder" düğmeleri.
- Gönderilemeyen özet hata olarak loga düşer; kanal seçilmemişse panel bunu söyler. v1 bu durumda sessizce vazgeçiyordu.

"En çok geçen" için v2, şarkıyı kimin geçtiğini de kaydeder. Bu bilgi v1 verisinde yoktur.

## 7. Cookie ve YouTube uyarıları [İstek]

Kontrol iki yoldan yapılır: her YouTube hatası sınıflandırılır (cookie geçersiz, bot kontrolü, IP engeli, video yok, ağ) ve günde bir kez bilinen bir videoyla deneme yapılır.

Sorun bulununca:

- Panelin her sayfasında, düzelene kadar kalan bir uyarı şeridi.
- Seçilen Discord kanalına mesaj; istenirse bir kişi etiketlenir. Aynı sorun için günde en fazla bir kez.
- Düzelince "çözüldü" mesajı.

Yeni `cookies.txt` panelden yüklenir, denenir ve çalışıyorsa hemen kullanılır; redeploy gerekmez. Cookie içeriği panelde gösterilmez, loga yazılmaz.

## 8. Ayarlar [İstek]

SQLite'ta tutulur, değişince yeniden başlatmadan uygulanır. Panelde hepsi, `/settings` ile en sık kullanılanlar değişir.

| Grup | Ayarlar |
|---|---|
| Çalma | ses, crossfade, ses eşitleme, autoplay, döngü, filtre |
| Kanal | boş kalınca ayrılma süresi, ayrılma mesajı ve kanalı, kart kanalı |
| Özetler | haftalık/aylık açık mı, kanal, gün, saat, saat dilimi |
| Uyarılar | kanal, etiketlenecek kişi |
| Bakım | log saklama süresi, proxy adresi (boş) |

Ortam değişkeni olarak yalnızca `DISCORD_TOKEN` zorunludur. `DATA_DIR` varsayılanlıdır. `POT_PROVIDER_BASE_URL` boştur; boşken PO token servisi kullanılmaz.

## 9. Panel

```
+----------+--------------------------------------+-----------------+
| Çal      |  [uyarı şeridi: cookie geçersiz]     |  Kuyruk (12)    |
| Keşfet   |                                      |  1. Şarkı  ⋮    |
| Listeler |   Seçili sayfa                       |  2. Şarkı  ⋮    |
| Geçmiş   |                                      |  ...            |
| İstatist.|                                      |-----------------|
| Loglar   |                                      |  Şu an yapılan  |
| Ayarlar  |                                      |  ⟳ adres alınıyor|
+----------+--------------------------------------+-----------------+
| kapak  Şarkı / Sanatçı    ⏮ ⏯ ⏭   ----o------   ses  döngü  📻  |
+-------------------------------------------------------------------+
```

- **Çalar çubuğu** her sayfada altta durur. **Tek arama kutusu** link, playlist linki ve metin kabul eder.
- **Şu an yapılan:** süren işler, geçen süre ve son hata. **[İstek]**
- **Loglar:** düzeye, işleme ve şarkıya göre süzme. Bir şarkının ekleme, adres alma, çalma ve bitiş adımları birlikte görünür. **[İstek]**
- Telefonda da kullanılır; kenar sütunları açılır panele döner.
- Görsel tarz (renk, tipografi, kapak kullanımı) Aşama 3'ün başında 2–3 taslak arasından kullanıcı tarafından seçilir.

### Erişim

Panelde giriş yoktur; koruma Cloudflare Access ve VPN'dedir **[İstek]**. Adrese ulaşabilen herkes botu yönetebilir. İki küçük önlem alınır **[Karar]**: değişiklik yapan istekler yalnızca panelin kendi adresinden kabul edilir ve Cloudflare'in eklediği kullanıcı e-postası varsa "ekleyen" adı buradan gösterilir (yetki için kullanılmaz).

## 10. Veri

Tek dosya: `/app/data/eca.db`.

| Tablo | İçerik |
|---|---|
| `tracks` | kaynak kimliği, başlık, sanatçı, süre, kapak |
| `plays` | şarkı, ekleyen, geçen, dinlenen süre, bitiş nedeni, zaman |
| `queue_items`, `player_state` | yeniden başlatma için |
| `playlists`, `playlist_items` | kayıtlı ve bağlı listeler |
| `favorites`, `autoplay_blocks` | |
| `settings` | sunucu + anahtar + değer |
| `events` | loglar; işlem kimliğiyle gruplanır |

Loglar varsayılan 14 gün ve en fazla 50.000 satır tutulur, toplu yazılır. Önemli olaylar Coolify loglarında da görünür. Token ve cookie loga yazılmaz.

**v1'den geçiş:** İlk açılışta `playlists/*.json` ve `data/stats.db` bir kez içe aktarılır. Asıl dosyalara dokunulmaz. Diskte bulunamayan şarkılar atlanır ve loga yazılır.

## 11. Ağ ve dağıtım

- **WARP kalkar.** Compose'da bota DNS olarak `1.1.1.1` ve `1.0.0.1` verilir. **[İstek]**
- **Port açılmaz.** Yalnızca Docker ağı içinde 8080 dinlenir; Coolify'da alan adı bu porta bağlanır, Traefik yönlendirir. **[İstek]**
- **İmaj** GitHub Actions'ta derlenip GHCR'a konur, Coolify yalnızca indirir. v1'de sunucu Node ve sistem paketlerini kendisi kuruyor, bot da WARP'ın hazır olmasını bekliyordu.
- **yt-dlp güncel kalır:** haftalık otomatik derleme en son sürümü alır; testler geçerse yayınlanır. Bağımlılıklar kilit dosyasıyla sabitlenir ve düzenli güncellenir.
- **`pot-provider`** Aşama 0'daki ölçüm gerekli gösterirse kalır, yoksa çıkarılır.

### Bilinen riskler

1. **DNS yetmeyebilir.** Engel yalnızca DNS'teyse çözüm çalışır. Sağlayıcı bağlantının kendisini de engelliyorsa çalışmaz. Aşama 0'da sunucuda denenir.
2. **YouTube, WARP'sız denenmedi.** WARP YouTube için eklenmedi (v1 dokümanındaki açıklama hatalı), ama v1'de YouTube trafiği de ondan geçiyordu. Sunucunun kendi IP'siyle çalıştığı aynı aşamada doğrulanır. Gerekirse yalnızca YouTube trafiği için proxy ayarı vardır; adres alma ve ses akışı aynı proxy'den geçer.

## 12. Kaynak hedefleri

Bunlar ölçüm değil, hedeftir. Aşama 0'da v1 ölçülür, her aşama sonunda karşılaştırılır.

| Ölçü | Hedef |
|---|---|
| Boşta RAM (bot) | 120 MB altı |
| Çalarken CPU | bir çekirdeğin %10'undan az |
| İmaj boyutu | 500 MB altı |
| Redeploy | 1 dakikadan kısa |

## 13. Test

- Kuyruk, durum makinesi, özetler ve ayarlar Discord'suz test edilir.
- Bölüm 5'teki hata tablosunun her satırı için test yazılır; sahte YouTube işçisi ve sahte ses kaynağı kullanılır.
- Mikser testleri v1'den taşınır.
- Her aşama, ayrı bir test botuyla gerçek ses kanalında dinlenerek bitirilir.

## 14. Aşamalar

v2, mevcut repoda ayrı bir `v2` dalında geliştirilir **[Karar]**; v1 geçişe kadar çalışmaya devam eder. Her aşamanın kendi uygulama planı olur.

| Aşama | İçerik | Bitti sayılması için |
|---|---|---|
| **0. Doğrulama** | Sunucuda WARP'sız Discord ve YouTube denemesi; disnake ile ses denemesi; v1 logları ve kaynak ölçümü | Riskler 1 ve 2 cevaplandı, ses duyuldu |
| **1. Çekirdek** | Çalar, kuyruk, işçi, veritabanı, temel komutlar, kart, loglar, CI ve dağıtım | Hata tablosu testleri geçiyor; bir akşam boyunca sorunsuz çalıyor |
| **2. Kalıcılık** | Ayarlar, playlist'ler, geçmiş, yeniden başlatmada devam, v1 aktarımı, cookie uyarısı (Discord) | v1'deki her özellik Discord'da var |
| **3. Panel** | Yeni arayüz, log ve durum ekranı, cookie yükleme | v1 panelinin yerini alıyor; **canlıya geçiş** |
| **4. Eğlence** | Özetler, unvanlar, istatistik sayfası, favoriler, engelleme, sözler, `/play` önerileri | Kapsamın tamamı bitti |

## 15. Uygulayıcıya bırakılanlar

Tablo sütunlarının ayrıntısı, API yolları, olay adları, mesaj metinleri (Türkçe ve v1 tonunda) ve panel bileşenlerinin bölünmesi.
