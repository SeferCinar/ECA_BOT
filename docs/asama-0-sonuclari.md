# Aşama 0 sonuçları

Boş hücreler henüz ölçülmedi.

## Ağ denemesi (sunucu, WARP'sız, DNS 1.1.1.1)

Geçici bir `python:3.14-slim` kapsayıcısında `tools/netcheck.py` ile yapılır. Kurulum:
`pip install "yt-dlp[default,deno]"`; PO token denemesi için ayrıca
`pip install bgutil-ytdlp-pot-provider`.

| Deneme | Tarih | `discord-api` / Discord `tls` | Not |
|---|---|---|---|
| Discord WARP'sız | 2026-12-26 | Bağlandı | `netcheck` çalıştırılmadı; v2 sunucuda WARP olmadan, DNS 1.1.1.1 ile Discord'a bağlandı. Ses geliyor (v2 ile denendi) |

YouTube denemesi iki videoda, varsayılan istemciyle ve `visionos` ile yapılır. Her hücreye
`yt-extract` / `yt-audio` sonucu yazılır (ör. `OK / 403`).

| Deneme | Tarih | `dQw4w9WgXcQ` varsayılan | `dQw4w9WgXcQ` visionos | `4wOLVrGHiIU` varsayılan | `4wOLVrGHiIU` visionos | Not (istemci, `pot-token`) |
|---|---|---|---|---|---|---|
| YouTube cookie'siz | | | | | | |
| YouTube cookie'li | | | | | | |
| YouTube PO token'lı | | | | | | |

## v1 ölçümü

| Ölçüm | Değer | Not |
|---|---|---|
| RAM (boşta) | | |
| RAM (çalarken) | | |
| CPU (boşta) | | |
| CPU (çalarken) | | |
| Son deploy süresi | 2 dk 5 sn | Son 9 başarılı dağıtım: 1:48–2:28, biri 5:55 (Coolify, 2026-12-26) |
| `yt-dlp` sürümü | | |
| `yt-dlp-ejs` sürümü | | |
| Node sürümü | | |
| Loglardaki sorunlar (takılma, `ERROR`, `403`, `Sign in`) | | |

## Ses denemesi

`tools/voicecheck.py`, `tools/voicecheck.Dockerfile` imajında çalıştırılır (komutlar betiğin başında).
Durum satırı 5 saniyede bir basılır.

| Deneme | Tarih | Sonuç | Not |
|---|---|---|---|
| 60 sn kesintisiz ses duyuldu | | | |
| 20. saniyede ton değişti (440 → 880 Hz) | | | |

| Sürüm | Değer |
|---|---|
| `disnake` | |
| `dave.py` | |
| `PyNaCl` | |
| Python | |
| FFmpeg | |
| opus yüklü mü / sürümü | |

Bot çalarken kanaldan atılır:

| Gözlem | Atılmadan önce | Atıldıktan hemen sonra | 60. saniyede | Kaçıncı saniyede değişti |
|---|---|---|---|---|
| `is_connected()` | | | | |
| `guild.voice_client` (bizim / `None`) | | | | |
| Üyenin ses kanalı | | | | |
| Kaynak okunuyor mu (kare sayacı) | | | | |
| `after` (çağrıldı mı, hata) | | | | |

| Karar | Değer | Gerekçe |
|---|---|---|
| Kütüphane (disnake / discord.py) | | |

## v2 ölçümü (Coolify)

| Ölçüm | Değer | Not |
|---|---|---|
| İlk deploy | 47 sn | İmaj ilk kez indirildi (179 MB) |
| Açılıştan Discord bağlantısına | yaklaşık 9 sn | Kapsayıcı 12:14:54'te başladı, bağlantı 12:15:03 |
| Yeniden deploy | 25 sn | İmaj sunucudaydı, yalnızca alan adı değişti (2026-12-26) |
| `/play` ile ilk ses arası | 8,8 sn | İlk şarkı: arama 4,3 sn, adres bulma 4,0 sn, başlatma 0,4 sn; çerezsiz, WARP'sız |
| Kartta sanatçı | görünüyor | Kullanıcı doğruladı (2026-12-26) |
| Çalarken bellek | 141 MB | Bot, FFmpeg ve YouTube işçisi birlikte (cgroup, 2026-12-26) |
| Çalarken CPU | bir çekirdeğin %21'i | 30 sn ortalama; **hedef %10'un altı, tutmadı**; sunucu işlemcisi i7-8550U |
| Bunun dağılımı | ses gönderme %18,3, FFmpeg %3, botun kalanı %1,1 | İkinci ölçüm, toplam %22,3 |
| Güncelleme deploy'u | 34 sn | Yeni imaj, ac4b076; GitHub derlemesi ayrıca 1 dk 40 sn |
| Boşta bellek | 54 MB | Yeni açılmış, YouTube işçisi kapalı; hedef 120 MB altı |
| Durdurduktan hemen sonra bellek | 127 MB | YouTube işçisi açık, 10 dk boş kalınca kapanır (09ceb01) |
| Boşta CPU | %0,2 | 30 sn, `/stop` sonrası (09ceb01) |
| Düzeltmeden sonra çalarken CPU | %13,1 | Ses gönderme %9,0, FFmpeg %3 civarı (ac4b076, 30 sn); **hedefin hâlâ üstünde** |
| Düzeltmeden sonra çalarken bellek | 141 MB | YouTube işçisi açık |
| İkinci şarkıda `/play` ile ses arası | 3,9 sn | Arama 0,7 sn, adres bulma 2,6 sn |

Yükün nedeni: disnake Opus'ta FEC'i açıyor, bu da müziği konuşma ağırlıklı karma kipte kodlatıyor.
Kapatınca kodlama Windows'ta 3,2'den 0,74'e, sessizlikte 2,04'ten 0,22'ye indi (çekirdek yüzdesi).
Düzeltme ac4b076 ile sunucuda: toplam %22,3'ten %13,1'e, ses gönderme %18,3'ten %9,0'a indi.

Kalan yük kesin açıklanmadı. Windows'ta aynı gönderme işi aralıksız %0,7-0,9, saniyede 50 kez uyanarak
%1,4 tuttu; dizüstü işlemcide düşük saat hızı bunu büyütüyor olabilir. DAVE şifrelemesi ölçülmedi.
Opus karmaşıklığını 9'dan 5'e indirmek kodlamayı yalnızca beşte bir azaltıyor, bu yüzden yapılmadı.

Sunucuda bir şarkı iki kez 403 aldı, üçüncüde açıldı; arada 6 sn sessizlik oldu (ac4b076).
Aynısı bu bilgisayarda da oluştu: o şarkının adreslerinin 10'da 5'i sakattı. Düzeltmeyle 10 denemenin 10'u çaldı.

`tools/playcheck.py` bu bilgisayarda iki turda da 25 adımın 25'ini geçti: komutlar, liste, link, geçiş,
otomatik çalma, bağlantı kopması. Discord'un kendisi (slash komutları, düğmeler, ses bağlantısı) bu denemede yok.

Discord'da denendi (9aeb386), hepsi çalıştı: ad, link ve 500 şarkılık liste ile `/play`, duraklatma, geçme, önceki,
döngü, karıştırma, `/seek`, `/filter`, kanaldan atma ve `/join`.
Bir şarkıda `visionos` üç kez sakat adres verdi, yedek yol açtı; ses 20 sn'de geldi. Bütün `visionos` adresleri
reddedilince eski kod 6 denemenin 0'ını, yenisi 6'sını açtı.

Sakat adreste bekleme, bu bilgisayarda, yedek yol sunucudaki gibi 11 sn sürecek biçimde yavaşlatılarak (3'er deneme):

| İlk kaç adres sakat | Sırayla | Aynı anda |
|---|---|---|
| 2 | 6,1–6,4 sn | 3,2–3,5 sn |
| 3 | 6,7–19,0 sn | 3,4–11,9 sn |
| 4 | 15,5–17,2 sn | 11,8–12,7 sn |

26 Aralık 14.01'de (UTC) YouTube hem sunucuyu hem bu bilgisayarı engelledi (429, "bot olmadığını kanıtla").
Büyük olasılıkla o gün buradan yapılan yoğun denemeler yüzünden; ikisi aynı internet bağlantısından çıkıyor olmalı.

Engel sunucuda 18 dakikadan kısa sürdü. Çerezli sürüm (df3d33f) Discord'da denendi, komuttan sese kadar:

| Durum | Süre |
|---|---|
| `/play`, aramayla | 7,7 sn (arama 3,9) |
| `/skip`, sıradaki şarkı hazır | 0,5 sn |
| `/skip`, hazır değil | 2,5 sn |
| `/skip`, autoplay yeni şarkı arıyor, ilk adres sakat | 6,6 sn |

Autoplay'in kendi seçtiği üç şarkı art arda çaldı. Beklerken iki ya da daha çok sakat adres hiç gelmedi,
çerezin işe yaradığı da henüz görülmedi.
