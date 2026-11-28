"""The only module that talks to the model servers (llama.cpp `llama-server`, OpenAI-compatible).

- Embeddings: EmbeddingGemma on LLM_EMBED_URL (/v1/embeddings). It expects task prefixes: a
  query ("what is this market about") and documents (headlines, comments) are embedded differently.
- Generation: Gemma 3 1B instruct on LLM_CHAT_URL (/v1/chat/completions), with a JSON schema so
  the reply always parses, and a fixed seed per request so a run can be replayed.

Swapping the model backend means changing this file only.
"""
from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import numpy as np

from .config import settings

log = logging.getLogger(__name__)

QUERY_PREFIX = "task: search result | query: "
DOCUMENT_PREFIX = "title: none | text: "


def normalise(m: np.ndarray) -> np.ndarray:
    m = np.asarray(m, dtype=np.float32)
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    n[n == 0] = 1
    return m / n


class LLM:
    def __init__(self, embed_url: str | None = None, chat_url: str | None = None, timeout: float = 60):
        # trust_env=False: the model servers are local; never route them through an HTTP proxy.
        self.embed = httpx.Client(base_url=embed_url or settings.embed_url, timeout=timeout, trust_env=False)
        self.chat = httpx.Client(base_url=chat_url or settings.chat_url, timeout=timeout, trust_env=False)

    # ---------- embeddings ----------
    def _embed(self, inputs: list[str]) -> np.ndarray:
        if not inputs:
            return np.zeros((0, 0), dtype=np.float32)
        r = self.embed.post("/v1/embeddings", json={"model": "embeddinggemma", "input": inputs})
        r.raise_for_status()
        data = sorted(r.json()["data"], key=lambda d: d["index"])
        return normalise(np.array([d["embedding"] for d in data], dtype=np.float32))

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        """Headlines, comments, persona descriptions, 'yes happened' statements. Rows are unit vectors."""
        return self._embed([DOCUMENT_PREFIX + t for t in texts])

    def embed_queries(self, texts: list[str]) -> np.ndarray:
        """Market questions (what a headline is matched against)."""
        return self._embed([QUERY_PREFIX + t for t in texts])

    # ---------- generation ----------
    def complete_json(self, system: str, user: str, schema: dict[str, Any], *, seed: int | None = None,
                      temperature: float = 0.8, max_tokens: int = 96) -> dict[str, Any] | None:
        """One chat completion constrained to `schema`. Returns None if the server is down or slow,
        so callers can fall back to templates."""
        body: dict[str, Any] = {
            "model": "gemma-3-1b-it",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_schema", "json_schema": {"name": "reply", "schema": schema, "strict": True}},
        }
        if seed is not None:
            body["seed"] = seed
        try:
            r = self.chat.post("/v1/chat/completions", json=body, timeout=20)
            r.raise_for_status()
            return json.loads(r.json()["choices"][0]["message"]["content"])
        except (httpx.HTTPError, KeyError, ValueError, json.JSONDecodeError) as e:
            log.debug("generation unavailable: %s", e)
            return None

    def healthy(self) -> dict[str, bool]:
        out = {}
        for name, c in (("embeddings", self.embed), ("generation", self.chat)):
            try:
                out[name] = c.get("/health", timeout=3).status_code == 200
            except httpx.HTTPError:
                out[name] = False
        return out
