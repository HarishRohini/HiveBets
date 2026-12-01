"""One agent's visit: sign in (or sign up the first time), trade for a few minutes, leave.

Loop: markets list → open the market with the biggest gap between belief and price → read the
price, book, headlines and comments → update beliefs → maybe trade → maybe comment → pause like a
person → repeat. At the end the agent checks its portfolio; at zero it retires.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from playwright.async_api import BrowserContext

from .brain import Brain, Holding, MarketVectors, Quote, Signal
from .store import Agent, EmbeddingCache, Store
from .trajectory import Recorder
from .ui import UI, MarketPage

log = logging.getLogger(__name__)

PERSONAS = json.loads((Path(__file__).with_name("personas.json")).read_text())
GROUPS = {g["id"]: g for g in PERSONAS["groups"]}
MIN_SECONDS_LEFT = 15
RETIRE_BELOW_CENTS = 100

COMMENT_SCHEMA = {"type": "object", "properties": {"comment": {"type": "string", "maxLength": 140}}, "required": ["comment"]}
FALLBACK_COMMENTS = [
    "{side} looks cheap at {price}¢ to me.",
    "Bought {side}. The last headline matters more than the price says.",
    "Market is slow on this one; {side} at {price}¢.",
    "Not convinced by the crowd here, going {side}.",
]


def persona_of(username: str) -> str | None:
    """Agent usernames are <persona>-<nnnn>."""
    head = username.rsplit("-", 1)[0] if "-" in username else username
    return head if head in GROUPS else None


def sig_id(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]


@dataclass
class Outcome:
    username: str
    orders: int = 0
    fills: int = 0
    comments: int = 0
    markets: set[str] = field(default_factory=set)
    retired: bool = False
    error: str | None = None


class AgentSession:
    def __init__(self, agent: Agent, ctx: BrowserContext, *, web_url: str, invite: str, cache: EmbeddingCache,
                 store: Store, llm, rng: random.Random, stop: asyncio.Event, recorder: Recorder):
        self.agent = agent
        self.group = GROUPS[agent.persona]
        self.ctx = ctx
        self.web_url = web_url
        self.invite = invite
        self.cache = cache
        self.store = store
        self.llm = llm
        self.rng = rng
        self.stop = stop
        self.rec = recorder
        self.out = Outcome(agent.username)
        self._mv: dict[str, MarketVectors] = {}

    async def vectors(self, kind: str, texts: list[str]) -> list[np.ndarray]:
        return await asyncio.to_thread(self.cache.vectors, kind, texts)

    async def run(self, duration_s: float) -> Outcome:
        page = await self.ctx.new_page()
        ui = UI(page, self.web_url, self.rec)
        try:
            if not await self.login(ui):
                self.out.error = "could not sign in"
                return self.out
            persona_vec = (await self.vectors("doc", [self.group["text"]]))[0]
            brain = Brain(self.agent.traits, persona_vec, self.rng)
            end = time.monotonic() + duration_s
            while time.monotonic() < end and not self.stop.is_set():
                try:
                    await self.step(ui, brain)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # one failed step should not end the visit
                    log.debug("%s step failed: %s", self.agent.username, e)
                    await page.wait_for_timeout(2000)
                await page.wait_for_timeout(int(self.rng.uniform(2000, 6000)))
            equity = await ui.equity_cents()
            if equity is not None and equity < RETIRE_BELOW_CENTS:
                self.out.retired = True
        except Exception as e:
            self.out.error = f"{type(e).__name__}: {e}"[:300]
            log.warning("%s session ended early: %s", self.agent.username, self.out.error)
        finally:
            await page.close()
        return self.out

    async def login(self, ui: UI) -> bool:
        a = self.agent
        if not a.signed_up:
            err = await ui.sign_up(a.username, a.password, self.invite)
            if err is None:
                self.store.mark_signed_up(a.username)
                return True
            if "taken" not in err.lower():
                log.warning("%s sign-up failed: %s", a.username, err)
                return False
        err = await ui.sign_in(a.username, a.password)
        if err is None:
            self.store.mark_signed_up(a.username)
            return True
        log.warning("%s sign-in failed: %s", a.username, err)
        return False

    async def market_vectors(self, m: MarketPage) -> MarketVectors:
        if m.id not in self._mv:
            q = m.question
            yes = m.yes_statement or f"Yes, it happened: {q}"
            no = m.no_statement or f"No, it did not happen: {q}"
            (qv,) = await self.vectors("query", [q])
            yv, nv = await self.vectors("doc", [yes, no])
            self._mv[m.id] = MarketVectors(qv, yv, nv)
        return self._mv[m.id]

    async def step(self, ui: UI, brain: Brain) -> None:
        cards = [c for c in await ui.markets() if c.seconds_left is None or c.seconds_left > MIN_SECONDS_LEFT]
        if not cards:
            await ui.page.wait_for_timeout(8000)
            return
        qvecs = await self.vectors("query", [c.question for c in cards])
        choice = brain.choose_market([(c.id, c.yes_price, brain.interest(v)) for c, v in zip(cards, qvecs)])
        if choice is None:
            return
        await ui.open_market(choice)
        m = await ui.read_market()
        if m.resolved or (m.seconds_left is not None and m.seconds_left <= MIN_SECONDS_LEFT):
            return
        mv = await self.market_vectors(m)
        signals: list[Signal] = []
        if m.headlines:
            for text, v in zip(m.headlines, await self.vectors("doc", m.headlines)):
                signals.append(Signal(sig_id(text), v, "headline"))
        others = [(a, t) for a, t in m.comments if a != self.agent.username]
        if others:
            vecs = await self.vectors("doc", [t for _, t in others])
            authors = {p: (await self.vectors("doc", [GROUPS[p]["text"]]))[0] for p in {persona_of(a) for a, _ in others} if p}
            for (author, text), v in zip(others, vecs):
                signals.append(Signal(sig_id(author + text), v, "comment", authors.get(persona_of(author))))
        quote = Quote(m.yes_price, m.best_bid, m.best_ask)
        brain.observe(m.id, mv, signals, quote)
        bankroll = m.available_cents or 0
        d = brain.decide(m.id, quote, bankroll, Holding(m.yes_shares, m.no_shares))
        if d is None:
            return
        toast = await ui.place_order(d.side, d.action, d.shares, d.price)
        if toast and not toast.startswith(("submit disabled", "Not enough")) and "error" not in toast.lower():
            self.out.orders += 1
            self.out.markets.add(m.id)
            if toast.startswith("Filled") or re.search(r"\d+ of \d+", toast):
                self.out.fills += 1
            log.info("%s %s %s %d @ %d¢ (belief %.0f%%) → %s", self.agent.username, d.action, d.side, d.shares, d.price,
                     100 * (brain.belief(m.id) or 0), toast[:80])
            if d.action == "BUY" and self.rng.random() < self.group.get("commentRate", 0.1):
                if await ui.post_comment(await self.comment_text(m, d.side, d.price)):
                    self.out.comments += 1

    async def comment_text(self, m: MarketPage, side: str, price: int) -> str:
        last = m.headlines[0] if m.headlines else "no news yet"
        reply = await asyncio.to_thread(
            self.llm.complete_json,
            f"You are a trader in a prediction market. Persona: {self.group['text']} "
            "Write ONE short, plain comment (under 120 characters) explaining your trade. No hashtags, no quotes.",
            f"Market: {m.question}\nYou just bought {side} at {price} cents.\nLatest headline: {last}",
            COMMENT_SCHEMA, seed=self.rng.randrange(1 << 30), temperature=0.9, max_tokens=60)
        text = (reply or {}).get("comment", "").strip().replace("\n", " ")
        if not text or len(text) < 8:
            text = self.rng.choice(FALLBACK_COMMENTS).format(side=side, price=price)
        return text[:200]
