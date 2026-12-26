# Aşama 0 sonuçları

Boş hücreler henüz ölçülmedi.

## Ağ denemesi (sunucu, WARP'sız, DNS 1.1.1.1)

Geçici bir `python:3.14-slim` kapsayıcısında `tools/netcheck.py` ile yapılır. Kurulum:
`pip install "yt-dlp[default,deno]"`; PO token denemesi için ayrıca
`pip install bgutil-ytdlp-pot-provider`.

| Deneme | Tarih | `discord-api` / Discord `tls` | Not |
|---|---|---|---|
| Discord WARP'sız | | | |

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
| Son deploy süresi | | |
| `yt-dlp` sürümü | | |
| `yt-dlp-ejs` sürümü | | |
| Node sürümü | | |
| Loglardaki sorunlar (takılma, `ERROR`, `403`, `Sign in`) | | |

## Ses denemesi

| Deneme | Sonuç | Not |
|---|---|---|
| 60 sn kesintisiz ses duyuldu | | |
| 20. saniyede ton değişti | | |
| Bot kanaldan atılınca `is_connected()` / `guild.voice_client` | | |
| Kullanılan sürümler | | |
| Karar (disnake / discord.py) | | |
