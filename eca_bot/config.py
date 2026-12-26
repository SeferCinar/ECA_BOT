from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Config:
    token: str = field(repr=False)
    data_dir: Path
    pot_url: str
    port: int

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Config:
        token = env.get("DISCORD_TOKEN", "").strip()
        if not token:
            raise SystemExit("❌ DISCORD_TOKEN ayarlanmamış.")
        return cls(
            token=token,
            data_dir=Path(env.get("DATA_DIR") or "data"),
            pot_url=env.get("POT_PROVIDER_BASE_URL") or "http://pot-provider:4416",
            port=_port(env.get("PORT") or "8080"),
        )


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        port = 0
    if not 0 < port < 65536:
        raise SystemExit(f"❌ Geçersiz PORT: {value!r} (1-65535 arası bir sayı olmalı).")
    return port
