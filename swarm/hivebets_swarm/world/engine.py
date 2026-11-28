"""The world engine: opens simulated markets, moves their hidden truth, writes the news and decides
the outcomes. It is a client of the system (service account with the ENGINE role) and the only
place the true probability exists (swarm/state/world.db). Traders never see it; it reaches the lake
as `truth.tick` events for the "price vs true odds" analytics.

Run: python -m hivebets_swarm.world.engine   (or `hivebets-world`, or `make world`)
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import re
import random
import signal
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..api import Api, ApiError
from ..config import settings
from ..llm import LLM

log = logging.getLogger("world")
SCENARIOS = json.loads((Path(__file__).parent / "scenarios.json").read_text())
HEADLINE_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string", "minLength": 20, "maxLength": 110},
        "tone": {"type": "string", "enum": ["good-for-yes", "good-for-no"]},
    },
    "required": ["headline", "tone"],
}
SYSTEM_PROMPT = (
    "You are a wire-service editor in a fictional future solar system. Write ONE short, factual-sounding "
    "news headline (8 to 14 words) about the situation described. No quotes, no question marks, no dates, "
    "no mention of markets, prices, odds or betting. The headline must clearly favour the outcome you are told."
)

# ---------- pure model of the world (unit-tested) ----------

VOLATILITY_PER_SQRT_SECOND = 0.035   # log-odds random walk: about 0.27 per minute
TICK_EVERY_S = 5


def logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def step_truth(x: float, dt: float, rng: random.Random) -> float:
    """One random-walk step of the hidden log-odds, kept away from certainty so news stays informative."""
    x += rng.gauss(0, VOLATILITY_PER_SQRT_SECOND * math.sqrt(dt))
    return max(-4.0, min(4.0, x))


def misleading_probability(elapsed_fraction: float) -> float:
    """Headlines mislead often early (35%) and rarely near close (5%)."""
    f = min(max(elapsed_fraction, 0.0), 1.0)
    return 0.05 + 0.30 * (1 - f)


def choose_slant(x_now: float, x_at_last_news: float, elapsed_fraction: float, rng: random.Random) -> tuple[int, bool]:
    """Direction of the next headline: +1 favours YES, -1 favours NO. Mostly the way the truth moved
    since the last headline (or the side it is on, if it barely moved), sometimes the opposite."""
    move = x_now - x_at_last_news
    honest = (1 if move > 0 else -1) if abs(move) > 0.05 else (1 if x_now >= 0 else -1)
    misleading = rng.random() < misleading_probability(elapsed_fraction)
    return (-honest if misleading else honest), misleading


def fallback_headline(scenario: dict, direction: int, rng: random.Random) -> str:
    return rng.choice(scenario["beatsYes"] if direction > 0 else scenario["beatsNo"])


HEADLINE_CHARS = re.compile(r"^[A-Za-z0-9 ,.'’:;&\-–]+$")


def acceptable(text: str | None) -> bool:
    """Small models sometimes run on into junk (stray quotes, HTML, other scripts): keep only clean,
    headline-shaped text and fall back to a template otherwise."""
    if not text:
        return False
    t = text.strip()
    banned = ("odds", "market", "bet ", "betting", "price", "percent")
    return (20 <= len(t) <= 120 and bool(HEADLINE_CHARS.match(t)) and len(t.split()) >= 5
            and not any(b in t.lower() for b in banned))


def draw_outcome(p: float, rng: random.Random) -> str:
    return "YES" if rng.random() < p else "NO"


# ---------- state (SQLite, so a restart keeps the truth) ----------

@dataclass
class WorldMarket:
    market_id: str
    scenario_id: str
    x: float
    created_at: float
    close_at: float
    x_at_last_news: float
    headlines: int = 0

    @property
    def p(self) -> float:
        return sigmoid(self.x)

    def elapsed_fraction(self, now: float) -> float:
        return (now - self.created_at) / max(1.0, self.close_at - self.created_at)


class WorldState:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("""create table if not exists markets (
            market_id text primary key, scenario_id text, x real, created_at real, close_at real,
            x_at_last_news real, headlines int default 0, outcome text, resolved_at real)""")
        self.db.commit()

    def open_markets(self) -> list[WorldMarket]:
        rows = self.db.execute("select market_id, scenario_id, x, created_at, close_at, x_at_last_news, headlines "
                               "from markets where outcome is null").fetchall()
        return [WorldMarket(*r) for r in rows]

    def save(self, m: WorldMarket) -> None:
        self.db.execute("insert into markets (market_id, scenario_id, x, created_at, close_at, x_at_last_news, headlines) "
                        "values (?,?,?,?,?,?,?) on conflict(market_id) do update set x=excluded.x, "
                        "x_at_last_news=excluded.x_at_last_news, headlines=excluded.headlines",
                        (m.market_id, m.scenario_id, m.x, m.created_at, m.close_at, m.x_at_last_news, m.headlines))
        self.db.commit()

    def resolved(self, market_id: str, outcome: str) -> None:
        self.db.execute("update markets set outcome = ?, resolved_at = ? where market_id = ?", (outcome, time.time(), market_id))
        self.db.commit()


# ---------- the engine ----------

class WorldEngine:
    def __init__(self, api: Api | None = None, llm: LLM | None = None, state: WorldState | None = None,
                 seed: int | None = None, open_markets: int | None = None):
        self.open_target = open_markets if open_markets is not None else settings.open_markets
        self.api = api or Api()
        self.llm = llm or LLM()
        self.state = state or WorldState(settings.state_dir / "world.db")
        self.rng = random.Random(seed if seed is not None else settings.seed)
        self.seed = seed if seed is not None else settings.seed
        self.markets: dict[str, WorldMarket] = {m.market_id: m for m in self.state.open_markets()}
        self.next_news_at = time.time() + 2
        self.next_tick_at = 0.0
        self.running = True
        self.stats = {"opened": 0, "headlines": 0, "llm_headlines": 0, "misleading": 0, "resolved": 0}

    def open_market(self, now: float) -> WorldMarket:
        in_use = {m.scenario_id for m in self.markets.values()}
        choices = [s for s in SCENARIOS if s["id"] not in in_use] or SCENARIOS
        s = self.rng.choice(choices)
        lifetime = self.rng.uniform(settings.min_minutes, settings.max_minutes) * 60
        close = datetime.fromtimestamp(now + lifetime, tz=timezone.utc).replace(microsecond=0)
        created = self.api.create_market(s["question"], s["yes"], s["no"], close.isoformat().replace("+00:00", "Z"))
        x = logit(self.rng.uniform(0.25, 0.75))
        m = WorldMarket(created["id"], s["id"], x, now, close.timestamp(), x)
        self.markets[m.market_id] = m
        self.state.save(m)
        self.stats["opened"] += 1
        log.info("opened %s (%s), closes in %.1f min, hidden p=%.2f", m.market_id[:8], s["id"], lifetime / 60, m.p)
        return m

    def write_headline(self, m: WorldMarket, now: float) -> None:
        s = next(x for x in SCENARIOS if x["id"] == m.scenario_id)
        direction, misleading = choose_slant(m.x, m.x_at_last_news, m.elapsed_fraction(now), self.rng)
        favour = s["yes"] if direction > 0 else s["no"]
        examples = "; ".join(s["beatsYes"] if direction > 0 else s["beatsNo"])
        user = (f"Situation: {s['question']}\nThe headline must make this outcome seem MORE likely: {favour}\n"
                f"Examples of the style: {examples}\nWrite a new headline, different from the examples.")
        seed = None if self.seed is None else hash((self.seed, m.market_id, m.headlines)) & 0x7FFFFFFF
        reply = self.llm.complete_json(SYSTEM_PROMPT, user, HEADLINE_SCHEMA, seed=seed, temperature=0.9, max_tokens=80)
        text = reply.get("headline", "").strip() if reply else None
        if acceptable(text) and reply.get("tone") == ("good-for-yes" if direction > 0 else "good-for-no"):
            self.stats["llm_headlines"] += 1
        else:
            text = fallback_headline(s, direction, self.rng)
        self.api.post_news(m.market_id, text)
        m.x_at_last_news = m.x
        m.headlines += 1
        self.state.save(m)
        self.stats["headlines"] += 1
        self.stats["misleading"] += misleading
        log.info("news %s %s%s: %s", m.market_id[:8], "YES" if direction > 0 else "NO", " (misleading)" if misleading else "", text)

    def resolve(self, m: WorldMarket) -> None:
        outcome = draw_outcome(m.p, self.rng)
        try:
            self.api.resolve(m.market_id, outcome)
        except ApiError as e:
            if e.status != 409:  # 409: already resolved (e.g. by an admin)
                raise
        self.api.events([self.tick_event(m, time.time())])
        self.state.resolved(m.market_id, outcome)
        del self.markets[m.market_id]
        self.stats["resolved"] += 1
        log.info("resolved %s %s (final hidden p=%.2f)", m.market_id[:8], outcome, m.p)

    @staticmethod
    def tick_event(m: WorldMarket, now: float) -> dict:
        ts = datetime.fromtimestamp(now, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        return {"type": "truth.tick", "key": m.market_id,
                "payload": {"marketId": m.market_id, "probability": round(m.p, 4), "ts": ts}}

    def step(self, now: float, dt: float) -> None:
        for m in self.markets.values():
            m.x = step_truth(m.x, dt, self.rng)
        for m in [m for m in self.markets.values() if now >= m.close_at]:
            self.resolve(m)
        while len(self.markets) < self.open_target:
            self.open_market(now)
        if now >= self.next_tick_at and self.markets:
            self.api.events([self.tick_event(m, now) for m in self.markets.values()])
            for m in self.markets.values():
                self.state.save(m)
            self.next_tick_at = now + TICK_EVERY_S
        if now >= self.next_news_at and self.markets:
            self.write_headline(self.rng.choice(list(self.markets.values())), now)
            self.next_news_at = now + self.rng.uniform(0.6, 1.4) * settings.news_every_s

    def run(self, duration_s: float | None = None) -> None:
        started = last = time.time()
        log.info("world engine starting with %d open markets from state; models: %s", len(self.markets), self.llm.healthy())
        while self.running and (duration_s is None or time.time() - started < duration_s):
            now = time.time()
            try:
                self.step(now, now - last)
            except ApiError as e:
                log.warning("API call failed, will retry: %s", e)
            except Exception as e:  # noqa: BLE001 — keep the world turning; the next tick retries
                log.exception("step failed: %s", e)
            last = now
            time.sleep(max(0.0, 1.0 - (time.time() - now)))
        log.info("world engine stopped: %s", self.stats)


def main() -> None:
    p = argparse.ArgumentParser(description="HiveBets world engine")
    p.add_argument("--minutes", type=float, help="stop after this many minutes (default: run until Ctrl-C)")
    p.add_argument("--seed", type=int, help="random seed for a replayable run")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    engine = WorldEngine(seed=a.seed)
    signal.signal(signal.SIGTERM, lambda *_: setattr(engine, "running", False))
    try:
        engine.run(None if a.minutes is None else a.minutes * 60)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
