"""Local Ollama configuration. Constructing an actor does not execute inference."""

from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import agentic_systems as toolkit

LANGUAGE_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
EMBEDDING_MODEL = "qwen3-embedding:0.6b"


def local_endpoint(endpoint: str):
    parsed = urlparse(endpoint)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
        or parsed.username
        or parsed.password
    ):
        raise ValueError(
            "This profile requires an unauthenticated local Ollama endpoint"
        )
    if parsed.path.rstrip("/") or parsed.query or parsed.fragment:
        raise ValueError("Supply the server origin, without /v1 or a path")
    return endpoint.rstrip("/")


def declare_language_agent(
    model: str = LANGUAGE_MODEL, endpoint="http://127.0.0.1:11434", skills=()
):
    """Declaration only. Live execution needs a separately approved, metered campaign."""
    if "cloud" in model.casefold():
        raise ValueError("A local model tag is required")
    origin = local_endpoint(endpoint)
    return toolkit.Agent(
        "tabular_language",
        runtime=toolkit.runtime(
            provider="ollama-runtime",
            model=model,
            endpoint=origin + "/v1",
            timeout_s=60,
            max_retries=0,
            max_turns=2,
            max_tool_calls=1,
            max_tokens=512,
            max_concurrency=1,
        ),
        framework=toolkit.framework("native"),
        skills=skills,
        instructions="Write explanations and user-facing output in American English (en-US). Return structured tabular query specifications. Preserve source codes and units. Do not invent observations.",
    )


class OllamaEmbeddings:
    """Explicit model+digest and persistent attempt cap; no automatic model pulls or retries."""

    def __init__(
        self,
        model: str,
        digest: str,
        ledger: Path,
        max_requests: int = 0,
        endpoint="http://127.0.0.1:11434",
    ):
        if "cloud" in model.casefold() or not digest:
            raise ValueError("Pin a local model and its digest")
        if max_requests < 0:
            raise ValueError("Request cap must be nonnegative")
        self.model = model
        self.digest = digest
        self.endpoint = local_endpoint(endpoint)
        self.ledger = Path(ledger)
        identity = json.dumps([model, digest, self.endpoint])
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS budget (singleton INTEGER PRIMARY KEY CHECK(singleton=1), identity TEXT, cap INTEGER, used INTEGER)"
            )
            db.execute(
                "INSERT OR IGNORE INTO budget VALUES (1,?,?,0)",
                (identity, max_requests),
            )
            stored = db.execute(
                "SELECT identity,cap FROM budget WHERE singleton=1"
            ).fetchone()
            if stored != (identity, max_requests):
                raise ValueError("Existing budget identity/cap must not change")

    def _request(self, path, payload=None):
        request = Request(
            self.endpoint + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request, timeout=60) as response:
            return json.load(response)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            raise ValueError("Supply at least one text")
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if (
                db.execute(
                    "UPDATE budget SET used=used+1 WHERE singleton=1 AND used<cap"
                ).rowcount
                != 1
            ):
                raise RuntimeError("Persistent inference request cap reached")
        # A consumed attempt remains consumed after failure, including a digest mismatch.
        models = self._request("/api/tags")["models"]
        if not any(
            m["name"] == self.model and m["digest"] == self.digest for m in models
        ):
            raise ValueError("Pinned local embedding model/digest unavailable")
        result = self._request(
            "/api/embed",
            {"model": self.model, "input": texts, "truncate": False, "keep_alive": 0},
        )
        vectors = result["embeddings"]
        if len(vectors) != len(texts) or not vectors or not vectors[0]:
            raise ValueError("Incomplete embeddings")
        dimensions = {len(v) for v in vectors}
        if len(dimensions) != 1 or not all(
            math.isfinite(x) for v in vectors for x in v
        ):
            raise ValueError("Invalid embedding dimensions/values")
        return vectors
