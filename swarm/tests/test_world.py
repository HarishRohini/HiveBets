import random

from hivebets_swarm.world import engine as w


def test_truth_walk_stays_bounded_and_moves():
    rng = random.Random(1)
    x = 0.0
    seen = set()
    for _ in range(5000):
        x = w.step_truth(x, 1.0, rng)
        seen.add(round(x, 1))
        assert -4 <= x <= 4
    assert len(seen) > 20


def test_headlines_mislead_less_near_close():
    assert w.misleading_probability(0) > w.misleading_probability(0.5) > w.misleading_probability(1)
    assert abs(w.misleading_probability(1) - 0.05) < 1e-9
    rng = random.Random(7)
    early = sum(w.choose_slant(0.6, 0.0, 0.0, rng)[1] for _ in range(4000)) / 4000
    late = sum(w.choose_slant(0.6, 0.0, 1.0, rng)[1] for _ in range(4000)) / 4000
    assert 0.30 < early < 0.40 and late < 0.08


def test_slant_follows_the_truth_move():
    rng = random.Random(3)
    ups = [w.choose_slant(0.5, 0.0, 1.0, rng)[0] for _ in range(2000)]
    assert sum(1 for d in ups if d > 0) / len(ups) > 0.9
    downs = [w.choose_slant(-0.5, 0.0, 1.0, rng)[0] for _ in range(2000)]
    assert sum(1 for d in downs if d < 0) / len(downs) > 0.9
    # barely moved: follow the side the truth is on
    side = [w.choose_slant(1.0, 0.99, 1.0, rng)[0] for _ in range(2000)]
    assert sum(1 for d in side if d > 0) / len(side) > 0.9


def test_outcome_frequency_matches_probability():
    rng = random.Random(11)
    yes = sum(w.draw_outcome(0.7, rng) == "YES" for _ in range(20000)) / 20000
    assert abs(yes - 0.7) < 0.02


def test_llm_headlines_are_filtered():
    assert w.acceptable("Ice miners' union withdraws its objection to the water bill")
    assert not w.acceptable("Will the vote pass?")
    assert not w.acceptable("Odds of the vote passing rise to 70%")
    assert not w.acceptable("Short")
    assert not w.acceptable("Ganymede Dome Election Results Show Reform Candidate Weakened} ，“ ，“")
    assert not w.acceptable("Io Seismic Station Operational</div> </li></ul>")
    assert w.acceptable("Titan Station Denies Docking Fee Proposal; Alternative Routes Remain.")


def test_every_scenario_is_complete():
    ids = set()
    for s in w.SCENARIOS:
        assert s["id"] not in ids
        ids.add(s["id"])
        assert s["question"].endswith("?")
        assert s["beatsYes"] and s["beatsNo"]


class FakeApi:
    def __init__(self):
        self.created, self.news, self.resolved, self.sent = [], [], [], []

    def create_market(self, q, yes, no, close):
        self.created.append(q)
        return {"id": f"00000000-0000-0000-0000-{len(self.created):012d}"}

    def post_news(self, mid, text):
        self.news.append((mid, text))

    def resolve(self, mid, outcome):
        self.resolved.append((mid, outcome))

    def events(self, batch):
        self.sent.extend(batch)


class NoLLM:
    def complete_json(self, *a, **k):
        return None

    def healthy(self):
        return {}


def test_engine_opens_ticks_writes_news_and_resolves(tmp_path, monkeypatch):
    api = FakeApi()
    e = w.WorldEngine(api=api, llm=NoLLM(), state=w.WorldState(tmp_path / "world.db"), seed=5, open_markets=3)
    now = 1_000_000.0
    e.step(now, 1.0)
    assert len(api.created) == len(e.markets) >= 1
    e.next_news_at = 0
    e.step(now + 1, 1.0)
    assert api.news, "a headline should have been posted"
    assert all(ev["type"] == "truth.tick" and 0 <= ev["payload"]["probability"] <= 1 for ev in api.sent)
    # close everything and step: each market resolves once, with a final truth tick
    for m in e.markets.values():
        m.close_at = now
    n = len(e.markets)
    e.step(now + 2, 1.0)
    assert len(api.resolved) == n
    assert {o for _, o in api.resolved} <= {"YES", "NO"}
    # state survives a restart
    e2 = w.WorldEngine(api=api, llm=NoLLM(), state=w.WorldState(tmp_path / "world.db"), seed=5)
    assert set(e2.markets) == set(e.markets)
