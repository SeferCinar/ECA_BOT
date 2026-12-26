# Aşama 0–1: Yazım sırasında alınan kararlar

Bunlar tasarımda açık kalan ya da yazarken ortaya çıkan noktalardı ve kullanıcıya sorulmadan karara
bağlandı. Beğenilmeyen değiştirilebilir; sağdaki sütun bunun neye mal olacağını söyler. "R" numarası
çalışma günlüğündeki kayıttır.

## Kullanırken fark edilenler

| Karar | Neden | Değiştirmek istersek |
|---|---|---|
| Bot kanalda değilken kuyruğu ve ayarları (`/clear`, `/loop` …) herkes değiştirebilir (R29) | `/leave` kuyruğu koruyor, sonradan temizlenebilmeli | Tek koşul |
| `1:75` gibi süreler reddedilir; v1 2:15 sayıyordu (R28) | Çoğunlukla yazım hatası | Tek koşul |
| Hızlı art arda eklenen şarkılar yazılma sırasıyla kuyruğa girer; yavaş arama arkasındaki linki bekletir (R27) | Tasarım Bölüm 5 | Komut katmanında küçük değişiklik |
| Üç şarkı üst üste çalınamazsa üçü de kuyruğa geri konur; kaldırılmış veya gizli olanlar konmaz (son inceleme) | YouTube'a ulaşılamadığında kuyruk eriyordu | Tek kural |
| Çalınamayan şarkının nedeni, sonraki şarkı bitene kadar kartta kalır (R39) | Sonraki şarkı hızlı başlayınca neden hiç görünmüyordu | Tek kural |
| Ses bağlantısı bozulursa şarkı "çalınamadı" sayılmaz, kuyruk korunur (R19, R21) | Suç şarkıda değil; `/join` ya da `/play` ile sürer | Çalarda küçük değişiklik |
| Yeniden deneme hakkı ve hata sayacı 30 saniye dinlendikten sonra sıfırlanır (R21) | Tek kopma uzun şarkıyı bitirmesin | Tek sayı |
| Kesintiden sonra kuyruktaki otomatik (autoplay) şarkılar, kullanıcı şarkısı bekliyorsa geri konmaz (son inceleme) | Kullanıcının autoplay kararı | Tek kural |
| YouTube dışındaki linkler kanalda `?` sonrası olmadan gösterilir (R31), veritabanında tam durur (R24) | O kısımda gizli anahtar olabilir; tekrar çalmak için tamı gerekir | Gösterim kuralı |

## Kayıtlar ve loglar

| Karar | Neden | Değiştirmek istersek |
|---|---|---|
| Hiç ses çıkmayan şarkı geçmişe yazılmaz, yalnızca olaylarda görünür (R17, R23) | İstatistik doğru kalsın | Tek koşul |
| Reddedilen komutlar, `/join` ve `/leave` de kişiyle birlikte loglanır (R30, R32) | "Neden eklenmedi" görünsün | – |
| Çerezin geçersiz olduğu yt-dlp uyarısından anlaşılır ve ayrı bir olay olur (R11) | Aşama 2'deki çerez uyarısı buna dayanacak | Olay adı |
| Bozuk veritabanı silinmez, kenara alınır ve yenisiyle açılır; daha yeni sürümün dosyasında bot açılmaz (R33) | Veri kaybolmasın | Açılış kuralı |
| Hata ayrıntıları logda birden çok satır olabilir (R36) | Okunabilirlik | Biçimlendirme |

## Teknik

| Karar | Neden | Değiştirmek istersek |
|---|---|---|
| YouTube'a önce `visionos` istemcisiyle sorulur, her ses adresi çalmadan önce denenir (R7) | Bu bilgisayarda varsayılan istemcinin adresleri çoğunlukla 403 verdi, `visionos` 15/15 çalıştı | İki denemenin sırası |
| Adres denemesi şarkının tamamını ister, sakat adreste `visionos`'a en çok 4 kez sorulur | YouTube bazı adreslerin yalnızca başını açıyor (256 KB evet, 1 MB hayır); 2 baytlık deneme bunu göremiyordu, yukarıdaki 15/15 de o denemeyle ölçülmüştü | Tek istek başlığı ve bir sayı |
| Varsayılan istemcilerin adresleri açılana dek, en çok 8 sn beklenir | YouTube bu adresleri verdikten birkaç saniye sonra açıyor (`available_at`); ilk satırdaki 403'lerin nedeni buydu, adresler bozuk değildi | Bir döngü ve bir sayı |
| Biri şarkıyı beklerken ilk adres sakat çıkarsa kalan yollar aynı anda denenir; önceden hazırlanan şarkılarda sırayla | Sunucuda 16 yanıtın 8'i sakattı, sırayla denemek 20 sn'yi buluyordu; hep aynı anda sormak boşuna istek olurdu | Bir parametre (`hurry`) |
| PO token servisi kurulmaz (R35; R1'deki "ölçülene kadar kalsın" kararının yerine) | `visionos` gerek duymuyor | Bir ortam değişkeni ve bir servis |
| Ses kütüphanesi disnake (R1) | Gerçek ses denemesi beklenmedi | `discord_ui/` yeniden yazılır |
| FFmpeg ayrı bir iş parçacığında okunur (R14) | Takılan bir şarkı botu dondurmasın | – |
| Aynı şarkı için tek YouTube isteği (R25); önceden hazırlanan şarkının önceliği aynı kalır (R22) | Gereksiz istek olmasın | İstemcide tek yöntem |
| Linkler iç ağ adresleri için denetlenir; yönlendirmeler denetlenmez (R24, R38) | Bot az kişinin kullanımında | Yönlendirmeleri de izlemek |
| Veriler adlandırılmış bir Docker volume'unda durur (R34) | Bot root olmadan çalışıyor | Compose'da bir satır |
| Son inceleme en pahalı modelle değil, Opus ile yapıldı (R37) | Kullanım sınırına bir kez ulaşılmıştı | Bir inceleme daha |

Kalanlar yalnızca kodun iç düzeni ve iş sırasıyla ilgiliydi (R2–R6, R8–R10, R12, R13, R15, R16, R18,
R20, R26), davranışı etkileyen bir sonuçları yok.

## Ertelenen küçük noktalar

**Aşama 2'de yapılacaktı**
- `player.py`'nin bölünmesi: yapıldı. Çıkışa bağlanma `connection.py`'ye, ses yükleme `loads.py`'ye
  taşındı. Açık kalan: yeni özelliklerle dosya yine 791 satır.
- Yazılamayan tek satırın bütün log yazımını durdurması: çözüldü. O satır atlanır ve loga yazılır,
  diğerleri kaydedilir.
- Gizli bilgilerin alan adına göre ayıklanması: veritabanında yapıldı, `cookie`, `token`, `headers` gibi
  alanların değeri hiç yazılmaz. Açık kalan: kapsayıcının logu hâlâ yalnızca metne göre ayıklanıyor.
- Discord yeni oturum açınca kanala dönme: yapıldı (`returning.py`), yeniden başlatmayla aynı kurallarla.
  Discord'da denenmesi Aşama 2'nin kabul denemesine kaldı.

**Şimdilik böyle kalıyor**
- Şarkılar üst üste hata verirken autoplay kapatılırsa, geri konan autoplay şarkıları kuyrukta kalır.
- Kuyrukta sırası gelen, önceden hazırlanmakta olan şarkının işi öne alınmaz.
- Botun ilk saniyesinde gelen kapanma isteği 0 dışında bir kodla biter; o sırada açık veri yoktur.
- 8 saniyelik kapanış sınırı bot tamamen donmuşsa işlemez, Docker 15 saniyede kapatır.
- `voicecheck` ve `netcheck` araçlarında birkaç açıklama eksiği var. Atma denemesinde bot 25–30.
  saniyede kanaldan atılmalı.
- Birkaç test ve dosya düzeni eksiği: başlangıç sırasında kapanma, değişmez veri sınıfları, filtre
  metinleri, uzun `test_startup.py`; işçinin boş yanıtı 45 saniyede zaman aşımına uğrar.
