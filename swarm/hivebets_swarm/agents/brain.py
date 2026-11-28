"""How an agent thinks. Pure maths, no I/O: the session feeds it what it read on the page and the
vectors of the text it saw, and asks for a decision.

Belief is kept per market in log-odds. A headline (or a comment) shifts it by
    reactivity × weight × direction (+ a little personal noise)
where direction = sim(text, "yes happened") − sim(text, "no happened"), rescaled because those raw
differences are small (about ±0.02-0.07 with EmbeddingGemma), and weight grows with the similarity
between the text and the agent's persona. Contrarians apply part of the shift the other way. Then
the belief leans toward the market price by the agent's crowd trust. A trade happens only when the
edge (belief minus the price to pay) beats the agent's minimum, sized by fractional Kelly and capped
at 10% of bankroll.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np

# Typical magnitude of sim(yes) − sim(no) for a clearly slanted headline; direction ≈ ±1 at this size.
DIRECTION_SCALE = 0.05
STEP = 0.6              # log-odds moved by a fully relevant, fully slanted headline at reactivity 1
COMMENT_WEIGHT = 0.3    # comments count less than headlines
NOISE = 0.05
MAX_BET_FRACTION = 0.10
LOGIT_LIMIT = math.log(99)  # beliefs stay within 1%..99%
MIN_PRICE, MAX_PRICE = 1, 99


def logit(p: float) -> float:
    p = min(max(p, 0.01), 0.99)
    return math.log(p / (1 - p))


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


@dataclass(frozen=True)
class Traits:
    reactivity: float
    crowd_trust: float
    min_edge: float
    risk_fraction: float
    patience: float
    contrarian: bool

    @staticmethod
    def draw(group: dict, rng: random.Random) -> "Traits":
        t = group["traits"]
        u = lambda k: round(rng.uniform(*t[k]), 3)  # noqa: E731
        return Traits(u("reactivity"), u("crowdTrust"), u("minEdge"), u("riskFraction"), u("patience"),
                      rng.random() < group.get("contrarian", 0.0))

    def as_json(self) -> dict:
        return {"reactivity": self.reactivity, "crowdTrust": self.crowd_trust, "minEdge": self.min_edge,
                "riskFraction": self.risk_fraction, "patience": self.patience, "contrarian": self.contrarian}

    @staticmethod
    def from_json(d: dict) -> "Traits":
        return Traits(d["reactivity"], d["crowdTrust"], d["minEdge"], d["riskFraction"], d["patience"], bool(d["contrarian"]))


@dataclass
class MarketVectors:
    """Embeddings of a market's question (as a query) and of its yes/no statements (as documents)."""
    question: np.ndarray
    yes: np.ndarray
    no: np.ndarray


@dataclass
class Signal:
    id: str                       # stable id (e.g. hash of the text) so each is counted once
    vector: np.ndarray
    kind: str = "headline"        # or "comment"
    author_vector: np.ndarray | None = None  # comment author's persona, when known


@dataclass
class Quote:
    """What the page shows, in cents (YES terms). Any of them may be missing."""
    yes_price: int | None = None
    best_bid: int | None = None
    best_ask: int | None = None


@dataclass
class Holding:
    yes: int = 0
    no: int = 0


@dataclass(frozen=True)
class Decision:
    side: str     # YES | NO
    action: str   # BUY | SELL
    shares: int
    price: int    # limit, in the side's own cents
    edge: float   # belief advantage, 0..1
    reason: str


@dataclass
class Brain:
    traits: Traits
    persona: np.ndarray
    rng: random.Random = field(default_factory=random.Random)
    beliefs: dict[str, float] = field(default_factory=dict)
    seen: dict[str, set[str]] = field(default_factory=dict)

    # ---------- beliefs ----------
    def belief(self, market_id: str) -> float | None:
        b = self.beliefs.get(market_id)
        return None if b is None else sigmoid(b)

    def direction(self, signal: Signal, m: MarketVectors) -> float:
        raw = float(signal.vector @ m.yes - signal.vector @ m.no)
        return float(np.clip(raw / DIRECTION_SCALE, -2.0, 2.0))

    def weight(self, signal: Signal, m: MarketVectors) -> float:
        interest = max(0.0, float(signal.vector @ self.persona))       # ~0.1-0.5 for related texts
        relevance = float(np.clip(float(signal.vector @ m.question) / 0.6, 0.2, 1.0))
        w = (0.5 + interest) * relevance
        if signal.kind == "comment":
            trust = 0.5 + max(0.0, float(signal.author_vector @ self.persona)) if signal.author_vector is not None else 0.5
            w *= COMMENT_WEIGHT * trust
        return w

    def observe(self, market_id: str, m: MarketVectors, signals: list[Signal], quote: Quote) -> float:
        """Takes in new headlines/comments, then leans toward the crowd. Returns the belief (0..1)."""
        price = quote.yes_price
        if market_id not in self.beliefs:
            self.beliefs[market_id] = logit((price if price else 50) / 100)
        seen = self.seen.setdefault(market_id, set())
        b = self.beliefs[market_id]
        for s in signals:
            if s.id in seen:
                continue
            seen.add(s.id)
            shift = self.traits.reactivity * self.weight(s, m) * self.direction(s, m) * STEP
            if self.traits.contrarian:
                shift *= -0.6
            b += shift + self.rng.gauss(0, NOISE)
        if price:
            b += self.traits.crowd_trust * (logit(price / 100) - b)
        b = float(np.clip(b, -LOGIT_LIMIT, LOGIT_LIMIT))
        self.beliefs[market_id] = b
        return sigmoid(b)

    def interest(self, question_vector: np.ndarray) -> float:
        return float(question_vector @ self.persona)

    def gap(self, market_id: str, yes_price: int | None) -> float:
        b = self.belief(market_id)
        if b is None or yes_price is None:
            return 0.0
        return abs(b * 100 - yes_price)

    # ---------- choosing and betting ----------
    def choose_market(self, options: list[tuple[str, int | None, float]]) -> str | None:
        """options: (market id, YES price, persona interest). Largest belief gap wins; ties (e.g. markets
        not read yet) go to the most interesting one, with a little randomness to explore."""
        if not options:
            return None
        return max(options, key=lambda o: (round(self.gap(o[0], o[1]), 1), o[2] + self.rng.uniform(0, 0.05)))[0]

    def decide(self, market_id: str, quote: Quote, bankroll_cents: int, holding: Holding) -> Decision | None:
        q = self.belief(market_id)
        if q is None:
            return None
        p = q * 100
        edge_min = self.traits.min_edge
        # 1. Manage what we hold: sell when the market pays more than we think the shares are worth
        #    (taking profit if the price ran up, cutting the loss if our belief turned).
        if holding.yes > 0 and quote.best_bid is not None and (quote.best_bid - p) / 100 >= edge_min:
            return Decision("YES", "SELL", holding.yes, quote.best_bid, (quote.best_bid - p) / 100, "price above belief")
        if holding.no > 0 and quote.best_ask is not None and ((100 - quote.best_ask) - (100 - p)) / 100 >= edge_min:
            return Decision("NO", "SELL", holding.no, 100 - quote.best_ask, ((100 - quote.best_ask) - (100 - p)) / 100,
                            "NO price above belief")
        # 2. New bets. Where someone is offering, the price to pay is their offer. Where nobody is
        #    (a new or one-sided book), the agent posts its own bid at belief minus its minimum edge,
        #    so opposing beliefs cross at prices that move with the news instead of sticking at 50¢.
        reference = quote.yes_price or 50
        candidates = []  # (side, edge, price, prob, own best bid, resting?)
        if quote.best_ask is not None:
            no_bid = (100 - quote.best_ask)
            candidates.append(("YES", q - quote.best_ask / 100, quote.best_ask, q, quote.best_bid, False))
        else:
            candidates.append(("YES", q - reference / 100, self.post_price(q), q, quote.best_bid, True))
        if quote.best_bid is not None:
            no_bid = (100 - quote.best_ask) if quote.best_ask is not None else None
            candidates.append(("NO", (1 - q) - (100 - quote.best_bid) / 100, 100 - quote.best_bid, 1 - q, no_bid, False))
        else:
            candidates.append(("NO", (1 - q) - (100 - reference) / 100, self.post_price(1 - q), 1 - q, None, True))
        side, edge, ask, prob, own_bid, resting = max(candidates, key=lambda c: c[1])
        if edge < edge_min or ask < MIN_PRICE:
            return None
        if resting:
            shares, price = self.size_and_price(prob, ask, None, bankroll_cents)
        else:
            shares, price = self.size_and_price(prob, ask, own_bid, bankroll_cents)
        if shares < 1:
            return None
        return Decision(side, "BUY", shares, price, round(edge, 4), "belief above price")

    def post_price(self, prob: float) -> int:
        """A resting bid that still leaves the agent its minimum edge."""
        return int(min(MAX_PRICE, math.floor((prob - self.traits.min_edge) * 100)))

    def size_and_price(self, prob: float, ask: int, own_bid: int | None, bankroll_cents: int) -> tuple[int, int]:
        """Fractional Kelly at the ask, capped at 10% of bankroll; patient agents post inside the spread."""
        c = ask / 100
        kelly = (prob - c) / (1 - c) if c < 1 else 0.0
        fraction = min(max(kelly, 0.0) * self.traits.risk_fraction, MAX_BET_FRACTION)
        price = ask
        if self.rng.random() < self.traits.patience and own_bid is not None and ask - own_bid > 1:
            price = own_bid + 1  # join inside the spread and wait
        # never offer more than the belief is worth
        price = int(min(max(price, MIN_PRICE), min(MAX_PRICE, math.floor(prob * 100))))
        if price < MIN_PRICE:
            return 0, ask
        shares = int(bankroll_cents * fraction // price)
        return min(shares, 10_000), price
