"""HTTP client for the gateway, used by the world engine (service account, ENGINE role) and by the
swarm only for its engine-side events (trajectories, retirements). Traders never use it."""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from .config import settings

log = logging.getLogger(__name__)


class ApiError(RuntimeError):
    def __init__(self, status: int, body: Any):
        super().__init__(f"{status}: {body}")
        self.status = status
        self.body = body


class Api:
    def __init__(self, base_url: str | None = None, username: str | None = None, password: str | None = None):
        self.http = httpx.Client(base_url=base_url or settings.api_url, timeout=20, trust_env=False)
        self.username = username or settings.engine_username
        self.password = password or settings.engine_password
        self.token: str | None = None

    def login(self) -> None:
        r = self.http.post("/api/auth/login", json={"username": self.username, "password": self.password})
        if r.status_code != 200:
            raise ApiError(r.status_code, r.text)
        self.token = r.json()["token"]

    def call(self, method: str, path: str, **kw: Any) -> Any:
        for attempt in range(3):
            if self.token is None:
                self.login()
            r = self.http.request(method, path, headers={"Authorization": f"Bearer {self.token}"}, **kw)
            if r.status_code == 401:
                self.token = None
                continue
            if r.status_code in (502, 503, 504) and attempt < 2:
                time.sleep(1 + attempt)
                continue
            if r.status_code >= 400:
                raise ApiError(r.status_code, r.text)
            return r.json() if r.content else None
        raise ApiError(401, "could not sign in")

    # ---------- markets and news ----------
    def markets(self, status: str = "OPEN", kind: str | None = "SIMULATED") -> list[dict]:
        params = {"status": status}
        if kind:
            params["kind"] = kind
        return self.call("GET", "/api/markets", params=params)

    def create_market(self, question: str, yes: str, no: str, close_at_iso: str) -> dict:
        return self.call("POST", "/api/markets", json={"question": question, "yesStatement": yes, "noStatement": no,
                                                        "kind": "SIMULATED", "closeAt": close_at_iso})

    def resolve(self, market_id: str, outcome: str) -> dict:
        return self.call("POST", f"/api/markets/{market_id}/resolve", json={"outcome": outcome})

    def post_news(self, market_id: str, text: str) -> dict:
        return self.call("POST", "/api/news", json={"marketId": market_id, "text": text, "source": "synthetic"})

    # ---------- engine-only events (truth.tick, agent.*) ----------
    def events(self, batch: list[dict]) -> None:
        """batch: [{"type": "truth.tick", "key": "...", "payload": {...}}], at most 500 per call."""
        for i in range(0, len(batch), 500):
            self.call("POST", "/api/engine/events", json={"events": batch[i:i + 500]})
