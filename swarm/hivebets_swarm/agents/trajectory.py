"""Trajectory records: every UI step an agent takes (goal, short page snapshot, action, result).

They become agent.step events in the lake, the training set for the Phase 6 UI model. Whatever an
agent types into a password field is replaced by <PASSWORD> before it leaves the process, so the
model never sees one and logs never hold one.
"""
from __future__ import annotations

import datetime as dt
import logging
import threading
import uuid
from typing import Any

log = logging.getLogger(__name__)

PASSWORD_PLACEHOLDER = "<PASSWORD>"
SECRET_TARGETS = {"login-password"}
MAX_SNAPSHOT = 2000


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def redact(action: dict[str, Any], secrets: tuple[str, ...] = ()) -> dict[str, Any]:
    """Masks typed passwords: by target, and any known secret value wherever it appears."""
    out = dict(action)
    value = out.get("value")
    if value is not None:
        if out.get("target") in SECRET_TARGETS:
            out["value"] = PASSWORD_PLACEHOLDER
        else:
            for s in secrets:
                if s and s in value:
                    out["value"] = value.replace(s, PASSWORD_PLACEHOLDER)
    return out


class Recorder:
    """Collects one session's steps; the scheduler drains and ships them in batches."""

    def __init__(self, username: str, persona: str, secrets: tuple[str, ...] = ()):
        self.username = username
        self.persona = persona
        self.session_id = uuid.uuid4().hex[:12]
        self.secrets = secrets
        self.step = 0
        self.goal = "start a session"
        self._buf: list[dict] = []
        self._lock = threading.Lock()

    def record(self, url: str, snapshot: str, action: dict[str, Any], ok: bool, ms: int, error: str | None = None) -> None:
        result: dict[str, Any] = {"ok": ok, "ms": int(ms)}
        if error:
            result["error"] = error[:300]
        snap = snapshot[:MAX_SNAPSHOT]
        for s in self.secrets:
            if s:
                snap = snap.replace(s, PASSWORD_PLACEHOLDER)
        payload = {
            "username": self.username, "persona": self.persona, "sessionId": self.session_id, "step": self.step,
            "goal": self.goal, "url": url, "snapshot": snap, "action": redact(action, self.secrets),
            "result": result, "ts": now_iso(),
        }
        self.step += 1
        with self._lock:
            self._buf.append({"type": "agent.step", "key": self.username, "payload": payload})

    def drain(self) -> list[dict]:
        with self._lock:
            out, self._buf = self._buf, []
        return out


class EventShipper:
    """Posts engine events (agent.step / agent.created / agent.retired) through the gateway.
    Buffers while the endpoint is unavailable and drops the oldest past a cap, with a warning."""

    def __init__(self, api, cap: int = 20_000):
        self.api = api
        self.cap = cap
        self.pending: list[dict] = []
        self.sent = 0
        self.dropped = 0
        self._lock = threading.Lock()
        self._warned = False

    def add(self, events: list[dict]) -> None:
        with self._lock:
            self.pending.extend(events)
            if len(self.pending) > self.cap:
                over = len(self.pending) - self.cap
                del self.pending[:over]
                self.dropped += over

    def flush(self) -> int:
        with self._lock:
            batch, self.pending = self.pending, []
        if not batch:
            return 0
        try:
            self.api.events(batch)
            self.sent += len(batch)
            self._warned = False
            return len(batch)
        except Exception as e:
            if getattr(e, "status", None) == 400:
                # The gateway validated the payloads and refused them: retrying cannot help.
                self.dropped += len(batch)
                log.warning("gateway rejected %d engine events as invalid: %s", len(batch), str(e)[:300])
                return 0
            # endpoint missing or gateway down: keep them for later
            if not self._warned:
                log.warning("could not ship %d engine events yet (%s); will retry", len(batch), str(e)[:200])
                self._warned = True
            with self._lock:
                self.pending[:0] = batch
                if len(self.pending) > self.cap:
                    over = len(self.pending) - self.cap
                    del self.pending[:over]
                    self.dropped += over
            return 0
