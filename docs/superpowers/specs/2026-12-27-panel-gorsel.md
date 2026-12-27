# Panelin görünümü: Kapak ışığı

**Tarih:** 2026-12-27
**Karar:** Kullanıcı üç taslaktan (Kaset, Kapak ışığı, Yayın akışı) Kapak ışığı'nı seçti ve Yayın akışı'ndan kuyruktaki başlama saatlerini istedi.

## Fikir

Çalan şarkının kapağı panelin ışığıdır: büyütülüp bulanıklaştırılmış hâli bütün panelin arkasında durur ve şarkıyla birlikte değişir. Cesaret buradadır; geri kalan her şey sakindir. Kutu, çerçeve ve gölge yığını yoktur; alanları yarı saydam örtüler ayırır.

## Renkler

| Ad | Koyu | Açık | Nerede |
|---|---|---|---|
| `--bg` | `#06211f` | `#dfe9e6` | kapak yokken ve kapağın altında |
| `--ink` | `#ffffff` | `#0c2522` | metin, etkin düğme, ilerleme |
| `--mute` | `#c3d6d2` | `#36544f` | ikincil metin |
| `--track` | `rgb(255 255 255 / .24)` | `rgb(12 37 34 / .2)` | çubukların boş kısmı, ayırıcı |
| `--veil` | `rgb(3 22 21 / .5)` | `rgb(255 255 255 / .62)` | kuyruk sütunu, çalar çubuğu, arama, düğmeler |
| `--bad` / `--warn` | `#ffb3a8` / `#ffcf8a` | `#8d1626` / `#7a3b00` | hata ve uyarı metni |
| Uyarı şeridi | `#ffd9a0` üstüne `#3d2000`, iki temada aynı | | |

Tema işletim sisteminden gelir, ayrı düğmesi yoktur. Bembeyaz ya da simsiyah bir kapakta da metin karşıtlığı en az 4,5:1 kalır: gerekirse örtü koyulaşır, metin rengi değişmez.

## Arka plan

Küçük boy kapak (en çok 320 px) panel boyutuna büyütülür: `blur(70px) saturate(1.25)`, koyuda %60, açıkta %55 opaklık. Şarkı değişince iki kapak 600 ms'de birbirine geçer; bunun dışında kendiliğinden hareket yoktur, `prefers-reduced-motion` varsa geçiş de olmaz. Kapaktan renk hesaplanmaz (başka sitedeki resmin pikselleri okunamaz, gerek de yoktur). Kapak yoksa ya da yüklenmezse yalnızca `--bg` görünür.

## Yazı

Instrument Sans (değişken, 400–700), panelin kendi dosyalarından; yedek `system-ui, sans-serif`. Çal sayfasında şarkı adı 50 px (telefonda 36 px) kalın, satır yüksekliği 1,02; uzun adlar en çok üç satır, sonra kısalır. Gövde 15 px, ikincil 14 px, en küçük 13 px. Süre ve saatlerde eşit genişlikte rakam. Hiçbir etiket büyük harfle yazılmaz.

## Yerleşim

- Bilgisayar: 168 px menü, içerik, 326 px kuyruk sütunu, altta 84 px çalar çubuğu. Menüde yalnızca metin; etkin sayfa kalın.
- Çal: solda 340 px kare kapak (geniş kapak ortadan kırpılır), sağında alta yaslı ad, sanatçı ve filtreler; altında şarkının adımları.
- Telefon: arama, uyarı, kapak, ad, kuyruk; altta küçük çalar çubuğu ve beş sekme (Çal, Keşfet, Listeler, Loglar, Diğer).
- Yuvarlaklık anlam taşır: kapaklar 6 px, düğme ve arama tam yuvarlak, sütunlar köşeli.
- Simgeler tek renk, dolu, satır içi SVG.

## Kuyrukta başlama saatleri

Her satırın sağında şarkının başlayacağı saat (`22:43`), altında süresi durur. Saat tarayıcının yerel saatidir ve tarayıcı hesaplar:

- çalan şarkının kalanı ile önceki şarkıların süreleri toplanır; filtre hızı (`rate`) ve şarkı geçişi (`crossfade`) hesaba katılır;
- yalnızca çalarken ve tek şarkı döngüsü kapalıyken görünür, aksi hâlde satırda yalnız süre kalır;
- süresi bilinmeyen (canlı yayın gibi) bir şarkıdan sonrakilerin saati yazılmaz.
