from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Config:
    token: str = field(repr=False)
    data_dir: Path
    pot_url: str | None  # None: no PO token provider
    port: int

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Config:
        token = env.get("DISCORD_TOKEN", "").strip()
        if not token:
            raise SystemExit("❌ DISCORD_TOKEN ayarlanmamış.")
        if not token.isascii() or not token.isprintable() or " " in token:
            raise SystemExit("❌ DISCORD_TOKEN hatalı: boşluk ya da geçersiz karakter içeriyor.")
        return cls(
            token=token,
            data_dir=data_dir(env),
            pot_url=env.get("POT_PROVIDER_BASE_URL") or None,
            port=_port(env.get("PORT") or "8080"),
        )

    @property
    def cookies(self) -> Path:
        """For YouTube. The file may be missing."""
        return self.data_dir / "cookies.txt"


def data_dir(env: Mapping[str, str]) -> Path:
    return Path(env.get("DATA_DIR") or "data")


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        port = 0
    if not 0 < port < 65536:
        raise SystemExit(f"❌ Geçersiz PORT: {value!r} (1-65535 arası bir sayı olmalı).")
    return port
