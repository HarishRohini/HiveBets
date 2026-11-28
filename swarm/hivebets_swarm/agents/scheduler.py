"""Keeps the swarm online: a population of agents (created lazily, ~500 by default), of which
SWARM_CONCURRENCY are visiting at any time. One shared Chromium; one browser context (own cookies,
own session) per agent. Trajectories and agent lifecycle events are shipped to the gateway's
engine-only endpoint in batches.

    hivebets-swarm --population 20 --concurrency 6 --minutes 10
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import random
import signal
import time
from collections import Counter

from playwright.async_api import async_playwright

from ..api import Api
from ..config import settings
from ..llm import LLM
from .session import GROUPS, AgentSession
from .store import Agent, EmbeddingCache, Store
from .trajectory import EventShipper, Recorder, now_iso

log = logging.getLogger("hivebets.swarm")

CHROMIUM_ARGS = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-background-networking",
                 "--disable-component-update", "--no-first-run", "--disable-extensions"]


class Swarm:
    def __init__(self, population: int, concurrency: int, session_minutes: float, seed: int | None = None):
        self.population = population
        self.concurrency = concurrency
        self.session_minutes = session_minutes
        self.rng = random.Random(seed)
        self.store = Store(settings.state_dir / "agents.db")
        self.llm = LLM()
        self.cache = EmbeddingCache(self.store, self.llm)
        self.api = Api()
        self.shipper = EventShipper(self.api)
        self.stop = asyncio.Event()
        self.online: set[str] = set()
        self.recorders: set[Recorder] = set()
        self.stats: Counter = Counter()

    # ---------- agents ----------
    def next_agent(self) -> Agent:
        active = [a for a in self.store.active_agents() if a.username not in self.online]
        if len(self.store.active_agents()) < self.population or not active:
            return self.create_agent()
        # least-used first, with some randomness, so everyone gets visits
        active.sort(key=lambda a: (a.sessions, self.rng.random()))
        return active[0] if self.rng.random() < 0.7 else self.rng.choice(active)

    def create_agent(self) -> Agent:
        group = self.rng.choice(list(GROUPS.values()))
        a = self.store.create_agent(group, self.rng)
        self.shipper.add([{"type": "agent.created", "key": a.username, "payload": {
            "username": a.username, "persona": a.persona, "traits": a.traits.as_json(), "ts": now_iso()}}])
        self.stats["created"] += 1
        return a

    def retire(self, a: Agent, markets: int) -> None:
        self.store.retire(a.username)
        self.shipper.add([{"type": "agent.retired", "key": a.username, "payload": {
            "username": a.username, "persona": a.persona, "marketsTraded": a.markets_traded + markets,
            "sessions": a.sessions + 1, "reason": "BROKE", "ts": now_iso()}}])
        self.stats["retired"] += 1
        log.info("%s ran out of money and retired; a new agent will take its place", a.username)

    # ---------- loops ----------
    async def visit(self, browser, a: Agent) -> None:
        self.online.add(a.username)
        rec = Recorder(a.username, a.persona, secrets=(a.password,))
        self.recorders.add(rec)
        ctx = await browser.new_context(viewport={"width": 1280, "height": 900})
        try:
            s = AgentSession(a, ctx, web_url=settings.web_url, invite=settings.invite_code, cache=self.cache,
                             store=self.store, llm=self.llm, rng=random.Random(self.rng.random()), stop=self.stop, recorder=rec)
            duration = self.session_minutes * 60 * self.rng.uniform(0.6, 1.4)
            out = await s.run(duration)
            self.store.finish_session(a.username, len(out.markets))
            self.stats["sessions"] += 1
            self.stats["orders"] += out.orders
            self.stats["fills"] += out.fills
            self.stats["comments"] += out.comments
            if out.error:
                self.stats["errors"] += 1
            if out.retired:
                self.retire(a, len(out.markets))
        finally:
            await ctx.close()
            self.shipper.add(rec.drain())
            self.recorders.discard(rec)
            self.online.discard(a.username)

    async def ship_loop(self) -> None:
        while not self.stop.is_set():
            for r in list(self.recorders):
                self.shipper.add(r.drain())
            await asyncio.to_thread(self.shipper.flush)
            await asyncio.sleep(3)

    async def report_loop(self) -> None:
        while not self.stop.is_set():
            await asyncio.sleep(30)
            c = self.store.counts()
            log.info("online %d | agents %d active, %d retired | sessions %d, orders %d, fills %d, comments %d | "
                     "events shipped %d, pending %d, dropped %d | embeddings computed %d",
                     len(self.online), c["active"], c["retired"], self.stats["sessions"], self.stats["orders"],
                     self.stats["fills"], self.stats["comments"], self.shipper.sent, len(self.shipper.pending),
                     self.shipper.dropped, self.cache.misses)

    async def run(self, minutes: float | None) -> None:
        health = await asyncio.to_thread(self.llm.healthy)
        if not health.get("embeddings"):
            raise SystemExit(f"embedding server not reachable at {settings.embed_url} (start it with `make llm-embed`)")
        if not health.get("generation"):
            log.warning("generation server not reachable at %s; comments use templates", settings.chat_url)
        deadline = time.monotonic() + minutes * 60 if minutes else None
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=settings.headless, executable_path=settings.chromium_path,
                                               args=CHROMIUM_ARGS)
            helpers = [asyncio.create_task(self.ship_loop()), asyncio.create_task(self.report_loop())]
            running: set[asyncio.Task] = set()
            try:
                while not self.stop.is_set() and (deadline is None or time.monotonic() < deadline):
                    while len(running) < self.concurrency and not self.stop.is_set():
                        running.add(asyncio.create_task(self.visit(browser, self.next_agent())))
                        await asyncio.sleep(self.rng.uniform(0.5, 1.5))  # stagger arrivals
                    done, running = await asyncio.wait(running, timeout=5, return_when=asyncio.FIRST_COMPLETED)
                    for t in done:
                        if t.exception():
                            log.warning("visit failed: %s", t.exception())
            finally:
                self.stop.set()
                if running:
                    await asyncio.wait(running, timeout=60)
                for r in list(self.recorders):
                    self.shipper.add(r.drain())
                await asyncio.to_thread(self.shipper.flush)
                for h in helpers:
                    h.cancel()
                await browser.close()
        log.info("stopped: %s; events shipped %d, still pending %d", dict(self.stats), self.shipper.sent, len(self.shipper.pending))


def main() -> None:
    p = argparse.ArgumentParser(description="Run the HiveBets AI trader swarm against the web app.")
    p.add_argument("--population", type=int, default=settings.population)
    p.add_argument("--concurrency", type=int, default=settings.concurrency)
    p.add_argument("--session-minutes", type=float, default=settings.session_minutes)
    p.add_argument("--minutes", type=float, default=None, help="stop after this long (default: run until Ctrl-C)")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    swarm = Swarm(a.population, a.concurrency, a.session_minutes, a.seed)
    loop = asyncio.new_event_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(s, swarm.stop.set)
        except NotImplementedError:
            pass
    try:
        loop.run_until_complete(swarm.run(a.minutes))
    finally:
        loop.close()


if __name__ == "__main__":
    main()
