import json
import random
from pathlib import Path

import jsonschema
import numpy as np

from hivebets_swarm.agents.session import GROUPS, PERSONAS, persona_of
from hivebets_swarm.agents.store import EmbeddingCache, Store
from hivebets_swarm.agents.trajectory import PASSWORD_PLACEHOLDER, EventShipper, Recorder, now_iso, redact
from hivebets_swarm.agents.ui import cents, dollars_to_cents, seconds_left

SCHEMAS = Path(__file__).resolve().parents[2] / "services/common/src/main/resources/events/schemas"


def validate(type_, payload):
    jsonschema.validate(payload, json.loads((SCHEMAS / f"{type_}.schema.json").read_text()))


def test_store_creates_retires_and_names_agents(tmp_path):
    s = Store(tmp_path / "a.db")
    a = s.create_agent(GROUPS["news-hawk"], random.Random(1))
    assert a.username.startswith("news-hawk-") and persona_of(a.username) == "news-hawk"
    assert len(a.password) >= 20
    s.mark_signed_up(a.username)
    s.finish_session(a.username, 3)
    got = s.get(a.username)
    assert got.signed_up and got.sessions == 1 and got.markets_traded == 3 and got.traits == a.traits
    s.retire(a.username)
    assert s.active_agents() == [] and s.counts() == {"active": 0, "retired": 1}


class FakeLLM:
    def __init__(self):
        self.calls = []

    def embed_documents(self, texts):
        self.calls.append(("doc", list(texts)))
        return np.ones((len(texts), 4), dtype=np.float32) / 2

    def embed_queries(self, texts):
        self.calls.append(("query", list(texts)))
        return np.ones((len(texts), 4), dtype=np.float32) / 2


def test_each_text_is_embedded_once_for_the_whole_swarm(tmp_path):
    s = Store(tmp_path / "a.db")
    llm = FakeLLM()
    c = EmbeddingCache(s, llm)
    c.vectors("doc", ["a", "b", "a"])
    c.vectors("doc", ["b", "c"])
    c.vectors("query", ["a"])  # a query is embedded differently from a document
    assert llm.calls == [("doc", ["a", "b"]), ("doc", ["c"]), ("query", ["a"])]
    # a second process (new store object) reads them from SQLite instead of the model
    c2 = EmbeddingCache(Store(tmp_path / "a.db"), FakeLLM())
    c2.vectors("doc", ["a", "b", "c"])
    assert c2.misses == 0


def test_passwords_never_leave_the_process():
    assert redact({"kind": "fill", "target": "login-password", "value": "hunter22"})["value"] == PASSWORD_PLACEHOLDER
    assert redact({"kind": "fill", "target": "comment-input", "value": "my pw is hunter22"}, ("hunter22",))["value"] \
        == f"my pw is {PASSWORD_PLACEHOLDER}"
    r = Recorder("news-hawk-0001", "news-hawk", secrets=("s3cret-pass",))
    r.record("http://x/login", "textbox 'username' [login-username] | s3cret-pass",
             {"kind": "fill", "target": "login-password", "value": "s3cret-pass"}, True, 12)
    ev = r.drain()[0]
    assert "s3cret-pass" not in json.dumps(ev)


def test_payloads_match_the_event_schemas():
    r = Recorder("news-hawk-0001", "news-hawk")
    r.record("http://x/markets", "button 'Buy' [ticket-submit]", {"kind": "click", "target": "ticket-submit"}, False, 30, "Timeout")
    validate("agent.step", r.drain()[0]["payload"])
    validate("agent.created", {"username": "news-hawk-0001", "persona": "news-hawk",
                               "traits": {"reactivity": 1.2, "contrarian": False}, "ts": now_iso()})
    validate("agent.retired", {"username": "news-hawk-0001", "persona": "news-hawk", "marketsTraded": 4, "sessions": 2,
                               "reason": "BROKE", "ts": now_iso()})


def test_shipper_keeps_events_while_the_endpoint_is_down():
    class Down:
        def events(self, batch):
            raise RuntimeError("404")

    class Up:
        def __init__(self):
            self.got = []

        def events(self, batch):
            self.got.extend(batch)

    s = EventShipper(Down(), cap=3)
    s.add([{"n": i} for i in range(5)])
    assert s.flush() == 0 and len(s.pending) == 3 and s.dropped == 2
    up = Up()
    s.api = up
    assert s.flush() == 3 and [e["n"] for e in up.got] == [2, 3, 4]


def test_page_text_parsers():
    assert cents("63¢") == 63 and cents("—") is None
    assert dollars_to_cents("$1,042.60") == 104260 and dollars_to_cents("-$12.00") == -1200
    assert seconds_left("Closes in 04:12") == 252 and seconds_left("Closed") == 0 and seconds_left("69 days") == 69 * 86400


def test_personas_file_is_complete():
    assert len(PERSONAS["groups"]) == 8
    for g in PERSONAS["groups"]:
        assert set(g["traits"]) == {"reactivity", "crowdTrust", "minEdge", "riskFraction", "patience"}
        assert len(g["text"]) > 60


def test_shipper_drops_batches_the_gateway_rejects_as_invalid():
    class Rejects:
        def events(self, batch):
            e = RuntimeError("400: problems")
            e.status = 400
            raise e

    s = EventShipper(Rejects())
    s.add([{"n": 1}, {"n": 2}])
    assert s.flush() == 0 and s.pending == [] and s.dropped == 2
