"""The swarm's own memory: agents (credentials, persona, traits) and a shared embedding cache.

Lives in swarm/state/agents.db (gitignored, never sent anywhere). Passwords are random per agent;
they are typed into the login form and never logged.
"""
from __future__ import annotations

import hashlib
import json
import random
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .brain import Traits

SCHEMA = """
create table if not exists agents (
    username       text primary key,
    password       text not null,
    persona        text not null,
    traits         text not null,
    signed_up      integer not null default 0,
    created_at     real not null,
    retired_at     real,
    sessions       integer not null default 0,
    markets_traded integer not null default 0,
    last_seen      real
);
create table if not exists embeddings (
    key    text primary key,
    vector blob not null
);
"""


@dataclass
class Agent:
    username: str
    password: str
    persona: str
    traits: Traits
    signed_up: bool
    sessions: int
    markets_traded: int


def text_key(kind: str, text: str) -> str:
    return hashlib.sha256(f"{kind}\x00{text}".encode()).hexdigest()


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("pragma journal_mode=wal")
        self.db.executescript(SCHEMA)
        self.lock = threading.Lock()
        self._mem: dict[str, np.ndarray] = {}

    # ---------- agents ----------
    def create_agent(self, group: dict, rng: random.Random) -> Agent:
        traits = Traits.draw(group, rng)
        with self.lock:
            for _ in range(50):
                username = f"{group['id']}-{rng.randrange(10_000):04d}"
                if not self.db.execute("select 1 from agents where username = ?", (username,)).fetchone():
                    break
            else:
                username = f"{group['id']}-{secrets.token_hex(3)}"
            password = secrets.token_urlsafe(18)
            self.db.execute("insert into agents (username, password, persona, traits, created_at) values (?, ?, ?, ?, ?)",
                            (username, password, group["id"], json.dumps(traits.as_json()), time.time()))
        return Agent(username, password, group["id"], traits, False, 0, 0)

    def _row(self, r) -> Agent:
        return Agent(r[0], r[1], r[2], Traits.from_json(json.loads(r[3])), bool(r[4]), r[5], r[6])

    def active_agents(self) -> list[Agent]:
        rows = self.db.execute("select username, password, persona, traits, signed_up, sessions, markets_traded "
                               "from agents where retired_at is null order by created_at").fetchall()
        return [self._row(r) for r in rows]

    def get(self, username: str) -> Agent | None:
        r = self.db.execute("select username, password, persona, traits, signed_up, sessions, markets_traded "
                            "from agents where username = ?", (username,)).fetchone()
        return self._row(r) if r else None

    def mark_signed_up(self, username: str) -> None:
        with self.lock:
            self.db.execute("update agents set signed_up = 1 where username = ?", (username,))

    def finish_session(self, username: str, markets_traded: int) -> None:
        with self.lock:
            self.db.execute("update agents set sessions = sessions + 1, markets_traded = markets_traded + ?, last_seen = ? "
                            "where username = ?", (markets_traded, time.time(), username))

    def retire(self, username: str) -> None:
        with self.lock:
            self.db.execute("update agents set retired_at = ? where username = ?", (time.time(), username))

    def counts(self) -> dict[str, int]:
        a, r = self.db.execute("select count(*) filter (where retired_at is null), count(*) filter (where retired_at is not null) from agents").fetchone()
        return {"active": a, "retired": r}

    # ---------- shared embedding cache ----------
    def get_vectors(self, keys: list[str]) -> dict[str, np.ndarray]:
        out = {k: self._mem[k] for k in keys if k in self._mem}
        missing = [k for k in keys if k not in out]
        for i in range(0, len(missing), 500):
            chunk = missing[i:i + 500]
            q = "select key, vector from embeddings where key in (%s)" % ",".join("?" * len(chunk))
            for k, blob in self.db.execute(q, chunk).fetchall():
                v = np.frombuffer(blob, dtype=np.float32)
                self._mem[k] = v
                out[k] = v
        return out

    def put_vectors(self, items: dict[str, np.ndarray]) -> None:
        with self.lock:
            self.db.executemany("insert or ignore into embeddings (key, vector) values (?, ?)",
                                [(k, np.asarray(v, dtype=np.float32).tobytes()) for k, v in items.items()])
        self._mem.update({k: np.asarray(v, dtype=np.float32) for k, v in items.items()})


class EmbeddingCache:
    """Embeds each distinct text once for the whole swarm (memory, then SQLite, then the model)."""

    def __init__(self, store: Store, llm):
        self.store = store
        self.llm = llm
        self.lock = threading.Lock()
        self.misses = 0

    def vectors(self, kind: str, texts: list[str]) -> list[np.ndarray]:
        """kind: 'doc' (headlines, comments, statements, personas) or 'query' (market questions)."""
        keys = [text_key(kind, t) for t in texts]
        have = self.store.get_vectors(keys)
        todo = [(k, t) for k, t in zip(keys, texts) if k not in have]
        if todo:
            with self.lock:  # one model call at a time per process; others wait and then hit the cache
                have.update(self.store.get_vectors([k for k, _ in todo]))
                todo = [(k, t) for k, t in todo if k not in have]
                if todo:
                    uniq = dict(todo)
                    embed = self.llm.embed_queries if kind == "query" else self.llm.embed_documents
                    vecs = embed(list(uniq.values()))
                    new = dict(zip(uniq.keys(), vecs))
                    self.store.put_vectors(new)
                    have.update(new)
                    self.misses += len(new)
        return [have[k] for k in keys]
