# ECA-BOT

Ses kanalında YouTube'dan müzik çalan Discord botu (v2). `/play` ile başlar, `/help` bütün
komutları gösterir.

Python 3.14, disnake, yt-dlp, Deno ve FFmpeg kullanır. İmajı GitHub Actions `v2` dalına yapılan
her push'ta derler, dener ve `ghcr.io/sefercinar/eca_bot:v2` olarak yayınlar.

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
- Veritabanı `eca-data` adlı volume'dadır ve deploy'lar arasında kalır.
- YouTube çerezi (isteğe bağlı): Coolify'da uygulamanın **Files** sayfasını aç, `data` klasörüne
  gir ve dosyayı `cookies.txt` adıyla yükle. Bot dosyayı iki dakika içinde kendisi kullanır, çalışıp
  çalışmadığını uyarı kanalına yazar. Dosya deploy'lar arasında kalır, bot onu değiştirmez.

## Ortam değişkenleri

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `DISCORD_TOKEN` | – | Zorunlu |
| `POT_PROVIDER_BASE_URL` | boş | PO token servisinin adresi; boşsa kullanılmaz |
| `DATA_DIR` | `data` | Veritabanının klasörü; imajda `/app/data` |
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
Çalma, duraklatma, sarma, filtre, liste, geçiş, otomatik çalma ve bağlantı kopması yaklaşık bir dakika
sürer. FFmpeg ve Deno kurulu olmalı. Art arda çalıştırma: YouTube çok istek gönderen bağlantıyı
engeller, aynı bağlantıdaki bot da şarkı açamaz.

```bash
uv run python tools/playcheck.py
```

**voicecheck:** bir ses kanalına girip 60 saniye boyunca test tonu çalar.

```sh
docker build -f tools/voicecheck.Dockerfile -t eca-voicecheck tools
docker run --rm --env-file .env -e VOICE_CHANNEL_ID=<kanal kimliği> eca-voicecheck
```
