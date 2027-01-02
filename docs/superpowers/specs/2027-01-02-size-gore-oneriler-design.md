# Keşfet'te sunucuya göre öneriler

Onay: 2027-01-02 ("Evet, başla").

## Amaç
Keşfet bugün YouTube Music'in genel sayfasını gösteriyor, sunucunun dinledikleriyle ilgisi yok.
İstenen: YouTube Music'teki gibi, sunucuda genel olarak dinlenen şarkılara göre öneriler.

## Ne görünür
Keşfet'in en üstünde raflar, altında bugünkü genel öneriler:
- **Sizin için:** dinlenenlere benzeyen, son 30 günde çalınmamış en çok 24 şarkı. Birkaç kaynak şarkıya
  birden benzeyenler önde, bir sanatçıdan en çok 3 şarkı.
- **"… dinlediğiniz için":** en çok çalınan 3 şarkının her biri için en çok 12 şarkı.
- **Uzun zamandır çalmadıklarınız:** en az 2 kez çalınmış, 30 gündür çalınmamış en çok 12 şarkı.
Hiç şarkı çalınmamış sunucuda raflar hiç görünmez. Azı (4'ten az şarkı) olan raf gösterilmez.

## Kurallar
- Kaynak şarkılar son 30 günün çalınanları ve ortak favorilerdir. Puan: birinin eklediği çalma 3,
  autoplay'in çaldığı 1, geçilen -1, ortak favori +4. Böylece bot kendi seçtiklerini önerip durmaz.
- En çok 6 kaynak: en yüksek puanlı 3'ü, kalanı sonraki 12'den puana göre şansla. "Yenile" bu yüzden
  başka öneriler getirir. Bir sanatçıdan en çok 2 kaynak.
- Son 30 günde çalınanlar, 🚫 ile engellenenler ve sık geçilenler (en az 2 kez ve çalmaların yarısından
  çoğunda) önerilmez. Aynı ad ve sanatçı, başka videosu da olsa aynı şarkı sayılır.
- Sunucuya göredir, kişiye göre değil: VPN'le girenin kim olduğu bilinmez.

## Maliyet
- Her yapılışta en çok 6 `related` isteği, önceliği şarkılardan sonra. Günde bir, o da sayfa açılırsa.
- Sonuç `meta` tablosunda saklanır (yaklaşık 25 KB), yeniden başlatma yeni istek demek değildir. Şema aynı.
- "Yenile" en erken bir dakika sonra yeniden çalışır.
- YouTube'a ulaşılamazsa eski öneriler durur, 10 dakika sonra yeniden denenir.

## Yollar
1. **Seçilen:** kendi geçmişimiz + YouTube Music'in benzer şarkıları. Az istek, bizim zevkimiz.
2. Çerez hesabının YouTube Music ana sayfası: o hesabın geçmişine göre çıkar, sunucunun değil.
3. Kendi öneri modelimiz: bir sunucunun verisi az, yeni bağımlılık ve bellek ister.

## Kapsam dışı
Kişiye özel öneriler, Discord komutu, rafın tamamını kuyruğa ekleme.
