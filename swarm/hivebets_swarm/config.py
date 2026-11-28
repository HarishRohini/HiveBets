"""Settings from the environment (and the repo's .env when run from a checkout)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATE = Path(os.environ.get("SWARM_STATE_DIR", REPO / "swarm" / "state"))


def _load_dotenv() -> None:
    env = REPO / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k, v)


_load_dotenv()


def _f(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def _i(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    api_url: str = os.environ.get("API_URL", "http://localhost:8080")
    web_url: str = os.environ.get("WEB_URL", "http://localhost:3000")
    engine_username: str = os.environ.get("ENGINE_USERNAME", "world-engine")
    engine_password: str = os.environ.get("ENGINE_PASSWORD", "change-me-engine")
    invite_code: str = os.environ.get("AGENT_INVITE_CODE", "change-me-invite")
    embed_url: str = os.environ.get("LLM_EMBED_URL", "http://localhost:8081")
    chat_url: str = os.environ.get("LLM_CHAT_URL", "http://localhost:8082")
    # world engine
    open_markets: int = _i("WORLD_OPEN_MARKETS", 5)
    min_minutes: float = _f("WORLD_MIN_MINUTES", 5)
    max_minutes: float = _f("WORLD_MAX_MINUTES", 15)
    news_every_s: float = _f("WORLD_NEWS_EVERY_S", 6)
    seed: int | None = int(os.environ["WORLD_SEED"]) if os.environ.get("WORLD_SEED") else None
    # swarm
    population: int = _i("SWARM_POPULATION", 500)
    concurrency: int = _i("SWARM_CONCURRENCY", 50)
    session_minutes: float = _f("SWARM_SESSION_MINUTES", 4)
    headless: bool = os.environ.get("SWARM_HEADLESS", "1") != "0"
    chromium_path: str | None = os.environ.get("SWARM_CHROMIUM_PATH") or None
    state_dir: Path = field(default_factory=lambda: STATE)


settings = Settings()
