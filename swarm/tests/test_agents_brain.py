import random

import numpy as np
import pytest

from hivebets_swarm.agents.brain import Brain, Holding, MarketVectors, Quote, Signal, Traits, logit, sigmoid


def unit(*xs):
    v = np.array(xs, dtype=np.float32)
    return v / np.linalg.norm(v)


# axes: 0 = topic of the market, 1 = "yes happened", 2 = "no happened", 3 = persona interest
M = MarketVectors(question=unit(1, 0, 0, 0), yes=unit(0.8, 0.6, 0, 0), no=unit(0.8, 0, 0.6, 0))
PERSONA = unit(0.5, 0, 0, 1)
YES_NEWS = Signal("y", unit(1, 0.5, 0, 0.3))
NO_NEWS = Signal("n", unit(1, 0, 0.5, 0.3))


def brain(**kw):
    t = dict(reactivity=1.0, crowd_trust=0.0, min_edge=0.03, risk_fraction=0.5, patience=0.0, contrarian=False)
    t.update(kw)
    return Brain(Traits(**t), PERSONA, random.Random(1))


def test_yes_headline_raises_belief_and_no_headline_lowers_it():
    b = brain()
    up = b.observe("m", M, [YES_NEWS], Quote(50))
    b2 = brain()
    down = b2.observe("m", M, [NO_NEWS], Quote(50))
    assert up > 0.55 and down < 0.45


def test_each_signal_counts_once():
    b = brain()
    first = b.observe("m", M, [YES_NEWS], Quote(50))
    again = b.observe("m", M, [YES_NEWS], Quote(50))
    assert again == pytest.approx(first, abs=1e-9)


def test_contrarians_move_the_other_way():
    b = brain(contrarian=True)
    assert b.observe("m", M, [YES_NEWS], Quote(50)) < 0.5


def test_crowd_trust_pulls_belief_toward_price():
    loner, follower = brain(), brain(crowd_trust=0.8)
    for b in (loner, follower):
        b.beliefs["m"] = logit(0.8)
        b.observe("m", M, [], Quote(40))
    assert follower.belief("m") < loner.belief("m")
    assert follower.belief("m") == pytest.approx(sigmoid(logit(0.8) + 0.8 * (logit(0.4) - logit(0.8))))


def test_comments_count_less_than_headlines():
    h, c = brain(), brain()
    h.observe("m", M, [Signal("x", YES_NEWS.vector)], Quote(50))
    c.observe("m", M, [Signal("x", YES_NEWS.vector, "comment", PERSONA)], Quote(50))
    assert 0.5 < c.belief("m") < h.belief("m")


def test_no_trade_below_minimum_edge():
    b = brain(min_edge=0.10)
    b.beliefs["m"] = logit(0.55)
    assert b.decide("m", Quote(50, 49, 51), 100_000, Holding()) is None


def test_buys_yes_when_belief_above_ask_and_respects_10pct_cap():
    b = brain(risk_fraction=1.0)
    b.beliefs["m"] = logit(0.95)
    d = b.decide("m", Quote(30, 29, 30), 100_000, Holding())
    assert d.side == "YES" and d.action == "BUY" and d.price == 30
    assert d.shares * d.price <= 10_000  # 10% of a $1,000 bankroll


def test_buys_no_when_belief_below_bid():
    b = brain()
    b.beliefs["m"] = logit(0.2)
    d = b.decide("m", Quote(60, 59, 61), 100_000, Holding())
    assert d.side == "NO" and d.action == "BUY" and d.price == 41  # 100 - best bid


def test_fractional_kelly_size():
    b = brain(risk_fraction=0.25)
    b.beliefs["m"] = logit(0.6)
    d = b.decide("m", Quote(50, 49, 50), 100_000, Holding())
    kelly = (0.6 - 0.5) / (1 - 0.5)  # 0.2 of bankroll, a quarter of that
    assert d.shares == int(100_000 * kelly * 0.25 // 50)


def test_patient_agents_post_inside_the_spread():
    b = brain(patience=1.0)
    b.beliefs["m"] = logit(0.8)
    d = b.decide("m", Quote(55, 50, 60), 100_000, Holding())
    assert d.price == 51


def test_sells_yes_when_bid_exceeds_belief():
    b = brain()
    b.beliefs["m"] = logit(0.5)
    d = b.decide("m", Quote(70, 70, 72), 100_000, Holding(yes=12))
    assert (d.side, d.action, d.shares, d.price) == ("YES", "SELL", 12, 70)


def test_cannot_afford_means_no_order():
    b = brain()
    b.beliefs["m"] = logit(0.9)
    assert b.decide("m", Quote(50, 49, 50), 30, Holding()) is None


def test_market_choice_prefers_biggest_gap_then_interest():
    b = brain()
    b.beliefs["a"], b.beliefs["b"] = logit(0.8), logit(0.52)
    assert b.choose_market([("a", 50, 0.1), ("b", 50, 0.9)]) == "a"
    assert b.choose_market([("x", 50, 0.1), ("y", 50, 0.9)]) == "y"


def test_traits_drawn_within_persona_ranges():
    g = {"traits": {"reactivity": [1, 2], "crowdTrust": [0, 0.1], "minEdge": [0.01, 0.02], "riskFraction": [0.2, 0.3],
                    "patience": [0.5, 0.6]}, "contrarian": 1.0}
    t = Traits.draw(g, random.Random(3))
    assert 1 <= t.reactivity <= 2 and t.contrarian
    assert Traits.from_json(t.as_json()) == t


def test_empty_book_gets_a_resting_bid_at_belief_minus_edge():
    b = brain(min_edge=0.03)
    b.beliefs["m"] = logit(0.7)
    d = b.decide("m", Quote(None, None, None), 100_000, Holding())
    assert (d.side, d.action, d.price) == ("YES", "BUY", 67)
    b.beliefs["m"] = logit(0.3)
    d = b.decide("m", Quote(None, None, None), 100_000, Holding())
    assert (d.side, d.action, d.price) == ("NO", "BUY", 67)


def test_opposing_resting_bids_cross_away_from_50():
    bull, bear = brain(min_edge=0.03), brain(min_edge=0.03)
    bull.beliefs["m"], bear.beliefs["m"] = logit(0.7), logit(0.45)
    y = bull.decide("m", Quote(None, None, None), 100_000, Holding())          # YES bid at 67
    n = bear.decide("m", Quote(None, y.price, None), 100_000, Holding())       # sees bid 67 → sells into it via NO at 33
    assert (n.side, n.price) == ("NO", 33) and 100 - n.price == y.price
